"""Citation placement and provenance in the synthetic paper-bridge lesson."""

from hypothesis import given
from hypothesis import strategies as st
import pytest

from deeptutor.services.course_materials.answer_gate import CourseAnswerGate

SPAN = "pg_1_0_fc6416e103d2"
PAPER = "pg_2_0_1316dc286bfc"
PRINTED_QUOTE = "旧纸条会留下折痕，折痕会改变下一次承重时的形状。"
SPAN_EXPLANATION = "固定跨度排除了“桥墩距离不同”这个干扰，方便比较不同折法"
HANDOUT = {
    SPAN: "纸桥的跨度指两座桥墩之间的距离。每次都把桥墩放在同一对刻线处，保持跨度相同，这样才方便比较不同折法的承重表现。",
    PAPER: "每轮都换新纸条。旧纸条会留下折痕，折痕会改变下一次承重时的形状。用相同的纸裁新条，是为了只比较本轮的折法。",
}

# The student's visible provider answer from the original paper-bridge exercise.
ANSWER = """### 小标题：固定跨度控制的是桥，换新纸条控制的是纸

用我自己的话说：跨度固定，是为了让两座桥墩之间的距离不变；但如果纸反复使用，纸上会留下折痕，纸的形状和软硬也会跟着改变，下一轮的承重就可能受到影响。换一条用同样的纸裁出的新纸条，相当于让每一轮都从相同的“初始状态”开始，这样两轮之间剩下的差别才只是折法。

讲义中原话是这样说的：“旧纸条会留下折痕，折痕会改变下一次承重时的形状。”[[kp:pg_2_0_1316dc286bfc]]

这跟实验比较的关系是：固定跨度排除了“桥墩距离不同”这个干扰，方便比较不同折法[[kp:pg_1_0_fc6416e103d2]]；换新纸条则排除了“上一轮折痕”这个干扰。否则，第二轮承重变差时，你就分不清是折法不好，还是旧纸已经被折伤了。只有每轮之间只改变折法，承重结果才能公平地比较。"""


def gate(pages=HANDOUT, **options):
    book = CourseAnswerGate(
        "paper-bridge",
        versions=lambda: {"bridge": "v1"},
        verify_passage=lambda passage: pages[passage.point_id] == passage.quote,
        **options,
    )
    book.record_sources(
        [
            {
                "point_id": point,
                "page": page,
                "material_id": "bridge",
                "version": "v1",
                "snippet": body,
            }
            for page, (point, body) in enumerate(pages.items(), 1)
        ]
    )
    return book


def test_course_answer_keeps_the_cited_explanation_and_verbatim_chinese_quote():
    book = gate()
    for result in (book.review(ANSWER), book.review(ANSWER, final=True)):
        assert SPAN_EXPLANATION in result.text
        assert PRINTED_QUOTE in result.text
        assert any(
            SPAN_EXPLANATION in row["text"]
            and row["basis"] == "model_interpretation"
            and row["citations"] == [SPAN]
            for row in result.answer_segments
        )
        assert any(
            PRINTED_QUOTE == row["text"]
            and row["basis"] == "verbatim"
            and row["citations"] == [PAPER]
            for row in result.answer_segments
        )
        assert {(row.point_id, row.page) for row in result.citations} == {(SPAN, 1), (PAPER, 2)}
        assert "软硬" not in result.text


@given(st.sampled_from(("纸条的软硬。", "另一轮的颜色。", "下一次承重时的蓝色。")))
def test_an_attribution_prefix_does_not_certify_words_changed_inside_the_quotation(replacement):
    altered = PRINTED_QUOTE.replace("下一次承重时的形状。", replacement)
    result = gate().review(f"讲义中原话是这样说的：“{altered}”[[kp:{PAPER}]]", final=True)
    assert altered not in result.text
    assert all(altered not in row["text"] for row in result.answer_segments)


@pytest.mark.parametrize(
    ("original", "altered"),
    [
        ("本次实验不需要额外加砝码。", "需要额外加砝码。"),
        ("The paper is nowhere near the load limit.", "The paper is now here near the load limit."),
    ],
)
def test_a_quotation_cannot_drop_a_negation_or_change_word_boundaries(original, altered):
    book = CourseAnswerGate("paper-bridge", versions=lambda: {"instructions": "v1"})
    book.record_sources(
        [
            {
                "point_id": "p",
                "material_id": "instructions",
                "version": "v1",
                "page": 1,
                "snippet": original,
            }
        ]
    )
    result = book.review(f"讲义写道：“{altered}”[[kp:p]]", final=True)
    # A conservative gate may show the complete original instead of the false quotation.
    assert result.text in ("", original)
    assert all(row["text"] != altered for row in result.answer_segments)


@given(
    colour=st.sampled_from(("蓝色", "紫色", "绿色")), mass=st.integers(min_value=2, max_value=999)
)
def test_new_properties_are_publishable_when_the_student_actually_read_them(colour, mass):
    original = f"本次观察选用{colour}纸条，记录纸条承重为{mass}克。"
    book = CourseAnswerGate("paper-bridge", versions=lambda: {"addendum": "v2"})
    book.record_sources(
        [
            {
                "point_id": "observation",
                "material_id": "addendum",
                "version": "v2",
                "page": 4,
                "snippet": original,
            }
        ]
    )
    answer = book.review(f"{original}[[kp:observation]]", final=True)
    assert answer.answer_segments == [
        {"text": original, "basis": "verbatim", "citations": ["observation"]}
    ]
    assert answer.citations[0].page == 4


@given(
    separator=st.sampled_from(("；", "。", "，", "\n\n")),
    colour=st.sampled_from(("蓝色", "红色", "紫色")),
    count=st.integers(min_value=2, max_value=999),
)
def test_uncited_text_after_a_marker_never_borrows_its_preceding_anchor(separator, colour, count):
    wrong = f"纸条是{colour}，可以承重{count}克。"
    result = gate().review(f"{SPAN_EXPLANATION}[[kp:{SPAN}]]{separator}{wrong}", final=True)
    assert SPAN_EXPLANATION in result.text
    assert colour not in result.text and str(count) not in result.text
    assert all(
        colour not in row["text"] and str(count) not in row["text"]
        for row in result.answer_segments
    )


@given(
    claim=st.one_of(
        st.sampled_from(("纸条留下折痕后变软。", "新纸条的硬度更高。")),
        st.sampled_from(("蓝色", "紫色", "绿色")).map(lambda colour: f"新纸条是{colour}。"),
        st.integers(min_value=2, max_value=999).map(lambda limit: f"纸条承重增加了{limit}克。"),
    ),
    heading_depth=st.integers(min_value=1, max_value=6),
)
def test_a_factual_heading_or_reused_material_marker_cannot_verify_a_new_property(
    claim, heading_depth
):
    source = f"{PRINTED_QUOTE}[[kp:{PAPER}]]"
    for unsupported in (f"{'#' * heading_depth} {claim}", f"{claim}[[kp:{PAPER}]]"):
        result = gate().review(source + "\n\n" + unsupported, final=True)
        assert PRINTED_QUOTE in result.text
        assert claim not in result.text
        assert all(claim not in row["text"] for row in result.answer_segments)


# Second recorded answer to the same class exercise, with three different page markers.
ROUND_SIX = """## 为什么固定跨度后还要换新纸条

固定跨度解决的是"桥墩间距一样"，换新纸条解决的是"纸条本身的经历一样"。旧纸条被压过一轮，纤维已经带着折痕的"记忆"，再折成同样的形状，它弯下去的样子也会跟新纸不同；而每一次用的是同样的纸裁出的新条，起点就一样干净。[[kp:pg_2_0_8923353a78da]]

讲义里这句说得很清楚：

> 每轮都换新纸条。旧纸条会留下折痕，折痕会改变下一次承重时的形状。用相同的纸裁新条，是为了只比较本轮的折法。[[kp:pg_2_0_8923353a78da]]

这句话点出了换纸条的真正目的：它不是为了"干净好看"，而是为了让每次实验只剩一个变量在变，也就是折法。这一点也能从讲义的跨度部分得到呼应——每次都把桥墩放在同一对刻线处、保持跨度相同，才方便比较不同折法的承重表现。[[kp:pg_1_0_1aae50aaccaa]]

## 它跟"实验比较"的关系

比较要成立，得让两轮之间**只有你打算比较的那个东西不同**。跨度固定，是排除了"桥墩距离"这个干扰；加的是相同的砝码、放在桥面中部，是排除了"加载方式"这个干扰。[[kp:kp_6eef6859c733]] 换新纸条，则是排除"纸条已经被折过、压过"这个干扰。三件事合起来，如果这一轮承重更大，你才能说"是这种折法的功劳"，而不是"因为上一轮的纸已经软了"。

给同桌讲的时候，可以用一句类比收尾：这就像跑步测成绩，跑道长度要一样，鞋也得每轮换一双新的同款——不然你不知道成绩变好是因为跑法改了，还是因为旧鞋磨出了合脚的痕迹。

---

顺带一提：这个实例目前还没选嵌入模型，知识库暂时无法建立和检索。要不要我先帮你把它配上？"""
ROUND_SIX_SPAN = "pg_1_0_1aae50aaccaa"
ROUND_SIX_PAPER = "pg_2_0_8923353a78da"
ROUND_SIX_LOAD = "kp_6eef6859c733"
STUDENT_QUESTION = (
    "固定纸桥跨度后，为什么还要换新纸条？我想讲给同桌听。"
    "请用一个简短的小标题，先用自己的话说清楚，再引用讲义里的一句话，接着解释它跟实验比较有什么关系。"
)
THREE_PAGES = {
    ROUND_SIX_SPAN: HANDOUT[SPAN],
    ROUND_SIX_PAPER: HANDOUT[PAPER],
    # This issued point contains only the first sentence of the physical page.
    ROUND_SIX_LOAD: "观察纸桥时，把相同的砝码依次轻放在桥面中部。",
}


def test_neutral_headings_and_the_load_explanation_survive_the_three_page_answer():
    book = gate(THREE_PAGES, question=STUDENT_QUESTION)
    for result in (book.review(ROUND_SIX), book.review(ROUND_SIX, final=True)):
        lines = result.text.splitlines()
        for heading in ("## 为什么固定跨度后还要换新纸条", '## 它跟"实验比较"的关系'):
            assert heading in lines
            assert not any(heading in row["text"] for row in result.answer_segments)
        assert any(
            "相同的砝码" in row["text"]
            and "桥面中部" in row["text"]
            and row["citations"] == [ROUND_SIX_LOAD]
            and row["basis"] == "model_interpretation"
            for row in result.answer_segments
        )
        bridge = [row for row in result.answer_segments if "桥墩" in row["text"]]
        assert bridge and all(row["citations"] == [ROUND_SIX_SPAN] for row in bridge)
        assert {row.point_id: row.page for row in result.citations} == {
            ROUND_SIX_SPAN: 1,
            ROUND_SIX_PAPER: 2,
            ROUND_SIX_LOAD: 3,
        }
        assert any(
            HANDOUT[PAPER] == row["text"]
            and row["basis"] == "verbatim"
            and row["citations"] == [ROUND_SIX_PAPER]
            for row in result.answer_segments
        )


def test_material_limitations_remain_visible_in_the_three_page_answer():
    result = gate(THREE_PAGES, question=STUDENT_QUESTION).review(ROUND_SIX, final=True)
    for unsupported in (
        "纤维",
        "只有你打算比较的那个东西不同",
        "跑步测成绩",
        "新鞋",
        "旧鞋",
        "嵌入模型",
    ):
        assert unsupported not in result.text
        assert all(unsupported not in row["text"] for row in result.answer_segments)
    assert result.gaps


@given(
    point=st.sampled_from((ROUND_SIX_PAPER, ROUND_SIX_LOAD)),
    separator=st.sampled_from(("。", "；")),
)
def test_a_valid_marker_in_a_mixed_paragraph_only_credits_the_clause_from_that_page(
    point, separator
):
    foreign = "跨度固定，是排除了桥墩距离这个干扰"
    supported = {
        ROUND_SIX_PAPER: "每轮都换新纸条。",
        ROUND_SIX_LOAD: "观察纸桥时，把相同的砝码依次轻放在桥面中部。",
    }[point]
    result = gate(THREE_PAGES, question=STUDENT_QUESTION).review(
        f"{foreign}{separator}{supported}[[kp:{point}]]", final=True
    )
    assert any(
        supported in row["text"] and row["citations"] == [point] for row in result.answer_segments
    )
    assert all(
        row["citations"] == [ROUND_SIX_SPAN]
        for row in result.answer_segments
        if "桥墩" in row["text"]
    )


@given(
    unwanted=st.sampled_from(
        ("纤维有记忆所以纸条会变软", "这种折法承重增加了99克", "红色纸条一定更硬")
    ),
    depth=st.integers(min_value=1, max_value=6),
    title=st.sampled_from(("{}", "为什么{}", '它跟"{}"的关系')),
)
def test_an_unverified_factual_heading_is_not_preserved_as_a_neutral_topic(unwanted, depth, title):
    source = f"{PRINTED_QUOTE}[[kp:{ROUND_SIX_PAPER}]]"
    result = gate(THREE_PAGES, question=STUDENT_QUESTION).review(
        f"{'#' * depth} {title.format(unwanted)}\n\n{source}", final=True
    )
    assert PRINTED_QUOTE in result.text and unwanted not in result.text
    assert all(unwanted not in row["text"] for row in result.answer_segments)


def test_neutral_titles_cannot_be_imported_from_an_unrelated_student_question():
    question = "纸条第一次碰到标线时，应该记下什么？"
    answer = gate(THREE_PAGES, question=question).review(ROUND_SIX, final=True)
    for heading in ("## 为什么固定跨度后还要换新纸条", '## 它跟"实验比较"的关系'):
        assert heading not in answer.text.splitlines()
    assert HANDOUT[PAPER] in answer.text


@pytest.mark.parametrize(
    ("subject", "topic", "original", "changed_headings"),
    [
        (
            "literature",
            "为什么要比较两段独白",
            "两段独白分别采用第一和第三人称。",
            (
                "为什么比较两段独白就必然提高成绩",
                "为什么要比较三段独白",
                "为什么升温后要比较两段独白",
            ),
        ),
        (
            "mathematics",
            "如何判断函数的奇偶性",
            "函数的奇偶性可从取相反数时的函数值判断。",
            ("如何判断函数一定是偶函数", "如何提高２成", "如何升温后判断函数的奇偶性"),
        ),
    ],
)
@given(depth=st.integers(1, 6), choice=st.integers(0, 2))
def test_cross_subject_headings_restate_the_question_without_adding_an_uncited_claim(
    subject, topic, original, changed_headings, depth, choice
):
    book = CourseAnswerGate(subject, question=topic + "？", versions=lambda: {"lesson": "v1"})
    book.record_sources(
        [
            {
                "point_id": "p",
                "material_id": "lesson",
                "version": "v1",
                "page": 1,
                "snippet": original,
            }
        ]
    )
    source = f"{original}[[kp:p]]"
    heading = f"{'#' * depth} {topic}"
    kept = book.review(f"{heading}\n\n{source}", final=True)
    assert heading in kept.text.splitlines()
    assert any(check.kind == "connector" and check.text == heading for check in kept.checks)
    assert kept.answer_segments == [{"text": original, "basis": "verbatim", "citations": ["p"]}]
    changed = f"{'#' * depth} {changed_headings[choice]}"
    withheld = book.review(f"{changed}\n\n{source}", final=True)
    assert withheld.text == original
    assert withheld.answer_segments == kept.answer_segments
