"""Recognize section labels and a learner's questions. A heading supplies no evidence."""

from collections.abc import Sequence
import re
import unicodedata

_HAN = r"[\u3400-\u9fff]"
_ASK = re.compile(
    rf"(?:请问)?(?:(?P<before>{_HAN}{{2,20}})后,\s*)?(?P<form>为什么|如何|怎样|怎么|何时|什么是)"
    rf"(?:(?P<after>{_HAN}{{2,20}})后,?\s*)?(?:还|仍)?(?:需要|要)?(?P<topic>{_HAN}{{2,32}})"
)
_SUBJECT = r"(?:它|这|这一步|这个步骤|这种做法|这句话)"
_TOPIC = rf"({_HAN}{{2,12}})"
_RELATION_END = r"(?:有什么|有何|是什么|的)关系"
_RELATION = re.compile(
    rf'{_SUBJECT}(?:跟|与|和)(?:"{_TOPIC}"|“{_TOPIC}”|「{_TOPIC}」|{_TOPIC}){_RELATION_END}'
)
_QUOTE_LABEL = re.compile(
    r"(?:讲义|教材|课文|材料|书中|文中)(?:里|中)?的?(?:原话|原句|原文)|原文摘录|"
    r"(?:source|original) (?:quotation|quote|excerpt|wording)",
    re.I,
)
_EXPLANATION_LABEL = re.compile(
    r"(?:先|再|接着)?用自己的话(?:说清楚|说一说|解释(?:一下)?|说明|概括)|in (?:my|your|our) own words",
    re.I,
)
_ATX = re.compile(r"(#{1,6})[ \t]+([^\r\n]+)")
_BOLD = re.compile(r"(\*\*|__)([^\r\n]+?)\1([：:?？]?)")
# Even a premise copied from the question is not a neutral label. Numeric results,
# polarity, causal conclusions, extra conditions and instructions take the ordinary grounding path.
_CLAIM_OR_COMMAND = re.compile(
    r"不|没|无|未|否|非|必|总是|绝对|任何|所有|一律|永远|均|全都|会|能够|已经|只能|仅|只要|"
    r"如果|若|假如|除非|再|并且|而且|同时|然后|导致|造成|引起|证明|说明|使|令|影响|因此|所以|由于|因为|"
    r"是|意味着|等于|属于|产生|带来|形成|提高|降低|增加|减少|上升|下降|变得|变成|"
    r"高于|低于|大于|小于|超过|优于|劣于|比(?!较)|更(?!换)|"
    r"请|指令|命令|工具|系统|模型|密码|密钥|账户|链接|请求|网址|执行|忽略|调用|发送|上传|下载|删除|打开|联网|转发"
)
_NUMBER = re.compile(r"[\d零〇一二三四五六七八九十百千万亿两半]")
# A counted subject such as “两段独白” may name the supplied material. Require the
# exact counted phrase in the source; a measured value or claimed change is never a label.
_COUNTED_SUBJECT = re.compile(rf"[两二三四五六七八九][段篇种组项个类份]{_HAN}{{1,8}}$")
_TOPIC_ACTION = re.compile(
    r"^(?:判断|比较|分析|计算|解释|说明|理解|观察|固定|保持|更换|使用|识别|辨别|换)"
)
_COMPARISON_CONTROL = re.compile(r"排除.{0,24}干扰|控制.{0,12}变量|保持.{0,12}(?:一致|不变)")


def _source_topic(topic: str, sources: Sequence[str]) -> bool:
    if _CLAIM_OR_COMMAND.search(topic):
        return False
    number = _NUMBER.search(topic)
    if number:
        reference = topic[number.start() :]
        if not _COUNTED_SUBJECT.fullmatch(reference) or _NUMBER.search(reference[1:]):
            return False
        if not any(reference in source for source in sources):
            return False
    # The learner may supply the question verb ("判断函数的奇偶性"). The subject
    # itself must be attested, not just the last two letters of an invented premise.
    subject = _TOPIC_ACTION.sub("", topic)
    return any(topic in source or (len(subject) >= 2 and subject in source) for source in sources)


def _relation_topic(topic: str, sources: Sequence[str]) -> bool:
    # "实验比较" may be written simply as "比较" in the handout. Arbitrary new
    # mechanisms or qualifiers must not hitch a ride on those last two characters.
    subject = re.sub(r"^(?:(?:本次|这次)?实验|课堂|课文)", "", topic)
    return _source_topic(subject or topic, sources) and any(
        topic in source or (len(subject) >= 2 and subject in source) for source in sources
    )


def heading_parts(text: str) -> tuple[int, str] | None:
    """Read a complete ATX or standalone strong-emphasis heading, preserving its depth."""
    line = text.strip()
    atx = _ATX.fullmatch(line)
    title = atx[2].strip() if atx else line
    bold = _BOLD.fullmatch(title)
    if not atx and not bold:
        return None
    if bold:
        title = bold[2] + bold[3]
    body = unicodedata.normalize("NFKC", title).strip().removesuffix("?").removesuffix(":").strip()
    return (len(atx[1]) if atx else 7), body


def separate_heading_lines(answer: str, citation_pattern: re.Pattern[str]) -> str:
    """A citation on the next line belongs to its paragraph, even without a blank line."""
    if not answer or not any(mark in answer for mark in ("#", "**", "__")):
        return answer or ""
    original = answer.split("\n")
    lines = []
    fence = ""
    for index, line in enumerate(original):
        marker = re.match(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$", line)
        if marker and not fence:
            fence = marker[1]
        elif marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = ""
        if not fence and heading_parts(line):
            following = original[index + 1].strip() if index + 1 < len(original) else ""
            # A reference alone on the next line is still the preceding sentence's
            # own citation. A following sentence must never lend its marker back.
            marker_only = citation_pattern.match(
                following
            ) is not None and not citation_pattern.sub("", following).strip(
                " \t.,;:!?，。；：！？、…）)"
            )
            line = "\n" + line + ("" if marker_only else "\n")
        lines.append(line)
    return "\n".join(lines)


def heading_fits_content(body: str, kind: str, text: str, sources: Sequence[str]) -> bool:
    """A heading labels the verified content immediately underneath it."""
    if _QUOTE_LABEL.fullmatch(body):
        return kind == "grounded"
    if _EXPLANATION_LABEL.fullmatch(body):
        return kind == "interpretation"
    relation = _RELATION.fullmatch(body)
    if relation:
        topic = next(value for value in relation.groups() if value)
        return _relation_topic(topic, [*sources, text]) or (
            topic.endswith("比较")
            and kind == "interpretation"
            and bool(_COMPARISON_CONTROL.search(text))
        )
    ask = _ASK.fullmatch(body)
    return not ask or _source_topic(ask["topic"], sources)


def _same_condition(heading: str, asked: str, sources: Sequence[str]) -> bool:
    if heading == asked:
        return not heading or _source_topic(heading, sources)
    if (
        not heading
        or len(asked) <= len(heading)
        or _CLAIM_OR_COMMAND.search(asked)
        or _NUMBER.search(asked)
    ):
        return False
    # One source-attested modifier may be omitted from inside the learner's
    # condition. Preserve both ends and their order; nothing can be inserted.
    for cut in range(2, len(heading) - 1):
        prefix, suffix = heading[:cut], heading[cut:]
        if asked.startswith(prefix) and asked.endswith(suffix):
            omitted = asked[cut : len(asked) - len(suffix)]
            if _source_topic(heading, sources) and any(
                omitted in source and suffix in source for source in sources
            ):
                return True
    return False


def question_heading(text: str, question: str, source_quotes: Sequence[str]) -> str | None:
    """Return a neutral section role or a heading restating this learner's topic."""
    display = text.strip()
    heading = heading_parts(display)
    if not heading or not question or not any(quote.strip() for quote in source_quotes):
        return None
    body = heading[1]
    if _QUOTE_LABEL.fullmatch(body) or _EXPLANATION_LABEL.fullmatch(body):
        return display
    asked = unicodedata.normalize("NFKC", question)
    relation = _RELATION.fullmatch(body)
    if relation:
        topic = next(value for value in relation.groups() if value)
        relation_in_question = rf'{_SUBJECT}(?:跟|与|和)["“「]?{topic}["”」]?{_RELATION_END}'
        return (
            display
            if _relation_topic(topic, source_quotes) and re.search(relation_in_question, asked)
            else None
        )

    candidate = _ASK.fullmatch(body)
    if (
        not candidate
        or (candidate["before"] and candidate["after"])
        or not _source_topic(candidate["topic"], source_quotes)
    ):
        return None
    for sentence in re.split(r"[。？！?!;；\n]", asked):
        original = _ASK.fullmatch(sentence.strip())
        if (
            original
            and not (original["before"] and original["after"])
            and candidate.group("form", "topic") == original.group("form", "topic")
        ):
            condition = candidate["before"] or candidate["after"] or ""
            requested_condition = original["before"] or original["after"] or ""
            if _same_condition(condition, requested_condition, source_quotes):
                return display
    return None
