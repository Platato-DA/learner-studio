"""Bounded, account-scoped retrieval over one course's parsed materials.

The chat answer must be able to say where a claim came from and let the student
open that exact place. Two things make that honest rather than decorative:

* retrieval only ever returns snippets that came from a stored original, with the
  material version attached, so a later edit or deletion invalidates the evidence;
* an answer is checked against those snippets, paragraph by paragraph, before it
  is shown: a citation that points at a knowledge point the model never received
  is dropped instead of being rendered as a source, and an in-course claim with
  no citation is not displayed as teaching at all.

No embeddings, no vectors: the same token-overlap scoring the analyser already
uses keeps this path inspectable and cheap enough to run before every answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from typing import Callable, Collection, Iterable, Sequence

from .analyze import token_set
from .answer_headings import (
    heading_fits_content,
    heading_parts,
    question_heading,
    separate_heading_lines,
)
from .types import (
    MATERIAL_PARTIAL,
    MATERIAL_READY,
    MAX_QUOTE_CHARS,
    KnowledgePoint,
)

#: How many passages one question may pull in. Answers that need more than this
#: are asking the courseware to be a textbook, which is the wrong answer shape.
MAX_PASSAGES = 6
#: A paragraph without any citation marker is only counted once it is long enough
#: to be making a claim rather than a heading or a one-word transition.
CLAIM_PARAGRAPH_CHARS = 40
#: The marker the answer contract asks the model to write after an in-course claim.
#: The contract form is ``[[kp:ID]]``, but the offered ids already carry their
#: ``kp_``/``pg_``/``span_`` prefix, so the model predictably copies them verbatim
#: as ``[[kp_...]]``, ``[[pg_...]]`` or ``[[span_...]]`` — the same citation in
#: the shape the id was handed over in. Both forms name one id; neither widens
#: the acceptable set, since every written body is still resolved against the
#: passages the turn may cite and anything else stays unknown.
CITATION_PATTERN = re.compile(r"\[\[(?=kp:|kp_|span_|pg_)(?:kp:)?([A-Za-z0-9_\-]+)\]\]")
#: The shape a model abbreviates a long span id to: the ``<page>_<start>`` pair
#: in its middle (``span_cm_…_6_0_4500_…`` becomes ``6_0``). Copying 96
#: characters verbatim is unreliable in practice, so this shorthand is what
#: real answers carry; it resolves only when exactly one offered passage wears
#: it — a pair two materials share stays unknown, exactly like a fabricated id.
_PAGE_START_SHORTHAND = re.compile(r"\d{1,8}_\d{1,8}")
_SPAN_ID_SHAPE = re.compile(r"span_cm_[a-z0-9]{1,32}_(\d{1,8})_(\d{1,8})_\d{1,8}_[0-9a-f]{12,64}")
_PG_ID_SHAPE = re.compile(r"pg_(\d{1,3})_(\d{1,5})_[0-9a-f]{12}")
_SOURCE_LOCATOR = re.compile(
    r"\[\[\s*(?:kp\s*:|kp_|span_|pg_)|\[p\.\s*\d|#dt-(?:locator|material)-"
    r"|/courses/[^/\s]+/(?:materials|points)/|\b(?:page\s+|slide\s+|p\.\s*)\d|第\s*\d+\s*[页頁]",
    re.IGNORECASE,
)
READABLE = frozenset({MATERIAL_READY, MATERIAL_PARTIAL})
#: Labels an answer may put in front of a paragraph that comes from outside the
#: courseware. Anything else without a citation reads as an in-course claim, and
#: an in-course claim the courseware cannot back is not shown as teaching.
SUPPLEMENT_PREFIXES = (
    "supplementary:",
    "supplementary：",
    "supplementary —",
    "supplementary -",
    "beyond the courseware:",
    "beyond the course materials:",
    "outside the courseware:",
    "课外补充：",
    "课外补充:",
    "课外内容：",
    "补充（课外）：",
)
_PARAGRAPH_LEAD = re.compile(r"^[\s>*_\-]+")
#: A grounded claim may not invent data: every number it asserts must match
#: one of the numbers in the passages it cites, compared by value so that
#: "30%", "0.3" and "three tenths" are the same claim while "3" and "13" are
#: not. Rounding slack comes from the claim's own precision; vaguer numerals
#: (a few, several, most) are not extracted and are left unchecked rather
#: than silently blocking the paragraph.
_NUMERIC_WIDTH = str.maketrans("０１２３４５６７８９．％", "0123456789.%")
_NUMBER_PATTERN = re.compile(
    r"[-+±]?\d[\d,]*(?:\.\d+)?"
    r"(?:\s*(?:%|percent\b|°[CFK]?|(?:kHz|MHz|Hz|ms|s|kg|mg|g|km|cm|mm|m|kPa|MPa|Pa|kN|N|kJ|J"
    r"|kW|W|V|A|mol|px|pt|em|rem|x)(?![A-Za-z])"
    r"|次|个|种|人|名|位|条|项|年|月|日|岁|层|倍|分|秒|小时|天))?"
)
_FRACTION_PATTERN = re.compile(r"(?<![\d/])\d[\d,]*(?:\.\d+)?\s*/\s*\d[\d,]*(?:\.\d+)?(?![\d/])")
#: Fractions spelled in words — "a third", "three tenths", "three quarters" —
#: are inherently approximate, so values derived from them get the wider
#: approximate slack instead of digit-level rounding slack.
_WORD_SLACK = 0.02
_WORD_NUMERATORS = {
    "a": 1.0,
    "an": 1.0,
    "one": 1.0,
    "two": 2.0,
    "three": 3.0,
    "four": 4.0,
    "five": 5.0,
    "six": 6.0,
    "seven": 7.0,
    "eight": 8.0,
    "nine": 9.0,
    "ten": 10.0,
}
_WORD_DENOMINATORS = {
    "half": 2.0,
    "halves": 2.0,
    "third": 3.0,
    "thirds": 3.0,
    "quarter": 4.0,
    "quarters": 4.0,
    "fourth": 4.0,
    "fourths": 4.0,
    "fifth": 5.0,
    "fifths": 5.0,
    "sixth": 6.0,
    "sixths": 6.0,
    "seventh": 7.0,
    "sevenths": 7.0,
    "eighth": 8.0,
    "eighths": 8.0,
    "ninth": 9.0,
    "ninths": 9.0,
    "tenth": 10.0,
    "tenths": 10.0,
}
_WORD_FRACTION_PATTERN = re.compile(
    r"\b(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:half|halves|thirds?|quarters?|fourths?|fifths?|sixths?|sevenths?|eighths?|ninths?|tenths?)\b",
    re.IGNORECASE,
)
_WORD_UNARY_PATTERN = re.compile(r"\b(?:half|halves)\b", re.IGNORECASE)
_CN_DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_FRACTION_PATTERN = re.compile(
    r"(?P<den>\d+|十|百|千|[零一二三四五六七八九]+)分之(?P<num>[零一二三四五六七八九十两]+|\d+)"
)
_CN_CHENG_PATTERN = re.compile(r"(?:[一二三四五六七八九]|十)成")
_CN_HALF_PATTERN = re.compile("一半")


@dataclass(frozen=True)
class Passage:
    """One citable place in one material."""

    point_id: str
    material_id: str
    filename: str
    version: str
    page: int
    page_kind: str
    title: str
    quote: str
    score: float

    def to_dict(self) -> dict[str, object]:
        return {
            "point_id": self.point_id,
            "material_id": self.material_id,
            "filename": self.filename,
            "version": self.version,
            "page": self.page,
            "page_kind": self.page_kind,
            "title": self.title,
            "quote": self.quote,
            "score": round(self.score, 4),
        }


@dataclass
class CitationReport:
    """What an answer actually cited, checked against what it was given."""

    cited: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    paragraphs: int = 0
    paragraphs_without_citation: int = 0

    @property
    def ok(self) -> bool:
        return not self.unknown and not self.stale and self.paragraphs_without_citation == 0

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "cited": self.cited,
            "unknown": self.unknown,
            "stale": self.stale,
            "paragraphs": self.paragraphs,
            "paragraphs_without_citation": self.paragraphs_without_citation,
        }


def _score(question: set[str], point: KnowledgePoint, chapter_title: str = "") -> float:
    if not question:
        return 0.0
    body = " ".join(
        [
            chapter_title,
            point.title,
            point.summary,
            *(item.quote for item in point.evidence),
        ]
    )
    shared = question & token_set(body)
    if not shared:
        return 0.0
    # Normalise by the question length so a long question cannot out-score a
    # precise one, and give the title a small edge: it is what the student sees.
    title_hit = len(question & token_set(point.title))
    return (len(shared) + 0.5 * title_hit) / math.sqrt(len(question))


def _points(material) -> Iterable[KnowledgePoint]:
    return material.knowledge_points or []


def search(
    materials: Sequence[object],
    question: str,
    *,
    limit: int = MAX_PASSAGES,
    include_chapter_titles: bool = False,
) -> list[Passage]:
    """Rank stored knowledge points against a question.

    ``materials`` are the course's parsed materials; only ones that finished
    reading are searched. Passing an empty result back to the caller is the point
    of this function: "nothing in the materials answers this" is a finding, not a
    failure, and the answer must say so rather than invent a source.

    ``include_chapter_titles`` adds the heading a point sits under to its
    searchable text — a question phrased at the topic level can then reach a
    point whose own sentences never repeat the heading. Heading and body are
    stored text from the same version, so a hit still cites a real sentence.
    """
    asked = token_set(question)
    ranked: list[Passage] = []
    for material in materials:
        if getattr(material, "status", "") not in READABLE:
            if getattr(material, "has_retained_pages", False):
                from .service import CourseMaterialService

                index = CourseMaterialService(reconcile=False).search_index(material.course_id)
                ranked.extend(
                    index.search(question, limit=limit, bindings={(material.id, material.version)})
                )
            continue
        kind = getattr(material, "page_kind", "page") or "page"
        chapter_titles = (
            {chapter.id: chapter.title for chapter in (getattr(material, "chapters", None) or [])}
            if include_chapter_titles
            else {}
        )
        for point in _points(material):
            if point.status == "stale":
                continue
            score = _score(asked, point, chapter_titles.get(point.chapter_id, ""))
            if score <= 0:
                continue
            evidence = point.evidence[0] if point.evidence else None
            ranked.append(
                Passage(
                    point_id=point.id,
                    material_id=material.id,
                    filename=material.filename,
                    version=material.version,
                    page=evidence.page if evidence else point.page,
                    page_kind=kind,
                    title=point.title,
                    quote=(evidence.quote if evidence else point.summary)[:MAX_QUOTE_CHARS],
                    score=score,
                )
            )
    ranked.sort(key=lambda item: (-item.score, item.material_id, item.page))
    return ranked[: max(1, limit)]


def unit_label(page_kind: str, page: int) -> str:
    """How a citation names its place: a page, a slide, or a part of a document."""
    if page_kind == "slide":
        return f"Slide {page}"
    if page_kind == "block":
        return f"Part {page}"
    return f"Page {page}"


def build_context(passages: Sequence[Passage]) -> str:
    """Render the bounded prompt block, with the ids the answer must cite."""
    if not passages:
        return ""
    lines = [
        "Course materials available for this question. Cite a claim taken from one "
        "of these snippets as [[kp:ID]] right after the claim.",
    ]
    for index, passage in enumerate(passages, 1):
        lines.append(
            f"[{index}] id={passage.point_id} · {passage.filename} · "
            f"{unit_label(passage.page_kind, passage.page)} · {passage.title}"
        )
        lines.append(passage.quote)
    return "\n".join(lines)


def answer_contract() -> str:
    """Standing instruction for answers grounded in course materials."""
    return (
        "Every claim that comes from the course materials must end with a citation "
        "marker [[kp:ID]] using an id from the material list. Start a new paragraph "
        "for each point so each one can be checked on its own. Teach naturally in the "
        "student's language. Cite each explanation in your own words, the quotation, "
        "and any explanation after the quotation separately. For a heading, use a "
        "neutral question from the learner's own message, or cite a factual heading "
        "at its end. Put markers "
        "after the complete thought, including the last sentence. Use only properties "
        "and conclusions the cited page supports. Anything from outside "
        "the materials must be labelled as supplementary and must not carry a course "
        "citation. If the materials do not cover the question, say which topic or "
        "page is missing and ask for the file instead of guessing. "
        "Keep two kinds of paragraphs distinct. For source claims, quote or paraphrase "
        "only what the cited page says and keep every page number, table value and "
        "quoted formula exact. When you use a cited handout definition or formula to "
        "work a new example whose numbers are not on the page, or to write your own "
        "practice questions or a quiz, start that paragraph with the label "
        "`Worked example:` or `Practice quiz:` (Chinese: `模型演算：` or `随堂测验：`), "
        "state that it is a model derivation or model-written practice rather than the "
        "handout's wording, and keep the [[kp:ID]] marker(s) for the page(s) whose rule "
        "you apply. New computed numbers and self-written stems/options/answers inside "
        "a labelled work- or practice-block are your own teaching and do not need to "
        "appear in the quote, but never use a teaching label to alter or invent handout "
        "facts, page numbers or table values. "
        "中文作答时，用自己的话讲清道理。学生需要小标题时，可直接截取本轮原问中的中性问题，"
        "也可用“概览”等栏目名。自拟标题若作出判断，在标题末尾标明原页。"
        "每段讲解、摘引的原话、引文后的解释各自在完整句末标注其原页的 [[kp:ID]]。"
        "同一段用到两页时，在各自对应的意思说完后分别标注。"
        "严格区分两类内容：①讲义依据——引述或概括讲义中的事实、定义、数据、表格数值时，"
        "必须与所标原页一致，照常标注 [[kp:ID]]，不得改动原页数值或出处；"
        "②基于讲义展开的教学演算、示例练习或随堂测验——用讲义引用的定义或公式演算"
        "新数值例题，或据此自拟练习题、随堂测验时，在该段开头写“模型演算：”或"
        "“随堂测验：”，写明这是模型演算或补充练习而非讲义原文，并在段内保留所用讲义页的"
        " [[kp:ID]]；新算出的数值和自拟题干、选项、答案属于模型演算，不必出现在原页引文中。"
        "不得借“模型演算/随堂测验”标签冒充或篡改讲义原文、页码与表格数据。"
    )


def _paragraphs(text: str) -> list[str]:
    return [block.strip() for block in re.split(r"\n\s*\n", text or "") if block.strip()]


# Anaphoric markers only — a plainly new question that happens to carry an
# interrogative ("怎么计算圆的面积？") or a bare topic noun ("光合作用？")
# must not be dragged onto the old topic. Bare prompts made of nothing but
# interrogatives ("为什么？") still count as follow-ups.
# Referent-bearing forms only — a lone 那 inside an entity name
# ("巴塞罗那属于哪个国家？") is not anaphora, so hints are deictic
# compounds, discourse connectives, a sentence-initial 这/那/它, or
# English deictics.
_FOLLOWUP_HINTS = re.compile(
    r"(这(?:个|些|样|么|种|条|项|部|页|里|次|回|边|点|步|时)|"
    r"那(?:个|些|样|么|种|次|里|回|边|点|步|时)|"
    r"它(?:们|的|在|是|指|要|能|会|叫|本身)|"
    r"此(?:处|时|前|外|事|法|点|步)|"
    r"其中|其余|其它|上述|前述|前面|之前|刚才|"
    r"接着|继续|然后|所以|另外|还有|别的|"
    r"^[这那它]|"
    r"\b(this|that|it|they|those|these|them|so)\b)",
    re.IGNORECASE,
)
_BARE_INTERROGATIVE = re.compile(
    r"^(?:为什么|为何|怎么[样]?|如何|咋|呢|吗|吧|啊|哈|"
    r"why|how|what|so|\?|？|!|！|\s)+$",
    re.IGNORECASE,
)


def looks_like_followup(question: str) -> bool:
    text = (question or "").strip()
    return bool(_FOLLOWUP_HINTS.search(text)) or bool(_BARE_INTERROGATIVE.fullmatch(text))


def scoped_search_question(question: str, hint: str) -> str:
    if hint and looks_like_followup(question):
        return f"{hint[:160]} {question}"
    return question


def general_reference_body(text: str) -> str:
    """Keep whole paragraphs that do not claim a course citation or locator."""
    return "\n\n".join(block for block in _paragraphs(text) if not _SOURCE_LOCATOR.search(block))


def verify_citations(
    answer: str,
    allowed: dict[str, tuple[str, str]],
    *,
    current_versions: dict[str, str] | None = None,
) -> CitationReport:
    """Check the answer's markers against the passages it was actually given.

    ``allowed`` maps a knowledge-point id to ``(material_id, version)`` as they
    were when the passage was handed to the model. ``current_versions`` maps a
    material id to its version right now, so a citation whose file changed after
    the answer was written is reported as stale instead of accepted.
    """
    report = CitationReport()
    blocks = _paragraphs(answer)
    report.paragraphs = len(blocks)
    for block in blocks:
        if not CITATION_PATTERN.search(block) and len(block) >= CLAIM_PARAGRAPH_CHARS:
            report.paragraphs_without_citation += 1
    for point_id in CITATION_PATTERN.findall(answer or ""):
        if point_id not in report.cited:
            report.cited.append(point_id)
        if point_id not in allowed:
            if point_id not in report.unknown:
                report.unknown.append(point_id)
            continue
        material_id, version = allowed[point_id]
        if current_versions is not None and current_versions.get(material_id) != version:
            if point_id not in report.stale:
                report.stale.append(point_id)
    return report


@dataclass(frozen=True)
class CitationRow:
    """A citation the server vouches for: its place and its quote are copied
    out of the stored original, never out of the model's prose."""

    point_id: str
    material_id: str
    version: str
    filename: str
    title: str
    page: int
    page_kind: str
    quote: str
    label: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "point_id": self.point_id,
            "material_id": self.material_id,
            "version": self.version,
            "filename": self.filename,
            "title": self.title,
            "page": self.page,
            "page_kind": self.page_kind,
            "quote": self.quote,
            "label": self.label,
        }


@dataclass(frozen=True)
class ParagraphCheck:
    """What the gate decided about one paragraph of a course answer."""

    kind: str  # grounded, interpretation, connector, supplementary or unsupported
    text: str
    citations: tuple[str, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            # The result event is persisted and sent to the client. Keep the
            # reason and citation IDs, never the rejected model prose.
            "text": "" if self.kind == "unsupported" else self.text,
            "citations": list(self.citations),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class GroundedAnswer:
    """The only shape a course answer may reach the student in.

    ``text`` holds the paragraphs whose in-course claims all resolve to a
    passage this turn actually read, at the version it read. Everything else is
    kept beside it, structured: supplemental paragraphs keep their own display
    type, and whatever could not be shown becomes a stated gap.
    """

    text: str
    checks: tuple[ParagraphCheck, ...] = ()
    citations: tuple[CitationRow, ...] = ()
    supplements: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    stale: tuple[str, ...] = ()
    withheld: tuple[ParagraphCheck, ...] = ()

    @property
    def cited(self) -> list[str]:
        return [row.point_id for row in self.citations]

    @property
    def paragraphs(self) -> int:
        return len(self.checks)

    @property
    def paragraphs_without_citation(self) -> int:
        return sum(1 for check in self.checks if check.reason == "uncited_claim")

    @property
    def ok(self) -> bool:
        """Whether every claim in the answer is backed by a passage of this turn."""
        if self.unknown or self.stale or self.paragraphs_without_citation or self.uses_user_image:
            return False
        return not any(check.kind == "unsupported" for check in self.checks)

    @property
    def partial(self) -> bool:
        """Whether substantive prose was withheld instead of shown."""
        return bool(self.withheld)

    @property
    def withheld_reasons(self) -> list[str]:
        reasons: list[str] = []
        for check in self.withheld:
            if check.reason and check.reason not in reasons:
                reasons.append(check.reason)
        return reasons

    @property
    def uses_user_image(self) -> bool:
        return any(check.reason == "user_image" for check in self.checks)

    @property
    def content_metadata(self) -> dict[str, object]:
        if self.uses_user_image:
            return {"course_grounding": "user_image", "answer_segments": self.answer_segments}
        interpreted = any(
            check.kind in {"interpretation", "derivation", "practice"} for check in self.checks
        )
        metadata: dict[str, object] = {
            "course_grounding": "source_anchored" if interpreted else "verified",
            "answer_segments": self.answer_segments,
        }
        if self.partial:
            metadata["grounding_notice"] = "withheld_content"
            metadata["withheld"] = len(self.withheld)
        return metadata

    @property
    def answer_segments(self) -> list[dict[str, object]]:
        if not self.text:
            return []
        return [
            {
                "text": check.text,
                "basis": check.reason or "verbatim",
                "citations": list(check.citations),
            }
            for check in self.checks
            if check.kind in {"grounded", "interpretation", "derivation", "practice"} and check.text
        ]

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "partial": self.partial,
            "withheld": len(self.withheld),
            "withheld_reasons": self.withheld_reasons,
            "notice": "withheld_content" if self.partial else "",
            "answer_segments": self.answer_segments,
            "cited": self.cited,
            "unknown": list(self.unknown),
            "stale": list(self.stale),
            "paragraphs": self.paragraphs,
            "paragraphs_without_citation": self.paragraphs_without_citation,
            "checks": [check.to_dict() for check in self.checks],
            "citations": [row.to_dict() for row in self.citations],
            "supplements": list(self.supplements),
            "gaps": list(self.gaps),
        }


_CONNECTOR_PHRASES = {
    "in short",
    "summary",
    "overall",
    "therefore",
    "so",
    "next",
    "first",
    "then",
    "finally",
    "note",
    "key idea",
    "in other words",
    "for example",
    "to summarize",
    "overview",
    "conclusion",
    "explanation",
    "definition",
    "example",
    "proof",
    "solution",
    "open the source",
    "read the next example",
    "概览",
    "定义",
    "示例",
    "例题",
    "解题步骤",
    "推导",
    "证明",
    "请打开原文",
    "请对照原文",
    "结论",
    "总结",
    "简言之",
    "总之",
    "因此",
    "所以",
    "接下来",
    "首先",
    "其次",
    "最后",
    "注意",
    "提示",
    "例如",
    "换句话说",
    "也就是说",
}
_CONNECTOR_SUFFIXES = frozenset({"", ".", "。", ",", "，", ":", "：", "!", "！", "?", "？"})
_CITATION_ENDINGS = _CONNECTOR_SUFFIXES | {";", "；", "…", "。)", "。）", ")", "）"}


def _approved_connector(text: str) -> str | None:
    """Emit only canonical terms, with finite heading depth and punctuation."""
    clean = text.strip()
    heading = re.match(r"^(#{1,6})\s+", clean)
    prefix = ""
    if heading:
        prefix = heading[1] + " "
        clean = clean[heading.end() :]
    clean = clean.strip("*_ ").strip()
    suffix = clean[-1:] if clean[-1:] in _CONNECTOR_SUFFIXES else ""
    word = clean.removesuffix(suffix).strip().casefold() if suffix else clean.casefold()
    if word not in _CONNECTOR_PHRASES:
        return None
    return prefix + word.capitalize() + suffix


_EN_PREDICATE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|has|have|had|means?|requires?|causes?|"
    r"contains?|equals?|can|cannot|must|should|will|would|does|do|did)\b",
    re.IGNORECASE,
)
_CN_PREDICATE = re.compile(
    "(?:是|为|带|有|等于|属于|包含|导致|要求|需要|能够|可以|不能|不可|必须|应当|产生|表示|说明)"
)
_GUIDANCE_START = re.compile(
    r"(?:please\b|try\b|open\b|read\b|review\b|practice\b|retry\b|you\s+(?:can|should|may)\b|let's\b|请|试着|建议|你可以|重试|打开|阅读|练习)",
    re.IGNORECASE,
)


def _display_text(text: str) -> str:
    lead = _PARAGRAPH_LEAD.sub("", text.strip())
    lead = re.sub(r"^(?:[-+*]|\d+[.)])\s+", "", lead)
    return lead.strip(" *_`")


def _exact_connector(text: str) -> bool:
    normalized = _display_text(text).casefold().strip(" \t\n。.,，:：!！?？")
    return normalized in _CONNECTOR_PHRASES


def _is_independent_assertion(text: str) -> bool:
    """Whether a short uncited unit states something rather than connects it.

    Short length alone is not the test: titles, questions, discourse markers and
    learner-directed guidance may stand beside a cited answer, but a declarative
    unit — even a very short one — is an independent claim and needs its own
    marker. Without terminal punctuation, a predicative verb is enough to keep
    a factual heading-like line from slipping through merely by omitting 。.
    """
    body = _display_text(text)
    if not body or not re.search(r"[A-Za-z\u4e00-\u9fff]", body):
        return False
    if _exact_connector(body):
        return False
    if body.rstrip().endswith(("?", "？")):
        return False
    if _GUIDANCE_START.match(body):
        return False
    if body.rstrip().endswith((".", "。", "!", "！")):
        return True
    return bool(_EN_PREDICATE.search(body) or _CN_PREDICATE.search(body))


_MARKER_STOPS = "。！？；，、.!?;,"
_STOP_AROUND_MARKERS = re.compile(
    rf"([{_MARKER_STOPS}])(?:\s*{CITATION_PATTERN.pattern})+\s*[{_MARKER_STOPS}]"
)
#: An innermost bracket pair, CJK or ASCII. A citation marker written inside one
#: is stripped with every other, and what remains is then a broken bracket rather
#: than a sentence: either nothing is left in it at all, or it ends on the very
#: reference verb — 见 / see / cf. — whose object the citation was
#: (``（英文版同一表述见 ）。``). Those pairs are removed whole; a bracket whose
#: own words survive the stripping (``（见第 3 页）``) is ordinary text and stays.
_INNERMOST_PARENS = re.compile(r"（[^（）]*）|\([^()]*\)")
_REFERENCE_TAIL = re.compile(
    r"(?:参阅|参见|详见|参考|对照|对比|见|cf\.?|see|refer(?:ence)?)\s*$", re.I
)
_PUNCT_ONLY = re.compile(r"[\s，。、；：！？,.;:!?…—\-·]*")
#: Doubled stops a bracket removal can leave behind. Exclamation and question
#: marks are excluded: their doubling is legitimate emphasis, never residue.
_DOUBLED_STOP = re.compile(r"([，。、；,;])\1+")


def _strip_citation_parentheticals(block: str) -> str:
    """Drop brackets whose only business was housing a citation marker."""

    def replace(match: re.Match[str]) -> str:
        pair = match.group(0)
        inner = pair[1:-1]
        if not CITATION_PATTERN.search(inner):
            return pair
        cleaned = re.sub(r"\s+", " ", CITATION_PATTERN.sub("", inner)).strip()
        if cleaned and not _PUNCT_ONLY.fullmatch(cleaned) and not _REFERENCE_TAIL.search(cleaned):
            return pair[0] + cleaned + pair[-1]
        return ""

    return _INNERMOST_PARENS.sub(replace, block)


def _paragraph_body(block: str) -> str:
    """A paragraph with its citation markers and stray marker spacing removed.

    ``说完。[[kp:a]]。`` closes one sentence: the stop repeated after the marker
    must not survive as a second, empty sentence once the marker is gone.
    """
    text = CITATION_PATTERN.sub(
        "",
        _STOP_AROUND_MARKERS.sub(
            lambda doubled: doubled[0][-1] if doubled[1] in "，、," else doubled[1],
            _strip_citation_parentheticals(block),
        ),
    )
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([，。、；：！？,.;:!?])", r"\1", text)
    return _DOUBLED_STOP.sub(r"\1", text).strip()


#: Punctuation and spacing that may sit between a citation marker and the claim
#: it closes without breaking the unit.
_UNIT_PUNCT = " \t\r\n.,!?;:，。！？；：、…）)"


def _display_math_len(text: str) -> int:
    """Length of the ``$$…$$`` display block opening ``text``, else 0."""
    if not text.startswith("$$"):
        return 0
    closing = text.find("$$", 2)
    if closing < 0:
        return 0
    return closing + 2


def _table_len(text: str) -> int:
    """Length of the pipe-table opening ``text`` — at least two rows — else 0."""
    pos = 0
    rows = 0
    for line in text.splitlines(keepends=True):
        if re.match(r"[ \t]*\|", line):
            pos += len(line)
            rows += 1
        else:
            break
    return pos if rows >= 2 else 0


def _strip_attachments_and_punct(text: str) -> str:
    """Drop leading punctuation, whitespace and whole display-math or table blocks,
    repeatedly. Whatever remains starts with prose: a citation unit may extend over
    formulas and tables laid out inside it, never over another written claim."""
    rest = text
    while True:
        rest = rest.lstrip(_UNIT_PUNCT)
        if not rest:
            return ""
        consumed = _display_math_len(rest) or _table_len(rest)
        if not consumed:
            return rest
        rest = rest[consumed:]


def _block_kind(block: str) -> str:
    """Whether the whole paragraph is one display attachment: math or table."""
    stripped = block.strip()
    if not stripped:
        return ""
    if _display_math_len(stripped) and not _strip_attachments_and_punct(stripped):
        return "math"
    if _table_len(stripped) and not _strip_attachments_and_punct(stripped):
        return "table"
    return ""


def _citation_tail(block: str) -> tuple[bool, bool]:
    """(ends-in-citation, announced) — whether the block closes on a citation
    marker (trailing display attachments allowed) with only punctuation after it,
    and whether a colon there announces what follows."""
    matches = list(CITATION_PATTERN.finditer(block))
    if not matches:
        return False, False
    last = matches[-1]
    after = block[last.end() :]
    if _strip_attachments_and_punct(after):
        return False, False
    colon = block[: last.start()].rstrip().endswith((":", "：")) or after.strip().startswith(
        (":", "：")
    )
    return True, colon


def _merge_direction(blocks: list[str], index: int, kind: str) -> int:
    prev_cited, prev_colon = _citation_tail(blocks[index - 1]) if index else (False, False)
    next_cited = index + 1 < len(blocks) and bool(CITATION_PATTERN.search(blocks[index + 1]))
    if kind == "table":
        # Data displays follow the sentence that announces them.
        if prev_cited:
            return -1
        if next_cited:
            return 1
        return 0
    # A formula is read into the sentence that interprets it, unless a colon
    # explicitly introduces it.
    if prev_cited and prev_colon:
        return -1
    if next_cited:
        return 1
    if prev_cited:
        return -1
    return 0


#: A paragraph ending here is a sentence fragment, not a claim: the thought is
#: continued by what follows (a display formula, a quotation, the rest of the
#: sentence). Sentences never end in these, so nothing complete can end in one.
_FRAGMENT_END = re.compile(r"(?:[，,、：:；;]|则|而|且|或|及|和|与|为|是|即|称|把|将|得|以)$")


def _is_continuation_fragment(block: str) -> bool:
    """Whether the paragraph is the opening half of a sentence continued elsewhere."""
    stripped = block.rstrip()
    if not stripped or CITATION_PATTERN.search(block):
        return False
    if heading_parts(stripped):
        return False
    # An approved connector ("In short:", "也就是说：") is meant to stand alone;
    # folding it into the cited block would only hide it from that machinery.
    if _approved_connector(stripped) or _exact_connector(stripped):
        return False
    return bool(_FRAGMENT_END.search(stripped))


def _chain_leads_to_citation(block: str) -> bool:
    # Only a chain that already holds its marker is a home for the fragment:
    # merging into a bare attachment first would dissolve the attachment's own
    # block shape before it found the sentence citing it.
    return bool(CITATION_PATTERN.search(block))


def _merge_attachment_blocks(blocks: list[str]) -> list[str]:
    """Fold blank-line-separated display math and tables into the citation unit
    they belong to instead of dropping them as uncited paragraphs of their own.

    A marker closes the claim before it, so a table or formula is evidence for
    the sentence that cites it: it joins the cited block that introduces it, or
    the cited continuation that interprets it. The opening half of a sentence the
    display math interrupts (``设 A、B 为两个事件，且 P(B)>0，则``) rides along
    with it, since the fragment claims nothing on its own. A block with no cited
    neighbour stays untouched — it remains a claim the courseware cannot back,
    and the merged unit still has every sentence and number in it checked
    against the same passages.
    """
    merged = list(blocks)
    while True:
        for index, block in enumerate(merged):
            kind = _block_kind(block)
            if kind:
                direction = _merge_direction(merged, index, kind)
                if direction < 0:
                    merged[index - 1] = merged[index - 1] + "\n\n" + block
                    del merged[index]
                    break
                if direction > 0:
                    merged[index + 1] = block + "\n\n" + merged[index + 1]
                    del merged[index]
                    break
            elif (
                _is_continuation_fragment(block)
                and index + 1 < len(merged)
                # A blockquote unit is verified as a verbatim excerpt with its
                # own shape; folding the lead-in into it would break that.
                and not merged[index + 1].lstrip().startswith(">")
                and _chain_leads_to_citation(merged[index + 1])
            ):
                merged[index + 1] = block + "\n\n" + merged[index + 1]
                del merged[index]
                break
        else:
            return merged


def _paragraph_units(paragraph: str) -> Iterable[str]:
    """A marker closes the preceding claim. Adjacent markers may cite it jointly."""
    start = 0
    markers = list(CITATION_PATTERN.finditer(paragraph))
    for index, marker in enumerate(markers):
        next_start = markers[index + 1].start() if index + 1 < len(markers) else len(paragraph)
        between = paragraph[marker.end() : next_start]
        if not _strip_attachments_and_punct(between):
            continue
        yield paragraph[start : marker.end()].strip()
        start = marker.end()
    remaining = paragraph[start:].strip()
    if start:
        remaining = remaining.lstrip(" \t\r\n.,!?;:，。！？；：、")
    if remaining:
        yield remaining


def _citation_units(answer: str) -> Iterable[str]:
    """A marker closes the preceding claim. Adjacent markers may cite it jointly.

    Display math and pipe tables are the evidence layout of the claim around
    them, not claims of their own: they ride on the citation unit they sit
    inside, and their numbers are checked with the rest of that unit.
    """
    for paragraph in _merge_attachment_blocks(_paragraphs(answer)):
        yield from _paragraph_units(paragraph)


def _cn_int(token: str) -> float:
    """Small Chinese numeral used inside 分之/成 expressions; 0 when ambiguous."""
    token = token.strip()
    if not token:
        return 0.0
    if token.isdigit():
        return float(token)
    if token in _CN_DIGITS:
        return float(_CN_DIGITS[token])
    if token in ("十", "百", "千"):
        return {"十": 10.0, "百": 100.0, "千": 1000.0}[token]
    head, sep, tail = token.partition("十")
    if not sep or (head and head not in _CN_DIGITS) or (tail and tail not in _CN_DIGITS):
        return 0.0
    tens = _CN_DIGITS.get(head, 1) if head else 1
    ones = _CN_DIGITS.get(tail, 0) if tail else 0
    return float(tens * 10 + ones)


@dataclass(frozen=True)
class _Quantity:
    value: float
    slack: float
    vague: bool = False
    unit: str = ""


def _parse_number(raw: str) -> _Quantity | None:
    """Scale percentages to fractions but retain explicit units for comparison."""
    text = raw.strip()
    head = re.match(r"[-+±]?\d[\d,]*(?:\.\d+)?", text)
    if head is None:
        return None
    core = head.group(0).replace(",", "").replace("±", "")
    try:
        value = float(core)
    except ValueError:
        return None
    decimals = len(core.lstrip("+-").partition(".")[2])
    slack = 0.5 * (10**-decimals)
    unit = text[head.end() :].strip()
    if unit in {"%", "percent"}:
        value /= 100.0
        slack /= 100.0
        unit = "%"
    elif unit in {"名", "位"}:
        unit = "人"
    return _Quantity(value, slack, unit=unit)


def _numeric_items(text: str) -> list[_Quantity]:
    """Numbers a text asserts, with their units and rounding tolerances.

    ``slack`` is the writer's own rounding tolerance: half a unit of the last
    written digit for numerals, the wider ``_WORD_SLACK`` for spelled-out and
    fractional forms whose value is inherently approximate. ``vague`` marks
    items from the approximate forms — on the evidence side only vague items
    lend their slack to a claim; digit evidence contributes just its relative
    tolerance, so a quote of "2.4" does not excuse a claim of "2.5".
    """
    text = text.translate(_NUMERIC_WIDTH)
    items: list[_Quantity] = []
    fraction_spans: list[tuple[int, int]] = []
    for match in _FRACTION_PATTERN.finditer(text):
        numerator = _parse_number(match.group(0).partition("/")[0])
        denominator = _parse_number(match.group(0).rpartition("/")[2])
        if numerator and denominator and denominator.value:
            items.append(_Quantity(numerator.value / denominator.value, _WORD_SLACK, True))
            fraction_spans.append(match.span())
    for match in _CN_FRACTION_PATTERN.finditer(text):
        numerator = _cn_int(match.group("num"))
        denominator = _cn_int(match.group("den"))
        if numerator and denominator:
            items.append(_Quantity(numerator / denominator, _WORD_SLACK, True))
            fraction_spans.append(match.span())
    word_fraction_spans: list[tuple[int, int]] = []
    for match in _WORD_FRACTION_PATTERN.finditer(text):
        words = match.group(0).lower().split()
        numerator = _WORD_NUMERATORS.get(words[0], 0.0)
        denominator = _WORD_DENOMINATORS.get(words[-1], 0.0)
        if numerator and denominator:
            items.append(_Quantity(numerator / denominator, _WORD_SLACK, True))
            word_fraction_spans.append(match.span())
    for match in _WORD_UNARY_PATTERN.finditer(text):
        # "three halves" is 1.5, not a separate claim of 0.5: the bare-word
        # form only counts where the longer fraction form did not consume it.
        if any(s <= match.start() and match.end() <= e for s, e in word_fraction_spans):
            continue
        items.append(_Quantity(0.5, _WORD_SLACK, True))
    for match in _CN_CHENG_PATTERN.finditer(text):
        char = match.group(0)[0]
        digit = 10.0 if char == "十" else float(_CN_DIGITS.get(char, 0))
        if digit:
            items.append(_Quantity(digit / 10.0, _WORD_SLACK, True))
    for _ in _CN_HALF_PATTERN.finditer(text):
        items.append(_Quantity(0.5, _WORD_SLACK, True))
    for match in _NUMBER_PATTERN.finditer(text):
        # Digits in identifiers such as CS101 or RFC8417 are part of the
        # name. Quantities, including numbers next to a Chinese unit, still count.
        if match.start() and re.fullmatch(r"[A-Za-z_]", text[match.start() - 1]):
            continue
        if any(s <= match.start() and match.end() <= e for s, e in fraction_spans):
            continue
        parsed = _parse_number(match.group(0))
        if parsed is not None:
            items.append(parsed)
    return items


def _numeric_claim_backed(claim: _Quantity, evidence: list[_Quantity]) -> bool:
    """Whether some cited number carries this claim within its own precision."""
    for item in evidence:
        if claim.unit and item.unit and claim.unit != item.unit:
            continue
        # A head count is exact, including when the table gives just the integer.
        if "人" in (claim.unit, item.unit):
            if claim.value == item.value:
                return True
            continue
        tolerance = max(
            0.005 * abs(item.value),
            claim.slack,
            item.slack if item.vague else 0.0,
            1e-9,
        )
        if abs(claim.value - item.value) <= tolerance:
            return True
    return False


def _supplement_body(block: str) -> str | None:
    """The paragraph's text if it declares itself as coming from outside the
    courseware, otherwise ``None``."""
    lead = _PARAGRAPH_LEAD.sub("", block)
    lowered = lead.lower()
    for prefix in SUPPLEMENT_PREFIXES:
        if lowered.startswith(prefix.lower()):
            return lead[len(prefix) :].strip()
    return None


#: Declarations for model-computed teaching that is based on a cited handout
#: rule but is not a quotation or factual claim about the handout itself:
#: worked examples with new numbers, and self-written practice/quizzes.
_TEACHING_LABEL_PATTERN = re.compile(
    r"^(?:#{1,6}\s*)?(?P<wrap>\*{1,3}|_{1,3})?\s*(?P<label>"
    r"模型演算|教学演算|演算示例|示例演算|示例练习|随堂测验|随堂练习|补充练习|自拟练习|"
    r"worked\s+example|model\s+(?:derivation|calculation)|derivation|"
    r"practice\s+(?:quiz|exercise|questions?)|practice"
    r")\s*(?:[（(][^）)\n]{0,80}[）)])?\s*"
    r"(?(wrap)(?:(?P=wrap)\s*[:：]|[:：](?P=wrap))|[:：])\s*(?P<body>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_PRACTICE_LABEL_PATTERN = re.compile(r"随堂|练习|测验|practice|quiz", re.IGNORECASE)

# Source values and data containers always bind their numbers to the evidence,
# even in a sentence that also applies a formula.
_SOURCE_VALUE = re.compile(
    r"表\s*\d+|表格|数据表|图\s*\d+|图表|table\s*\d+|figure\s*\d+|"
    r"原文|原值|原数据|讲义原|source\s+(?:value|table|data|figure)",
    re.IGNORECASE,
)
_SOURCE_REFERENCE = re.compile(
    r"讲义|课件|教材|课本|资料|材料|第\s*\d+\s*页|handout|textbook|page\s*\d+|"
    r"course\s?ware|course\s?material|source\s+(?:text|page|material)|the\s+original",
    re.IGNORECASE,
)
# Only a leading instruction to apply a rule may introduce fresh example
# numbers. The page locator itself still has to match the cited page.
_FORMULA_APPLICATION = re.compile(
    r"^(?:按(?:照)?|依据|根据|套用|利用|应用)\s*(?:讲义|课件|教材|课本|资料|材料)"
    r"\s*(?:第\s*\d+\s*页)?\s*(?:中的?|的)?(?:条件概率)?公式\s*[,，]"
)
# A trailing page in an answer key locates the rule behind the exercise.
_ANSWER_KEY_PAGE = re.compile(r"(?<=[,，])\s*第\s*\d+\s*页(?=\s*[）)])")
_CJK_CHAR = re.compile(
    r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U000323af]"
)
_QUOTED_SPAN = re.compile(r"“([^”]+)”|「([^」]+)」|\"([^\"]+)\"")


def _declared_teaching(block: str) -> tuple[str, str] | None:
    """Return ``(kind, body)`` for a labelled model-derivation/practice block."""
    match = _TEACHING_LABEL_PATTERN.match(block.strip())
    if match is None:
        return None
    body = match.group("body").strip()
    if not body:
        return None
    kind = "practice" if _PRACTICE_LABEL_PATTERN.search(match.group("label")) else "derivation"
    return kind, body


def _teaching_heading_kind(paragraph: str) -> str | None:
    """Kind of a stand-alone teaching label line, else ``None``."""
    stripped = paragraph.strip()
    if not stripped or "\n" in stripped:
        return None
    match = _TEACHING_LABEL_PATTERN.match(stripped)
    if not match or match.group("body"):
        return None
    return "practice" if _PRACTICE_LABEL_PATTERN.search(match.group("label")) else "derivation"


def _quoted_excerpts_match(block: str, quotes: Sequence[str]) -> bool:
    """A labelled teaching block may not smuggle in a fabricated source quote."""
    haystack = " ".join(" ".join(quote.split()) for quote in quotes).casefold()
    excerpts: list[str] = [
        next((value for value in match.groups() if value), "")
        for match in _QUOTED_SPAN.finditer(block)
    ]
    for line in block.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(">"):
            excerpts.append(stripped.lstrip(">").strip())
    for excerpt in excerpts:
        normalized = " ".join(excerpt.split()).strip('“”「」"…。.!！?？ ').casefold()
        minimum = 2 if _CJK_CHAR.search(normalized) else 3
        if len(normalized) >= minimum and normalized not in haystack:
            return False
    return True


def _teaching_source_numbers_match(block: str, quotes: Sequence[str], pages: set[int]) -> bool:
    """Numbers in an explicitly source-attributed sentence must match the page."""
    for sentence in _sentence_parts(CITATION_PATTERN.sub("", block)):
        if not _SOURCE_VALUE.search(sentence):
            if re.search(r"[（(]答案\s*[:：]", sentence):
                for locator in _ANSWER_KEY_PAGE.finditer(sentence):
                    if not numeric_claims_supported(locator.group(), quotes, pages=pages or None):
                        return False
                sentence = _ANSWER_KEY_PAGE.sub("", sentence)
            application = _FORMULA_APPLICATION.match(sentence)
            if application and not _SOURCE_REFERENCE.search(sentence[application.end() :]):
                sentence = application.group()
            elif not _SOURCE_REFERENCE.search(sentence):
                continue
        if not numeric_claims_supported(sentence, quotes, pages=pages or None):
            return False
    return True


def _review_units(answer: str, *, detect_teaching: bool = True) -> Iterable[object]:
    """Paragraph-level review units: a labelled teaching block stays whole.

    A stand-alone ``模型演算：`` / ``随堂测验：`` heading (or an inline labelled
    paragraph) opens a teaching block. Its scope continues over the following
    cited paragraphs until a new non-teaching heading line (for example
    ``## 讲义依据`` / ``### 结论``) switches the rest of the answer back to the
    ordinary strict review. Every paragraph in the block is still checked by
    the caller for unknown/stale ids, fabricated quotations and altered
    source facts; an uncited paragraph falls back to the ordinary rules.
    """
    active: str | None = None
    for paragraph in _merge_attachment_blocks(_paragraphs(answer)):
        if not detect_teaching:
            yield from _paragraph_units(paragraph)
            continue
        heading_kind = _teaching_heading_kind(paragraph)
        if heading_kind is not None:
            active = heading_kind
            continue
        if active is not None and heading_parts(paragraph.strip()) is not None:
            active = None
            yield from _paragraph_units(paragraph)
            continue
        declared = _declared_teaching(paragraph)
        if declared is not None:
            kind, body = declared
            active = kind
            if CITATION_PATTERN.search(paragraph):
                yield (kind, body, paragraph)
            else:
                yield from _paragraph_units(paragraph)
            continue
        if active is not None and CITATION_PATTERN.search(paragraph):
            yield (active, paragraph, paragraph)
            continue
        yield from _paragraph_units(paragraph)


def _page_start_matches(point_id: str, page: int, start: int) -> bool:
    """Whether one offered id wears this ``<page>_<start>`` pair structurally."""
    for shape in (_SPAN_ID_SHAPE, _PG_ID_SHAPE):
        matched = shape.fullmatch(point_id)
        if matched is not None and (int(matched.group(1)), int(matched.group(2))) == (page, start):
            return True
    return False


def _resolve_citation_id(written: str, passages: dict[str, "Passage"]) -> str:
    """Resolve one written marker body to a passage id of this turn.

    Offered knowledge-point ids carry a ``kp_`` prefix inside a ``[[kp:…]]``
    scheme, so the redundant prefix is predictably dropped when the id is
    copied into the marker. Exact matches win; otherwise the single
    ``kp_``-prefixed form of the written body resolves when — and only when —
    it is itself one of the offered ids. A ``<page>_<start>`` shorthand — the
    form a long span id is abbreviated to when it is not copied whole —
    resolves the same way: exactly one offered passage may wear the pair, so a
    pair shared across materials or passages never resolves. The acceptable
    set of knowledge points is unchanged: a fabricated, ambiguous or
    never-offered body still resolves to nothing and stays unknown.
    """
    if written in passages or written.startswith("kp_"):
        return written
    alias = f"kp_{written}"
    if alias in passages:
        return alias
    if _PAGE_START_SHORTHAND.fullmatch(written):
        page, start = (int(part) for part in written.split("_", 1))
        matches = [point_id for point_id in passages if _page_start_matches(point_id, page, start)]
        if len(matches) == 1:
            return matches[0]
    return written


_PREDICATION = re.compile(
    r"^(?P<subject>.+?)(?P<relation>\b(?:is|are|was|were|has|have|requires?|contains?|carries|must)\b|必须|需要|属于|保存|包含|带|是|为)(?P<object>.+)$",
    re.I,
)
_NEGATION = re.compile(
    r"\b(?:not|never|no)\b|不必|不是|不能|并?没有|并未|从未|未曾|未能|没|不|非|未", re.I
)
_NEGATED_COUNT = re.compile(rf"(\d+[人名位])(?:{_NEGATION.pattern})([\u3400-\u9fff]{{2}})")


_GENERIC_SOURCE_WORDS = frozenset(
    "must should shall says states requires must include according material abstract section "
    "provided given course text lecture notes source rule must page "
    "课文 教材 本文 本书 讲义 原文 课程 课堂 资料 来源 规定 要求 指出 表示 说明 必须 可以 需要 "
    "根据 应该 这个 这里 内容 提到 提示 认为 一定".split()
)
_SENTENCE_UNITS = re.compile(r"(?<=[。！？])|(?<=[.!?])\s+|\n")


def _unrelated_claim(text: str, originals: Sequence[str]) -> bool:
    """Withhold same-script assertions with no shared term, checking each sentence.

    Different scripts may be a translation. Overlapping terms are evidence of a
    possible topic, never proof that the proposed interpretation follows.
    """
    source = " ".join(originals)
    source_terms = token_set(source) - _GENERIC_SOURCE_WORDS
    if not source_terms:
        return False
    source_has_han = bool(re.search(r"[\u4e00-\u9fff]{2}", source))
    source_has_latin = bool(re.search(r"[a-zA-Z]{3}", source))
    for sentence in _SENTENCE_UNITS.split(text):
        sentence = sentence.strip()
        if not sentence or not _is_independent_assertion(sentence):
            continue
        has_han = bool(re.search(r"[\u4e00-\u9fff]{2}", sentence))
        has_latin = bool(re.search(r"[a-zA-Z]{3}", sentence))
        if (has_han and not source_has_han) or (has_latin and not source_has_latin):
            continue
        # Short headings and anaphoric guidance often name no topic themselves.
        if has_han:
            if len(re.findall(r"[\u4e00-\u9fff]", sentence)) < 9:
                continue
        elif len(re.findall(r"[a-zA-Z]+", sentence)) < 4:
            continue
        terms = token_set(sentence) - _GENERIC_SOURCE_WORDS
        if len(terms) >= 2 and terms.isdisjoint(source_terms):
            return True
    return False


# A declared quotation has a stricter contract than an ordinary explanation.
# Keep the quoted words themselves as the student's verified excerpt.
_ATTRIBUTED_QUOTE = re.compile(
    r"""^(?:(?:讲义|原文|课件|课文|教材|资料|文中|作者|材料)[^“「"\n]{0,24}(?:[：:]|写道|提到|指出)|"""
    r"""(?:the\s+)?(?:source|text|handout|notes|author|material)\s+(?:says?|states?|reads?|writes?)[:,]?)"""
    r"""\s*(?:“(?P<curly>[^”]+)”|「(?P<cjk>[^」]+)」|"(?P<plain>[^"]+)")\s*[。.！!]?\s*$""",
    re.I,
)
_CN_COLOR = re.compile(r"[红橙黄绿青蓝紫黑白灰棕粉褐]色")
_CN_HARDNESS = re.compile(r"软硬|硬度|变软|变硬|更软|更硬|柔软|坚硬")
_CN_EFFECT = re.compile(
    r"(改变|影响|增加|减少|降低|提高|产生|包含|需要|导致)([^，。；！？,;.!?]{1,32})"
)
_CN_NEGATIVE_END = re.compile(r"(?:不会|不再|不能|并未|没有|不|未)$")
_CN_CERTAIN_CHANGE = re.compile(
    r"(?:必然|必定|一定|肯定|总会|总是)(?:会)?(降低|提高|增加|减少|下降|上升|更[高低好差强弱])"
)
_CN_MOTION = (
    r"(?:弯|折弯|偏转|偏移|倾斜|滑|滚|移动|运动|旋转|转动|行驶|行进|流动|扩散|传播|漂移|折射|反射)"
)
_CN_DIRECTED_MOTION = re.compile(
    rf"(?:沿(?!用)|顺着|逆着|循着|朝|(?<!方)向|往|绕|顺时针|逆时针)[\u3400-\u9fff]{{0,24}}?{_CN_MOTION}"
    r"|(?:经由|借助|通过)(?!(?:对照|对比|比较|观察|分析|测量))[\u3400-\u9fff]{1,24}?(?:扩散|传播|流动|渗透|传导)"
    rf"|{_CN_MOTION}(?:上|下|进|出)(?:去|来)"
)
_CN_UNCONFIRMED = re.compile(r"是否|假设|假如|如果|倘若|若是|猜测|尚未|未确认|不一定|[？?]")
_CN_TENTATIVE = re.compile(r"可能|也许|或许")
_CN_UNDECIDED = re.compile(
    r"(?:无法|不能|难以)(?:据此)?(?:判断|断定|认定|确定)|(?:没有|并未)(?:说明|给出|确认)"
)
_CN_SOLE_DIFFERENCE = re.compile(
    r"(?:唯一|惟一)的?(?:差别|差异|区别|变化|变量|因素)|(?:仅有|只有)(?:一个|一种)(?:差别|差异|区别|变量|因素)"
)
_CN_COMPARISON_SCOPE = re.compile(r"(?:比较|对照)实验")
_CN_LOCAL_SCOPE = re.compile(r"本(?:次|轮|例|实验)|这(?:次|一轮)|这(?:个|项)(?:比较|对照)?实验")
_CN_CLAUSES = re.compile(r"[，。；！？：,;.!?:]|(?<!不)但(?:是)?|然而|不过")
_CN_STATEMENTS = re.compile(r"(?<=[。；！？;!?])|\n")
_CN_REPORT_LEAD = re.compile(
    r"^(?:(?:因此|所以|可见|于是|由此可见|也就是说|此时)|(?:在?实验中)?(?:观察到|观测到|可以看到|观察表明|实验表明))+"
)
_CN_MOTION_MODAL = re.compile(
    r"(?:将会|就会|会|将)(?=(?:沿|逆着|向|绕|[顺逆]时针|借助|通过)|" + _CN_MOTION + ")"
)


def _motion_clause(clause: str) -> str:
    """Normalize wording without combining the actor, path and motion of different clauses."""
    clause = _CN_REPORT_LEAD.sub("", clause.strip())
    clause = re.sub(r"顺着|循着|沿着", "沿", clause)
    clause = re.sub(r"往|朝", "向", clause)
    clause = re.sub(r"按?([顺逆]时针)(?:方向)?", r"\1", clause)
    clause = clause.replace("经由", "通过")
    return _CN_MOTION_MODAL.sub("", clause)


def _statements_with_context(text: str, previous: str = "") -> Iterable[tuple[str, str]]:
    for statement in _CN_STATEMENTS.split(text):
        if statement.strip():
            yield statement, previous
            previous = statement


def _motions(statement: str, previous: str) -> Iterable[tuple[str, str | None]]:
    clauses = _CN_CLAUSES.split(statement)
    for index, clause in enumerate(clauses):
        if _CN_DIRECTED_MOTION.search(clause) and not _CN_UNDECIDED.search(clause):
            motion = _motion_clause(clause)
            # A pronoun binds to this statement's introduction, never a noun from
            # a different observation elsewhere on the same page.
            antecedent: str | None = ""
            if motion.startswith(("它", "其")):
                context = clauses[:index] or _CN_CLAUSES.split(previous)
                antecedent = "".join(_motion_clause(part) for part in context) or None
            yield motion, antecedent


def _comparison_factor(statement: str) -> str:
    """Read the variable the source singles out, preserving its object and property."""
    for clause in _CN_CLAUSES.split(statement):
        exclusive = _CN_SOLE_DIFFERENCE.search(clause)
        if exclusive:
            before, after = clause[: exclusive.start()], clause[exclusive.end() :]
            if re.search(r"(?:不是|并非|并不|不算|是否|也许|可能)(?:是)?$", before):
                continue
            after = re.match(r"(?:就是|是|为|在于)(.+)", after)
            if after:
                factor = after[1]
            else:
                factor = re.split(r"让|使|把|将", before)[-1]
                factor = re.sub(r"(?:才是|就是|是|成为|作为|为)$", "", factor)
        else:
            limited = re.search(r"(?<![不非])(?:只|仅)(?:比较|改变)(.+)", clause)
            if not limited:
                continue
            factor = limited[1]
        factor = re.sub(r"[\"'“”「」*\s]", "", factor)
        factor = re.sub(r"^(?:本轮|本次|这一轮|这次)的?", "", factor)
        if re.fullmatch(
            r"(?:想|待|要|所要)?(?:比较|考察|研究)的(?:那个|这个)?(?:因素|变量)", factor
        ):
            return "待比较的因素"
        return factor
    return ""


def _unbacked_scoped_detail(text: str, originals: Sequence[str], previous: str = "") -> bool:
    """A topic match cannot establish a particular path, mechanism or exclusive comparison."""
    if not _CN_DIRECTED_MOTION.search(text) and not _CN_SOLE_DIFFERENCE.search(text):
        return False
    evidence = [item for quote in originals for item in _statements_with_context(quote)]
    for sentence, prior in _statements_with_context(text, previous):
        if _CN_SOLE_DIFFERENCE.search(sentence):
            generic = _CN_COMPARISON_SCOPE.search(sentence) and not _CN_LOCAL_SCOPE.search(sentence)
            factor = _comparison_factor(sentence)
            if not factor or not any(
                factor == _comparison_factor(source)
                and (
                    not generic
                    or (_CN_COMPARISON_SCOPE.search(source) and not _CN_LOCAL_SCOPE.search(source))
                )
                and not (_CN_UNCONFIRMED.search(source) or _CN_TENTATIVE.search(source))
                for source, _ in evidence
            ):
                return True
        for motion, antecedent in _motions(sentence, prior):
            if antecedent is None or not any(
                not _CN_UNCONFIRMED.search(source)
                and (not _CN_TENTATIVE.search(source) or _CN_TENTATIVE.search(motion))
                and (motion, antecedent) in _motions(source, source_prior)
                for source, source_prior in evidence
            ):
                return True
    return False


def _unsupported_change(text: str, originals: Sequence[str]) -> bool:
    """Reject specific newly asserted properties or reversed effects in Chinese prose."""
    source = " ".join(originals)
    if not re.search(r"[\u3400-\u9fff]{2}", source):
        return False
    asserted = re.sub(
        r"(?:没有给出|没有说明|并未给出|并未提到|无法判断|不能据此认定)[^，。；！？,;.!?]*",
        "",
        text,
    )
    if any(color not in source for color in _CN_COLOR.findall(asserted)):
        return True
    if _CN_HARDNESS.search(asserted) and not re.search(r"软|硬", source):
        return True
    for clause in re.split(r"[，。；！？,;.!?]", asserted):
        if re.search(r"(?:如果|假如|若|倘若)", clause) and not re.search(
            r"就|则|一定|必然", clause
        ):
            continue
        for variants in (
            ("降低", "下降", "减少", "减弱", "变差", "更差", "变低", "更低"),
            ("提高", "上升", "增加", "增强", "变好", "更好", "变高", "更高"),
        ):
            if any(word in clause for word in variants) and not any(
                word in source for word in variants
            ):
                return True
    for effect in _CN_EFFECT.finditer(text):
        matching = list(re.finditer(re.escape(effect[0]), source))
        negative = bool(_CN_NEGATIVE_END.search(text[: effect.start()]))
        if matching and all(
            bool(_CN_NEGATIVE_END.search(source[: term.start()])) != negative for term in matching
        ):
            return True
    source_changes = {change[1] for change in _CN_CERTAIN_CHANGE.finditer(source)}
    return any(change[1] not in source_changes for change in _CN_CERTAIN_CHANGE.finditer(text))


def source_wording(text: str, quotes: Sequence[str], *, previous: str = "") -> tuple[str, str]:
    """Separate literal source text from a model explanation linked to it."""

    def comparable(value: str) -> str:
        value = value.translate(_NUMERIC_WIDTH)
        value = re.sub(r"^\s*(?:[-*+>]\s+|\d+[.)]\s+)", "", value.strip())
        return re.sub(r"\s+", " ", _paragraph_body(value)).strip(" 。.!！?？").casefold()

    claim = comparable(text)
    originals = list(dict.fromkeys(q.strip() for q in quotes if q.strip()))
    units = [
        unit.strip()
        for quote in originals
        for unit in [quote, *re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n", quote)]
        if unit.strip()
    ]
    # A verbatim pronoun can still be attached to a different subject by
    # changing the immediately preceding sentence of the proposed explanation.
    if text.strip() in units:
        if (
            previous
            and any(antecedent for _, antecedent in _motions(text, previous))
            and _unbacked_scoped_detail(text, originals, previous)
        ):
            return "", "unsupported_scoped_detail"
        return text, "verbatim"
    if text.lstrip().startswith(">"):
        quoted = re.sub(r"(?m)^\s*> ?", "", text).strip()
        if quoted in units:
            return quoted, "verbatim"
    attributed = _ATTRIBUTED_QUOTE.fullmatch(text.strip())
    if attributed:
        excerpt = next(
            value for value in attributed.groupdict().values() if value is not None
        ).strip()

        # A whole sentence preserves negations and word boundaries. Match normalized
        # whitespace, then display the stored wording, including its punctuation.
        def quote_sentence(value: str) -> str:
            return " ".join(value.split()).rstrip("。.!！？?")

        target = quote_sentence(excerpt)
        for unit in units:
            if target and quote_sentence(unit) == target:
                return unit, "verbatim"
        return "", "quotation_mismatch"
    if _unbacked_scoped_detail(text, originals, previous):
        return "", "unsupported_scoped_detail"
    sentences = [comparable(unit) for unit in units]

    def positive_shape(value: str) -> str:
        value = re.sub(r"并?没(?=有\s*\d)", "", value)
        value = value.replace("不必", "必须").replace("不能", "能").replace("不是", "是")
        return _NEGATION.sub("", value).replace(" ", "")

    def inverted_polarity(sentence: str) -> bool:
        negative_claim = bool(_NEGATION.search(claim))
        if negative_claim == bool(_NEGATION.search(sentence)):
            return False
        if positive_shape(claim) == positive_shape(sentence):
            return True
        # A page lead-in or an extra object can hide the same contradiction
        # ("30人通过" versus "30人未通过考核"). Compare the counted predicate too.
        negative, affirmative = (claim, sentence) if negative_claim else (sentence, claim)
        counted = _NEGATED_COUNT.search(negative.replace(" ", ""))
        return bool(
            counted and re.search(rf"(?<!\d){counted[1]}{counted[2]}", affirmative.replace(" ", ""))
        )

    relation = _PREDICATION.match(claim)
    for sentence in sentences:
        source = _PREDICATION.match(sentence)
        changed_subject = bool(
            relation
            and source
            and relation["subject"].strip() != source["subject"].strip()
            and relation["relation"] == source["relation"]
            and relation["object"].strip() == source["object"].strip()
        )
        if inverted_polarity(sentence) or changed_subject:
            return "\n\n".join(
                "> " + quote.replace("\n", "\n> ") for quote in originals
            ), "source_excerpt"
    if _unrelated_claim(text, originals):
        return "", "unrelated_claim"
    if _unsupported_change(text, originals):
        return "", "unsupported_change"
    # Translations and derivations are useful, but a locator alone is no
    # proof of semantic entailment. The UI distinguishes this type from quotes.
    return text, "model_interpretation"


def _withhold_anchored(text: str, reason: str, quotes: Sequence[str]) -> list[tuple[str, str, str]]:
    """Keep a self-contained, printed opening when only a later physical detail lacks support."""
    if reason == "unsupported_scoped_detail":
        opening = re.match(r"^([^。，,；;！？]+)[。，,；;]\s*(.+)$", text.strip(), re.S)
        if opening:
            first = opening[1].strip()
            # A subordinate phrase or a detached pronoun does not make a fact
            # on its own. A complete source-clause boundary preserves negation.
            if (
                not re.match(
                    r"^(?:如果|假如|若|当|一旦|为了|由于|虽然|只要|除非|无论|是否|它们?会)", first
                )
                and re.search(
                    r"[\u3400-\u9fff](?:会|能|有|是|已经|产生|出现|留下|改变|形成)[\u3400-\u9fff]",
                    first,
                )
                and any(
                    _CN_CLAUSES.split(statement, 1)[0].strip() == first
                    and not _CN_UNCONFIRMED.search(statement)
                    for quote in quotes
                    for statement, _ in _statements_with_context(quote)
                )
            ):
                return [(first, first + "。", "source_excerpt"), (opening[2], "", reason)]
    return [(text, "", reason)]


_CONTENT_CHAR = re.compile(r"[0-9A-Za-z\u3400-\u9fff]")
# A sentence that leans on the one before it: an opening connective, a
# contrastive 则/却 right after its topic, or a demonstrative (这种“已知”)
# whose noun is only found in the sentence that was withheld.
_CONTINUATION = re.compile(
    r"^(?:而|但|然而|不过|则|却|因此|所以|于是|因而|从而|反之|相反|否则|并且|而且|"
    r"它|前者|后者|上述)"
    r"|^[^，,：:。！？；;]{1,12}?(?<![规原法准细否])(?:则|却|反而)"
    r"|^(?:however|but|therefore|thus|whereas)\b",
    re.I,
)
_DEMONSTRATIVE_NOUN = re.compile(
    r"(?:这种|这类|这样的|这个|这一|那种|此种)[“\"「『]?([\u3400-\u9fffA-Za-z]{2,4})"
)


def _continues(sentence: str, antecedent: str) -> bool:
    """Whether ``sentence`` only makes sense after ``antecedent``."""
    body = _display_text(sentence)
    if _CONTINUATION.search(body):
        return True
    first_clause = re.split(r"[，,：:。！？；;]", body, maxsplit=1)[0]
    return any(
        any(noun[:size] in antecedent for size in range(len(noun), 1, -1))
        for noun in _DEMONSTRATIVE_NOUN.findall(first_clause)
    )


def _sentence_parts(text: str) -> list[str]:
    """Sentences of a cited span; a stop with no words of its own joins the one before."""
    parts: list[str] = []
    for part in re.split(r"(?<=[。！？；;])", text):
        part = part.strip()
        if not part:
            continue
        if parts and not _CONTENT_CHAR.search(part):
            parts[-1] += part
        elif _CONTENT_CHAR.search(part):
            parts.append(part)
    return parts


def _without_detached_continuations(
    parts: list[tuple[str, str, str]],
) -> list[tuple[str, str, str]]:
    """Withhold a kept sentence with its withheld antecedent rather than show half a thought."""
    result: list[tuple[str, str, str]] = []
    for proposed, selected, basis in parts:
        if result and not result[-1][1] and selected and _continues(proposed, result[-1][0]):
            hidden, _, reason = result[-1]
            result[-1] = (hidden + proposed, "", reason)
            continue
        result.append((proposed, selected, basis))
    return result


def _anchored_parts(
    text: str, quotes: Sequence[str], other_pages: Sequence[str], question_terms: set[str]
) -> list[tuple[str, str, str]]:
    """A trailing locator can support a suffix of a mixed explanation, but not another page.

    The returned triples keep the provider's rejected text for the review and
    the separately checked wording for display. They never assign another
    page's locator to model text that was not actually cited against that page.
    """
    approved, basis = source_wording(text, quotes)
    if basis in {"verbatim", "quotation_mismatch"} or not re.search(
        r"[\u3400-\u9fff]{2}", " ".join(quotes)
    ):
        return [(text, approved, basis)]
    sentences = _sentence_parts(text)
    cited_terms = token_set(" ".join(quotes)) - _GENERIC_SOURCE_WORDS
    foreign_terms = [
        token_set(source) - cited_terms - _GENERIC_SOURCE_WORDS for source in other_pages
    ]

    def mismatch(sentence: str) -> bool:
        # A new subject offered as the mechanism (e.g. "X 已经…") needs
        # evidence of that subject, even when the rest repeats familiar nouns.
        for match in re.finditer(
            r"(?:^|[，,：:])\s*([\u3400-\u9fff]{2,8}?)(?:已经|会产生|能够产生)", sentence
        ):
            subject = match[1]
            if not any(subject in quote for quote in quotes) and subject not in {
                "我们",
                "它们",
                "这一步",
            }:
                return True
        for clause in re.split(r"[，,：:；;]|——", sentence):
            terms = token_set(clause) - _GENERIC_SOURCE_WORDS
            support = len(terms & cited_terms)
            for other in foreign_terms:
                more = terms & other
                if (len(more) >= 2 and len(more) > support) or (
                    not support and more & question_terms
                ):
                    return True
        return False

    if len(sentences) == 1:
        if mismatch(sentences[0]):
            return [(text, "", "different_source_or_subject")]
        return [(text, approved, basis)] if approved else _withhold_anchored(text, basis, quotes)

    judged = []
    for index, sentence in enumerate(sentences):
        if mismatch(sentence):
            judged.append((sentence, "", "different_source_or_subject"))
        else:
            selected, decision = source_wording(
                sentence, quotes, previous=sentences[index - 1] if index else ""
            )
            judged.append((sentence, selected, decision))
    if all(selected for _, selected, _ in judged) and approved:
        # An excerpt replaces the entire claim with its cited wording. Reusing
        # the paragraph here would silently reinstate the inverted sentence.
        for _, selected, decision in judged:
            if decision == "source_excerpt":
                return [(text, selected, decision)]
        return [(text, approved, basis)]
    # Do not move a trailing marker backwards across a rejected ending or a
    # change of source. An unsupported detail inside the same cited span can
    # be removed without hiding separately checked sentences around it.
    last_rejected = max(
        (i for i, (_, selected, _) in enumerate(judged) if not selected), default=-1
    )
    if last_rejected == len(judged) - 1 or last_rejected < 0:
        return _withhold_anchored(
            text, judged[last_rejected][2] if last_rejected >= 0 else basis, quotes
        )
    boundary = max(
        (
            i
            for i, (_, selected, reason) in enumerate(judged)
            if not selected and reason != "unsupported_scoped_detail"
        ),
        default=-1,
    )
    if boundary < 0:
        return _without_detached_continuations(judged)
    hidden = "".join(part for part, _, _ in judged[: boundary + 1])
    return _without_detached_continuations(
        [(hidden, "", judged[boundary][2]), *judged[boundary + 1 :]]
    )


def _table_cells(text: str) -> Iterable[tuple[str, str, list[_Quantity]]]:
    """Read Markdown and Office pipe tables, plus repeated label/value lines."""
    if "|" not in text and "\n" not in text:
        return
    headings: list[str] = []
    for line in text.translate(_NUMERIC_WIDTH).splitlines():
        if "|" in line:
            label, *cells = [cell.strip(" \t*_") for cell in line.strip().strip("|").split("|")]
            if not cells or re.fullmatch(r":?-+:?", label) or label.count("(") != label.count(")"):
                continue
        elif pair := re.fullmatch(r"(\S+)\s+(\d+(?:\.\d+)?%?)", line.strip()):
            label, cells = pair[1], [pair[2]]
        else:
            headings = []
            continue
        values = [_numeric_items(cell) for cell in cells]
        if not any(values):
            headings = cells
            continue
        for i, numbers in enumerate(values):
            if not label or not numbers:
                continue
            heading = headings[i] if i < len(headings) else ""
            if heading == "人数" and cells[i].isdigit():
                numbers = [_Quantity(numbers[0].value, 0, unit="人")]
            yield label, heading, numbers


def _table_numbers_supported(text: str, quotes: Sequence[str]) -> bool:
    """Bind a named row to its own values, including when restated as prose."""
    rows: dict[str, list[_Quantity]] = {}
    cells: dict[tuple[str, str], list[_Quantity]] = {}
    for quote in quotes:
        for label, heading, numbers in _table_cells(quote):
            rows.setdefault(label, []).extend(numbers)
            if heading:
                cells.setdefault((label, heading), []).extend(numbers)
    if not rows:
        return True
    for label, heading, claims in _table_cells(text):
        if label in rows:
            expected = cells.get((label, heading), rows[label])
            if not all(_numeric_claim_backed(claim, expected) for claim in claims):
                return False

    # Prefer the whole label if one label is a prefix of another. A new
    # label or clause ends the preceding row's scope.
    labels = "|".join(
        re.escape(label) for label in sorted(rows, key=len, reverse=True) if not label.isdigit()
    )
    if not labels:
        return True
    pattern = re.compile(rf"(?<![a-zA-Z])(?:{labels})(?![a-zA-Z])")
    for clause in re.split(r"[，。！？；;\n]|,(?!\d)", text.translate(_NUMERIC_WIDTH)):
        if "|" in clause:
            continue
        matches = list(pattern.finditer(clause))
        if len(matches) > 1 and "分别" in clause[matches[-1].end() :]:
            claims = _numeric_items(clause[matches[-1].end() :])
            if len(claims) != len(matches) or not all(
                _numeric_claim_backed(claim, rows[match[0]])
                for match, claim in zip(matches, claims)
            ):
                return False
            continue
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(clause)
            for claim in _numeric_items(clause[match.end() : end]):
                if not _numeric_claim_backed(claim, rows[match[0]]):
                    return False
    return True


# Match a whole page number or flag the first overlong element in a list.
# A long zero-padded locator must not fall back to matching a data value.
_PAGE_NUMBER = r"\d{1,8}(?!\d)"
_PAGE_LOCATOR = re.compile(
    rf"第\s*(?:{_PAGE_NUMBER}\s*[-–—~至到、,，和及]\s*第?\s*)*"
    rf"(?:{_PAGE_NUMBER}\s*[页頁]|(?P<long_cn>\d{{9}}))"
    rf"|\b(?:pages?|pp?\.|slides?)\s*(?:{_PAGE_NUMBER}\s*(?:[-–—,]|and|to)\s*)*"
    rf"(?:{_PAGE_NUMBER}|(?P<long_en>\d{{9}}))",
    re.I,
)


def numeric_claims_supported(
    text: str, quotes: Iterable[str], *, pages: Collection[int] | None = None
) -> bool:
    """Whether every number the text asserts is carried by the cited evidence.

    With ``pages`` (the cited passages' own pages), a page locator such as
    「第 6 页」 is a citation of that page rather than a quantity the quote must
    repeat: it passes only when it names a cited page, and fails otherwise
    even if the quote happens to contain the same digit.
    """
    if pages is not None:
        for locator in _PAGE_LOCATOR.finditer(text):
            if locator.lastgroup or any(
                int(number) not in pages for number in re.findall(_PAGE_NUMBER, locator[0])
            ):
                return False
        text = _PAGE_LOCATOR.sub(" ", text)
    claims = _numeric_items(text)
    if not claims:
        return True
    sources = list(quotes)
    evidence = [item for quote in sources for item in _numeric_items(quote)]
    return all(
        _numeric_claim_backed(claim, evidence) for claim in claims
    ) and _table_numbers_supported(text, sources)


def review_answer(
    answer: str,
    passages: dict[str, Passage],
    *,
    question: str = "",
    current_versions: dict[str, str] | None = None,
    verify_passage: Callable[[Passage], bool] | None = None,
    user_image: bool = False,
) -> GroundedAnswer:
    """Split a course answer into what may be shown and what may not.

    ``passages`` is the allow-list built from what this turn actually read,
    keyed by knowledge point. A paragraph survives as teaching only when every
    marker in it resolves there and the material's current version still matches
    the version that was read; markers that never resolved, or that went stale
    when the file changed or was removed, take their paragraph out of the answer
    and become a gap. Paragraphs that declare themselves supplementary are kept
    apart with their own display type, and a long paragraph with no marker is a
    claim the courseware cannot vouch for.
    """
    checks: list[ParagraphCheck] = []
    headings: dict[int, tuple[int, str]] = {}
    supplements: list[str] = []
    rows: list[CitationRow] = []
    seen: set[str] = set()
    unknown: list[str] = []
    stale: list[str] = []
    gaps: list[str] = []

    checked: dict[str, bool] = {}
    question_terms = token_set(question) - _GENERIC_SOURCE_WORDS

    def current(point_id: str) -> bool:
        passage = passages[point_id]
        if (
            current_versions is not None
            and current_versions.get(passage.material_id) != passage.version
        ):
            return False
        if verify_passage is None:
            return True
        if point_id not in checked:
            checked[point_id] = verify_passage(passage)
        return checked[point_id]

    for unit in _review_units(
        separate_heading_lines(answer, CITATION_PATTERN),
        detect_teaching=not user_image,
    ):
        if isinstance(unit, tuple):
            kind_name, body, paragraph = unit
            ids: list[str] = []
            for written in CITATION_PATTERN.findall(paragraph):
                point_id = _resolve_citation_id(written, passages)
                if point_id not in ids:
                    ids.append(point_id)
            missing = [point_id for point_id in ids if point_id not in passages]
            changed = [
                point_id for point_id in ids if point_id in passages and not current(point_id)
            ]
            for point_id in missing:
                if point_id not in unknown:
                    unknown.append(point_id)
            for point_id in changed:
                if point_id not in stale:
                    stale.append(point_id)
            if missing or changed:
                reason = "unknown_point" if missing else "stale_point"
                checks.append(
                    ParagraphCheck(
                        "unsupported",
                        _paragraph_body(CITATION_PATTERN.sub("", body)),
                        tuple(ids),
                        reason,
                    )
                )
                if "unreadable_citation" not in gaps:
                    gaps.append("unreadable_citation")
                continue
            text = _paragraph_body(body)
            quotes = [passages[point_id].quote for point_id in ids]
            cited_pages = {passages[point_id].page for point_id in ids}
            quoted_ok = _quoted_excerpts_match(body, quotes)
            numbers_ok = _teaching_source_numbers_match(body, quotes, cited_pages)
            if not quoted_ok or not numbers_ok:
                bad_reason = "quotation_mismatch" if not quoted_ok else "numeric_mismatch"
                checks.append(ParagraphCheck("unsupported", text, tuple(ids), bad_reason))
                if bad_reason not in gaps:
                    gaps.append(bad_reason)
                continue
            reason = "model_derivation" if kind_name == "derivation" else "practice_exercise"
            checks.append(ParagraphCheck(kind_name, text, tuple(ids), reason))
            for point_id in ids:
                if point_id in seen:
                    continue
                seen.add(point_id)
                passage = passages[point_id]
                rows.append(
                    CitationRow(
                        point_id=passage.point_id,
                        material_id=passage.material_id,
                        version=passage.version,
                        filename=passage.filename,
                        title=passage.title,
                        page=passage.page,
                        page_kind=passage.page_kind,
                        quote=passage.quote,
                        label=unit_label(passage.page_kind, passage.page),
                    )
                )
            continue
        block = unit
        ids: list[str] = []
        for written in CITATION_PATTERN.findall(block):
            point_id = _resolve_citation_id(written, passages)
            if point_id not in ids:
                ids.append(point_id)
        text = _paragraph_body(block)

        if ids:
            missing = [point_id for point_id in ids if point_id not in passages]
            changed = [
                point_id for point_id in ids if point_id in passages and not current(point_id)
            ]
            for point_id in missing:
                if point_id not in unknown:
                    unknown.append(point_id)
            for point_id in changed:
                if point_id not in stale:
                    stale.append(point_id)
            if missing or changed:
                reason = "unknown_point" if missing else "stale_point"
                checks.append(ParagraphCheck("unsupported", text, tuple(ids), reason))
                if "unreadable_citation" not in gaps:
                    gaps.append("unreadable_citation")
                continue
            tail = ""
            citations_in_block = list(CITATION_PATTERN.finditer(block))
            if citations_in_block:
                tail = block[citations_in_block[-1].end() :]
            if tail.strip() not in _CITATION_ENDINGS and _strip_attachments_and_punct(tail):
                if user_image:
                    checks.append(ParagraphCheck("interpretation", text, (), "user_image"))
                    continue
                checks.append(ParagraphCheck("unsupported", text, tuple(ids), "uncited_claim"))
                if "uncited_claim" not in gaps:
                    gaps.append("uncited_claim")
                continue
            if not numeric_claims_supported(
                text,
                (passages[point_id].quote for point_id in ids),
                pages={passages[point_id].page for point_id in ids},
            ):
                if user_image:
                    # The image can supply values, but the cited text cannot vouch for them.
                    checks.append(ParagraphCheck("interpretation", text, (), "user_image"))
                    continue
                checks.append(ParagraphCheck("unsupported", text, tuple(ids), "numeric_mismatch"))
                if "numeric_mismatch" not in gaps:
                    gaps.append("numeric_mismatch")
                continue
            cited_pages = {
                (passages[point_id].material_id, passages[point_id].page) for point_id in ids
            }
            others = [
                p.quote for p in passages.values() if (p.material_id, p.page) not in cited_pages
            ]
            emitted = False
            for proposed, selected, basis in _anchored_parts(
                text, [passages[key].quote for key in ids], others, question_terms
            ):
                if not selected:
                    checks.append(ParagraphCheck("unsupported", proposed, tuple(ids), basis))
                    if basis not in gaps:
                        gaps.append(basis)
                    continue
                kind = "interpretation" if basis == "model_interpretation" else "grounded"
                checks.append(
                    ParagraphCheck(kind, selected, tuple(ids), basis if basis != "verbatim" else "")
                )
                emitted = True
            if not emitted:
                continue
            for point_id in ids:
                if point_id in seen:
                    continue
                seen.add(point_id)
                passage = passages[point_id]
                rows.append(
                    CitationRow(
                        point_id=passage.point_id,
                        material_id=passage.material_id,
                        version=passage.version,
                        filename=passage.filename,
                        title=passage.title,
                        page=passage.page,
                        page_kind=passage.page_kind,
                        quote=passage.quote,
                        label=unit_label(passage.page_kind, passage.page),
                    )
                )
            continue

        if user_image:
            checks.append(ParagraphCheck("interpretation", block, (), "user_image"))
            continue
        supplement = _supplement_body(block)
        if supplement is not None:
            checks.append(ParagraphCheck("supplementary", supplement, (), "supplementary"))
            if supplement:
                supplements.append(supplement)
            continue

        connector = _approved_connector(text)
        heading = heading_parts(text)
        if heading:
            headings[len(checks)] = heading
        if connector is None and question and heading:
            current_quotes = [passage.quote for key, passage in passages.items() if current(key)]
            connector = question_heading(text, question, current_quotes)
        if connector is not None:
            checks.append(ParagraphCheck("connector", connector))
            continue

        checks.append(ParagraphCheck("unsupported", text, (), "uncited_claim"))
        if "uncited_claim" not in gaps:
            gaps.append("uncited_claim")

    # A parent title and its subsection may both describe the same first verified
    # paragraph. A sibling replaces an empty section, and a heading never becomes
    # a citation or labels text verified against an unrelated page.
    visible: set[int] = set()
    pending: list[int] = []
    for index, check in enumerate(checks):
        if index in headings:
            depth, _ = headings[index]
            while pending and headings[pending[-1]][0] >= depth:
                pending.pop()
            if check.kind == "connector":
                pending.append(index)
        elif check.kind in {"grounded", "interpretation", "derivation", "practice"}:
            sources = [passages[key].quote for key in check.citations]
            visible.update(
                i
                for i in pending
                if heading_fits_content(headings[i][1], check.kind, check.text, sources)
            )
            pending.clear()
            visible.add(index)
        elif check.kind == "connector":
            visible.add(index)
    body = [check.text for index, check in enumerate(checks) if index in visible]
    if not rows and not user_image:
        # Nothing the turn read backs any of this, so none of it is course
        # teaching: connectors included, since there is no cited answer for
        # them to connect.
        body = []
        gaps.append("no_cited_paragraph")
    elif not body:
        gaps.append("no_visible_paragraph")
    withheld = tuple(
        check
        for check in checks
        if check.kind == "unsupported"
        and check.reason not in {"", "user_image"}
        and bool(_display_text(check.text))
    )

    return GroundedAnswer(
        text="\n\n".join(body),
        checks=tuple(checks),
        citations=tuple(rows),
        supplements=tuple(supplements),
        gaps=tuple(gaps),
        unknown=tuple(unknown),
        stale=tuple(stale),
        withheld=withheld,
    )


__all__ = [
    "CITATION_PATTERN",
    "CLAIM_PARAGRAPH_CHARS",
    "CitationReport",
    "CitationRow",
    "GroundedAnswer",
    "MAX_PASSAGES",
    "ParagraphCheck",
    "Passage",
    "SUPPLEMENT_PREFIXES",
    "answer_contract",
    "build_context",
    "review_answer",
    "search",
    "unit_label",
    "verify_citations",
]
