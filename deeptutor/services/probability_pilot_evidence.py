"""Conservative local evidence checks. A topic match never certifies a quote."""

from __future__ import annotations

from fractions import Fraction
import re
import unicodedata

from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS, PageRecord
from deeptutor.services.probability_pilot_bank import DEMO_CONCEPT_ID, PilotQuestion

# Reject the entire page when polarity or a correction is ambiguous. A formula
# copied from a counterexample can be identical to a correct worked example.
_UNSAFE = re.compile(
    r"\b(?:wrong(?:ly)?|incorrect(?:ly)?|false|mistake|misleading|misconception|counterexample|invalid|"
    r"error|erroneous|disprove|contradiction|date|calendar|untrue|fiction|myth|reject(?:ed)?|refute|"
    r"unverified|unsupported|unreliable|unrelated|fails?|cannot|except|isn't|aren't|"
    r"not|refuted|disproven|counter-example|disregard|negated|never|invalidated|unfounded|questionable|uncertain|assumption|hypothesis)\b|[?？≠]|"
    r"错误|有误|不成立|不能成立|不正确|不对|反例|谬误|反驳|纠错|辨错|判断正误|"
    r"错例|找错|日期|日历|不是概率|无关|否定|有待验证|未核实|不满足|假命题|"
    r"不适用|有问题|不可靠|有争议|误导|反面|误区|不可用|无效|错的|错解|不应|切勿|勿用|有待核实|待确认|未确认|不可信|负例|不合理|"
    r"(?:为|是)假|作废|误答|误选|并非|不等于|不是(?:答案|正确)|不该|请勿|勿选|不要|陷阱|"
    r"不合法|不符|不可采信|待定|待核|不是真|不推荐|错了|^(?:\(?错\)?|×|✗)$|\bdon['’]t\b|"
    r"\b(?:discard(?:ed)?|pitfall|bad example|only for discussion)\b|"
    r"独立.{0,8}(?:必然|一定|必须|就是|等价于|意味着|要求)互斥"
)
# "need not" can be an affirmative part of an independence definition.
# Recognize the complete mathematical assertion, never a free-standing "not".
_OVERLAP = re.compile(
    r"\b(?:(?:the |their )?intersection (?:need not|does not have to) be empty|"
    r"independence does not require (?:an empty intersection|mutual exclusivity))\b[.]?"
)
_TOPIC = re.compile(
    r"条件概率|概率论|\bconditional probability\b|\bprobability theory\b|"
    r"\bp\s*\([^()\n]{1,30}(?:[|∩]| and )[^()\n]{1,30}\)\s*="
)
_EVENT_TERMS = re.compile(
    r"独立事件|相互独立|独立的判据|互斥事件|\bindependent events\b|\bmutually exclusive\b"
)
_MATH_TERMS = re.compile(r"概率|交集|\bprobabilit(?:y|ies)\b|\bproduct rule\b|\bp\s*\([a-z]\)")

# A small affirmative grammar. The subject, relation and object must all be
# present in one statement. A keyword or a shared number alone says nothing.
_CONDITION = r"(?:已知的?|给定的?)?(?:条件|事件)"
_POPULATION = rf"{_CONDITION}(?:内|中|里)的?(?:样本|结果|个体|总数|元素)"
_CONDITIONAL = re.compile(
    rf"(?:「?条件概率」?(?:的分母(?:由{_CONDITION}决定|是{_POPULATION})|"
    rf"(?:仍)?以{_POPULATION}为分母|只(?:看|考虑){_POPULATION}|"
    rf"(?:把|将)样本空间(?:限制|缩小)到满足{_CONDITION}的(?:结果|样本)|"
    rf"要求{_CONDITION}的概率(?:为正|大于0))"
    r"|conditional probability (?:restricts (?:the )?sample space to outcomes (?:that |which )?satisfy"
    r" (?:the )?(?:given )?condition|(?:still )?(?:narrows|restricts) the denominator to the given condition))[.。]?"
)
_JOINT = r"(?:交集概率|交集的概率|同时发生的概率)等于(?:两个?边际|两个?事件)(?:的)?概率的乘积"
_INDEPENDENCE = re.compile(
    rf"(?:(?:两个?事件相互独立当且仅当|独立事件满足|独立的判据是){_JOINT}"
    rf"|当且仅当{_JOINT}时,?(?:这)?两个?事件相互独立"
    r"|若(?:两次试验|两个事件)(?:相互)?独立,?则一个事件的发生不会改变另一个事件的概率"
    r")[.。]?"
)
_PAIR = re.compile(
    r"(?:(?:for|when|if)p\((?P<condition>[a-z])\)>0,)?"
    r"p\((?P<x>[a-z])\|(?P<y>[a-z])\)=p\((?P=x)∩(?P=y)\)/p\((?P=y)\)"
    r"(?:,?(?:for|when|if)p\((?P<after>[a-z])\)>0)?[.。]?"
)
_PRODUCT = re.compile(
    r"(?:independenteventssatisfy|独立事件满足)"
    r"p\((?P<x>[a-z])∩(?P<y>[a-z])\)=p\((?P=x)\)\*?p\((?P=y)\)[.。]?"
)
# Also inspect neighbouring equations, even if a page starts with a valid
# definition. A conflicting denominator, factor or operation voids the page.
_SYMBOLIC_LHS = re.compile(r"p\([a-z][|∩][a-z]\)=")
_RATIO_CLAIM = re.compile(
    r"p\(([a-z])\|([a-z])\)=p\(([a-z])∩([a-z])\)/p\(([a-z])\)"
    r"(?:,?(?:for|when|if)p\(\2\)>0)?"
)
_PRODUCT_CLAIM = re.compile(r"p\(([a-z])∩([a-z])\)=p\(([a-z])\)([+*/−-]?)p\(([a-z])\)")
# Recognize the *subject* independently of its value. A signed, missing or
# garbled result is still a claim about these events, even after a list label.
_SUBJECT = re.compile(
    r"p(?:r)?\s*\((?P<target>[^|()=]{1,48}?)(?:\||\bgiven\b)(?P<given>[^|()=]{1,48})\)"
    r"|(?:\bgiven\s+|已知|给定|条件为)(?P<condition>[^,.。;():=]{1,48}?)时?(?:[,:]\s*|\s+)"
    r"(?:p(?:r)?\s*\((?P<event>[^|()=]{1,48})\)"
    r"|(?:the )?probability of (?P<english>[^,.()=]{1,48}?)(?= is | equals | ?=)"
    r"|(?P<chinese>[\u4e00-\u9fff]{1,24})的概率)"
)
# Only an explicitly affirmative prefix may be part of a new verbatim quote.
_AFFIRMATIVE = re.compile(
    r"^(?:解答?|(?:例题?|示例|(?:worked )?example)\s*\d*|(?:最终|正确)?答案|结论|"
    r"solution|(?:(?:final|correct) )?answer)\s*:\s*"
)
_VALUES = re.compile(r"(?P<values>[0-9./= ]{1,64})(?:\s*\([a-z ]{1,18} edition\))?[.。]?")
_NUMBER = re.compile(r"(?:[0-9]+(?: */ *[0-9]+|\.[0-9]+)?|\.[0-9]+)")
# A heading may govern several lines, including a definition. Never infer that
# a formula is endorsed just because the option marker was on a separate line.
_OPTION = r"(?:\([a-d]\)|\[[a-d]\]|[a-d][.):、])"
_INDEXED_OPTION = re.compile(
    rf"{_OPTION}|(?:option |choice |distractor |(?:干扰项|备选项|选项|候选项|选择题) *)[a-z0-9] *:?"
)
_CHOICE = re.compile(
    r"备选|选项|干扰(?:项|答案|:)|候选(?:项|答案|结果|公式|解答|:)|[多单]选|[多单]项选择|选择题|"
    r"可能的?答案|选出|待选|供选|辨析|正误|待判断|请判断|判断题|是否正确|"
    r"哪(?:一|几)?项|选(?:择)?一(?:个|项)|候选(?:如下|$)|"
    r"\b(?:distractors?|options?|choices|choice [a-z0-9]|(?:answer|multiple)[ -]choice|"
    r"(?:candidate|possible|proposed|suggested|potential|alternative)\s+(?:answers?|solutions?|results?|values?)|"
    r"(?:choose|select|pick) (?:the|an?|one|from)|which (?:is|of the following)|"
    r"a candidate|candidates(?=\s*[:.]?$)|decoys?|traps?|non[- ]?examples?)\b|"
    rf"^(?:(?:candidates?|choice)\s*[:.]?$|{_OPTION}(?=\s|$|pr?\s*\(|given\b|已知|给定))"
)
# Only a label attached to an explicit, different event is local to it.
# "The previous equation is wrong. Use P(...)" must still veto the page.
_LOCAL_LABEL = re.compile(
    r"(?:(?:wrong|incorrect|false)(?: example| answer| statement)?|"
    r"option|choice|distractor|错例|反例|错误(?:示例|示范|答案)?|干扰项|备选项|选项|候选项|与本题无关)\s*:"
)
# A question or negation attached to another event does not change this one.
_OTHER_VALUE = re.compile(
    r"(?:=\s*\?|≠\s*[0-9./ ]+|=\s*[0-9./ ]+\s*(?:是错(?:误)?的|is (?:wrong|false)))[.]?"
)
_ANSWER = re.compile(
    r"(?:答案|(?:最终|正确|实际|计算|最后)(?:结果|解|值|等于|为)|结论(?=[是为:=])|更正|取值|应当?为|"
    r"\b(?:answer|ans\.?|(?:final|correct|actual) (?:result|solution)|correction|actually it)\b|"
    r"\b(?:result|solution)(?=\s*(?:is\b|equals\b|should be\b|[:=]\s*\S|[0-9])))"
    r"\s*(?:是|为|应为|应是|如下|is\b|equals\b|should be\b)?\s*[:=]?\s*"
)
_HAN_GAP = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")
_EVENT_FORMS = {
    "play ball": "plays ball",
    "playing ball": "plays ball",
    "club members": "club member",
    "club membership": "club member",
    "membership in the club": "club member",
    "member of the club": "club member",
    "社团成员": "社团",
    "已参加社团": "参加社团",
    "加入社团": "参加社团",
    "优秀作业": "优秀",
}


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold().replace("∣", "|").replace("｜", "|")


def readable_pages(pages: list[PageRecord]) -> list[PageRecord]:
    return [
        page
        for page in pages
        if page.number > 0
        and page.text.strip()
        and page.status == "available"
        and page.reason not in {"ocr_low_confidence", "formula_text_incomplete"}
    ]


def is_probability_material(pages: list[PageRecord]) -> bool:
    for page in readable_pages(pages):
        text = _normalize(page.text)
        if _TOPIC.search(text) or (_EVENT_TERMS.search(text) and _MATH_TERMS.search(text)):
            return True
    return False


def _event_name(raw: str) -> str:
    name = _HAN_GAP.sub("", " ".join(raw.split()))
    name = re.sub(r"^(?:(?:an?|the) |已知|给定|是)", "", name).removesuffix("的学生")
    return _EVENT_FORMS.get(name, name)


def _same_events(subject: re.Match[str], question: PilotQuestion) -> bool:
    if not question.events:
        return False
    targets, conditions = question.events
    target = subject["target"] or subject["event"] or subject["english"] or subject["chinese"]
    given = subject["given"] or subject["condition"]
    return _event_name(target) in targets and _event_name(given) in conditions


def _agrees(value: str, question: PilotQuestion, *, require_counts: bool = False) -> bool:
    """A reduced answer can corroborate the calculation but cannot establish its population."""
    match = _VALUES.fullmatch(value.replace(" divided by ", "/").strip())
    if not match:
        return False
    values = [item.strip() for item in match["values"].removesuffix(".").split("=")]
    if not all(_NUMBER.fullmatch(item) for item in values):
        return False
    ratio = question.choices[question.answer].split("=")[0].strip()
    first = values[0].replace(" ", "")
    if require_counts and first != ratio:
        return False
    try:
        expected = Fraction(ratio)
        # A proportional but different pair of counts may describe another sample.
        if "/" in first and first not in {ratio, str(expected)}:
            return False
        return all(Fraction(item.replace(" ", "")) == expected for item in values)
    except (ZeroDivisionError, ValueError):
        return False


def _worked_example(line: str, question: PilotQuestion) -> bool:
    statement = _AFFIRMATIVE.sub("", line)
    subject = _SUBJECT.match(statement)
    if not subject or not _same_events(subject, question):
        return False
    tail = statement[subject.end() :].lstrip()
    return tail.startswith("=") and _agrees(tail[1:], question, require_counts=True)


def _continues(line: str) -> bool:
    # An indexed label belongs to one option. A general heading such as
    # "Options:" can govern the whole list, even if its first event differs.
    if _INDEXED_OPTION.fullmatch(line):
        return True
    if _UNSAFE.search(line) or _CHOICE.search(line):
        return False
    answer = _ANSWER.search(line)
    return line.endswith(":") or bool(answer and answer.end() == len(line))


def _statements(text: str) -> list[str]:
    # PDF text can wrap inside event names, between an answer label and its
    # value, or just before an equality. Never use this joined text as a quote.
    text = "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
    text = _OVERLAP.sub("", text)
    # Expand alternate notation only for contradiction checks. It cannot
    # create a quote or change the text shown in the source reader.
    text = re.sub(r"\\mid(?![a-z])|[│丨]", "|", text)
    text = re.sub(r"(pr?)\s*\[([^\[\]]{1,100})\]", r"\1(\2)", text)
    text = re.sub(r"(pr?\s*\([^()|=/]{1,48})/(?!/)", r"\1|", text)
    text = re.sub(r"p\(([^()|=]{1,24})在([^()|=]{1,24})的条件下\)", r"p(\1|\2)", text)
    text = re.sub(
        r"([\u4e00-\u9fff]{1,24})的概率\((?:已知|给定)([^()=]{1,24})\)", r"p(\1|\2)", text
    )
    text = re.sub(
        r"\bprobability of ([a-z ]{1,48}?) given ([a-z ]{1,48}?)(?= is | equals | ?=)",
        r"p(\1|\2)",
        text,
    )
    # Join short wrapped Han fragments without absorbing a new labelled equation.
    text = re.sub(r"(?<=[\u4e00-\u9fff])\n(?=[\u4e00-\u9fff]{1,3}(?:\n|$))", "", text)
    for pattern in (_SUBJECT, _CHOICE):
        text = pattern.sub(lambda match: match[0].replace("\n", " "), text)
    lines: list[str] = []
    for line in text.splitlines():
        if lines and (
            line.startswith("=")
            or (re.match(r"^[+*/−×-]\s*[.0-9]", line) and _SUBJECT.search(lines[-1]))
            or _continues(lines[-1])
        ):
            lines[-1] += " " + line
        else:
            lines.append(line)
    return re.split(r"[\n;。]|(?<!\b[a-d])\.\s+", "\n".join(lines))


def _conflicting_answer(prefix: str, question: PilotQuestion, *, has_equation: bool) -> bool:
    """Check a separate conclusion, including one before an equation on the same line."""
    answer = _ANSWER.search(prefix)
    if not answer:
        return False
    value = prefix[answer.end() :].strip()
    if value in {"", "."}:
        # "Answer: P(...)" delegates to the equation. An empty assignment
        # without that equation is different from "This is the correct answer."
        return not has_equation and answer[0].rstrip().endswith((":", "=", "是", "为", " is"))
    alternatives = re.split(r"\s+or\s+|或者?", value)
    return not all(_agrees(item, question) for item in alternatives)


def _ambiguous(text: str, question: PilotQuestion | None) -> bool:
    """Check the whole page, including lines too long to become quotes."""
    for statement in _statements(text):
        part = _HAN_GAP.sub("", statement.strip())
        if not part:
            continue
        if question and question.events:
            subjects = list(_SUBJECT.finditer(part))
            relevant = [subject for subject in subjects if _same_events(subject, question)]
            if subjects and not relevant:
                prefix = part[: subjects[0].start()].strip()
                if _LOCAL_LABEL.fullmatch(prefix) or _INDEXED_OPTION.fullmatch(prefix):
                    part = part[subjects[0].start() :]
                elif len(subjects) == 1 and _OTHER_VALUE.fullmatch(
                    part[subjects[0].end() :].strip()
                ):
                    part = prefix
            else:
                prefix = part[: relevant[0].start()] if relevant else part
                if _conflicting_answer(prefix, question, has_equation=bool(relevant)):
                    return True
                for subject in relevant:
                    tail = part[subject.end() :].lstrip()
                    if not tail.startswith("=") or not _agrees(tail[1:], question):
                        return True
        if _UNSAFE.search(part) or _CHOICE.search(part):
            return True
    return False


def _formula(text: str) -> str:
    expression = text.replace(" and ", "∩").replace(" times ", "*").replace("×", "*")
    return re.sub(r"\s+", "", expression)


def _conflicting_formula(text: str, concept_id: str) -> bool:
    formula = _formula(text)
    subjects = set()
    if concept_id == DEMO_CONCEPT_ID:
        rule = _RATIO_CLAIM
        for target, given, left, right, denominator in rule.findall(formula):
            if given != denominator or {target, given} != {left, right}:
                return True
            if re.search(rf"p\({given}\)=(?:[-−]|0+(?:\.0+)?(?![0-9]|\.\d))", formula):
                return True
            subjects.add(f"p({target}|{given})=")
    else:
        rule = _PRODUCT_CLAIM
        for x, y, left, operator, right in rule.findall(formula):
            if operator not in {"", "*"} or {x, y} != {left, right}:
                return True
            subjects.update((f"p({x}∩{y})=", f"p({y}∩{x})="))

    # The recognizable identity might be only a prefix, or another occurrence
    # of its left side might have an unreadable right side. Check both orders.
    if subjects:
        for statement in _statements(text):
            expression = _formula(statement).removesuffix(".")
            for head in _SYMBOLIC_LHS.finditer(expression):
                if head[0] in subjects and not rule.fullmatch(expression, head.start()):
                    return True
    return False


def _definition(line: str, concept_id: str) -> bool:
    formula = _formula(line)
    if concept_id == DEMO_CONCEPT_ID:
        pair = _PAIR.fullmatch(formula)
        return bool(
            _CONDITIONAL.fullmatch(line)
            or (
                pair
                and pair["x"] != pair["y"]
                and {pair["condition"], pair["after"]} - {None} == {pair["y"]}
            )
        )
    product = _PRODUCT.fullmatch(formula)
    return bool(_INDEPENDENCE.fullmatch(line) or (product and product["x"] != product["y"]))


def find_support(
    pages: list[PageRecord],
    concept_id: str,
    question: PilotQuestion | None,
    *,
    original: tuple[int, str] | None = None,
) -> tuple[int, str, str] | None:
    """Prefer a worked claim. A saved receipt may only revalidate its original page and line."""
    definition = None
    for page in readable_pages(pages):
        if original is not None and page.number != original[0]:
            continue
        example = page_definition = None
        for raw in page.text.splitlines():
            quote = raw.strip()
            if original is not None and quote != original[1]:
                continue
            if not quote or len(quote) > MAX_QUOTE_CHARS:
                continue
            line = " ".join(_normalize(quote).split())
            if question and question.events and _worked_example(line, question):
                example = page.number, quote, "example"
            if page_definition is None and _definition(line, concept_id):
                page_definition = page.number, quote, "concept"

        if not example and not page_definition:
            continue
        # A candidate is provisional until the entire readable page is checked,
        # including all non-quotable lines before and after the selected one.
        normalized = _normalize(page.text)
        if _ambiguous(normalized, question) or _conflicting_formula(normalized, concept_id):
            continue
        if example:
            return example
        definition = definition or page_definition
    return definition
