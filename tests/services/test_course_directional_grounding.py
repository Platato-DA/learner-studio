"""A source must support how this particular subject moves, not just that it changes."""

from hypothesis import given
from hypothesis import strategies as st
import pytest

from deeptutor.services.course_materials.answer_gate import CourseAnswerGate


def read_lesson(pages):
    gate = CourseAnswerGate(
        "lesson",
        versions=lambda: {"handout": "v1"},
        verify_passage=lambda p: p.page == pages[p.point_id][0] and p.quote == pages[p.point_id][1],
    )
    gate.record_sources(
        [
            {
                "point_id": key,
                "material_id": "handout",
                "version": "v1",
                "page": page,
                "snippet": quote,
            }
            for key, (page, quote) in pages.items()
        ]
    )
    return gate


def test_change_in_paper_shape_does_not_establish_which_way_it_will_bend():
    gate = read_lesson(
        {
            "paper": (
                2,
                "每轮都换新纸条。旧纸条会留下折痕，折痕会改变下一次承重时的形状。"
                "用相同的纸裁新条，是为了只比较本轮的折法。",
            )
        }
    )
    unsupported = "它会顺着折痕弯下去"
    before = "纸条本身如果继续用旧的，就还有另一个变量在偷偷变化。"
    supported = "这样两轮的差别可能来自纸条的状态，而不是来自你这轮新换的折法。"
    answer = before + (
        "旧纸条在被压弯、被折过的位置已经留下折痕，下一轮再放砝码时，"
        f"{unsupported}，不再是原来那张平整的纸。{supported}"
        "所以每轮都要用同一种纸重新裁一条新条，让“纸条本身”在每一轮都保持一致[[kp:paper]]。"
    )
    for reviewed in (gate.review(answer), gate.review(answer, final=True)):
        assert unsupported not in reviewed.text
        assert all(unsupported not in row["text"] for row in reviewed.answer_segments)
        for retained in (before, supported):
            assert any(
                retained in row["text"] and row["citations"] == ["paper"]
                for row in reviewed.answer_segments
            )
        assert [(link.point_id, link.page) for link in reviewed.citations] == [("paper", 2)]


@pytest.mark.parametrize("separator", ["。", "，"])
@pytest.mark.parametrize(
    ("first", "supported"),
    [
        ("旧纸条会留下折痕", True),
        ("旧纸条在受压的位置会留下折痕", False),
        ("没有证据证明旧纸条会留下折痕", False),
    ],
)
def test_an_independent_cited_clause_survives_the_next_unsupported_path(
    first, supported, separator
):
    literal = "旧纸条会留下折痕"
    unsupported = "它会顺着折痕弯下去"
    gate = read_lesson({"paper": (2, f"{literal}，折痕会改变下一次承重时的形状。")})
    result = gate.review(f"{first}{separator}{unsupported}。[[kp:paper]]", final=True)
    assert unsupported not in result.text
    assert all(unsupported not in row["text"] for row in result.answer_segments)
    assert (literal in result.text) == supported
    if supported:
        assert any(
            literal in row["text"] and row["citations"] == ["paper"]
            for row in result.answer_segments
        )
        assert [(c.point_id, c.page) for c in result.citations] == [("paper", 2)]
    else:
        assert first not in result.text
        assert all(literal not in row["text"] for row in result.answer_segments)


# A change of position, route or appearance alone does not establish a direction or mechanism.
# Each tuple gives two subjects with independently verifiable observations in the same domain.
@st.composite
def movements(draw):
    subject, other_subject, first, second = draw(
        st.sampled_from(
            [
                ("小球", "滑块", ("向左移动", "往左移动"), ("向右移动", "往右移动")),
                (
                    "点甲",
                    "点乙",
                    ("绕原点顺时针旋转", "绕原点按顺时针方向旋转"),
                    ("绕原点逆时针旋转", "绕原点按逆时针方向旋转"),
                ),
                ("客车", "货车", ("沿河岸行驶", "沿着河岸行驶"), ("沿山路行驶", "顺着山路行驶")),
                (
                    "颜料",
                    "清水",
                    ("通过纸面孔隙扩散", "经由纸面孔隙扩散"),
                    ("通过表面细沟流动", "经由表面细沟流动"),
                ),
            ]
        )
    )
    if draw(st.booleans()):
        first, second = second, first
    return subject, other_subject, first[0], first[1], second[0]


@pytest.mark.parametrize(
    "evidence",
    [
        "unspecified",
        "other_subject",
        "opposite",
        "unobserved",
        "negative",
        "tentative",
        "conditional",
        "uncertain",
    ],
)
@given(movement=movements(), separator=st.sampled_from(("。", "；")))
def test_a_path_or_mechanism_cannot_be_borrowed_from_another_observation(
    evidence, movement, separator
):
    subject, other_subject, path, _, alternative = movement
    neutral = f"课堂记录描述了{subject}的变化"
    source = {
        "unspecified": f"{neutral}，演示结束后登记结果。",
        "other_subject": f"{neutral}。在这项演示中，{other_subject}会{path}。",
        "opposite": f"在这项演示中，{subject}会{alternative}。{other_subject}会{path}。{neutral}。",
        "unobserved": f"{neutral}。记录表的问题是：{subject}是否会{path}？",
        "negative": f"{neutral}。在这项演示中，{subject}不会{path}。",
        "tentative": f"{neutral}。有人猜测{subject}也许会{path}，实验尚未确认。",
        "conditional": f"{neutral}。如果{subject}会{path}，就要在图上标记终点。",
        "uncertain": f"{neutral}。记录写明，尚不确定{subject}会不会{path}。",
    }[evidence]
    supported = "演示前先记录初始状态。"
    gate = read_lesson({"result": (1, source + supported)})
    claim = f"{subject}会{path}"
    result = gate.review(f"{claim}{separator}{supported}[[kp:result]]", final=True)
    assert claim not in result.text
    assert all(claim not in row["text"] for row in result.answer_segments)
    assert any(
        supported in row["text"] and row["citations"] == ["result"]
        for row in result.answer_segments
    )


@given(movement=movements(), confirmed_page=st.integers(1, 12))
def test_only_the_cited_source_for_this_subject_can_establish_its_direction(
    movement, confirmed_page
):
    subject, other_subject, path, paraphrase, alternative = movement
    supported = f"在这项演示中，{subject}会{path}。"
    opposite = f"在这项演示中，{subject}会{alternative}。"
    gate = read_lesson(
        {
            "observed": (confirmed_page, supported),
            "other": (confirmed_page + 1, f"在这项演示中，{other_subject}会{path}。"),
        }
    )
    approved = gate.review(f"{supported}[[kp:observed]]", final=True)
    assert approved.answer_segments == [
        {"text": supported, "basis": "verbatim", "citations": ["observed"]}
    ]
    assert [(c.point_id, c.page) for c in approved.citations] == [("observed", confirmed_page)]
    restatement = f"因此{subject}将{paraphrase}。"
    explained = gate.review(f"{restatement}[[kp:observed]]", final=True)
    assert any(
        row["text"] == restatement and row["citations"] == ["observed"]
        for row in explained.answer_segments
    )

    # The same words are not supported by a page about another subject, nor is the reverse true.
    for claim, cited in [(supported, "other"), (opposite, "observed")]:
        rejected = gate.review(f"{claim}[[kp:{cited}]]", final=True)
        assert claim not in rejected.text
        assert all(claim not in row["text"] for row in rejected.answer_segments)


@given(
    movement=movements(),
    subject_followed_path=st.booleans(),
    observations=st.lists(st.tuples(st.booleans(), st.booleans()), max_size=8),
)
def test_the_observed_subject_and_path_must_occur_as_one_fact(
    movement, subject_followed_path, observations
):
    subject, other, path, _, alternative = movement
    # Each pair supplies one independent observation. Hypothesis can shrink the lesson
    # down to the smallest set of unrelated facts the answer improperly combines.
    facts = []
    for own, other_followed_path in observations:
        same_path = subject_followed_path if own else other_followed_path
        facts.append(f"{subject if own else other}会{path if same_path else alternative}。")
    pages = {"observations": (1, "".join(facts))} if facts else {}
    answer = f"{subject}会{path}。"
    result = read_lesson(pages).review(f"{answer}[[kp:observations]]", final=True)
    should_appear = subject_followed_path and any(own for own, _ in observations)
    assert (answer in result.text) == should_appear
    assert (
        any(
            answer in row["text"] and row["citations"] == ["observations"]
            for row in result.answer_segments
        )
        == should_appear
    )


FACTORS = st.sampled_from(
    [("河道的宽度", "河道的弯度"), ("纸条的折法", "纸条的厚度"), ("线段的方向", "线段的长度")]
)
GENERAL_RULE = "做比较实验，要让想比较的那个因素成为唯一的差别。"


@given(factors=FACTORS, explicit_local_rule=st.booleans())
def test_a_local_comparison_does_not_authorize_a_universal_rule(factors, explicit_local_rule):
    studied, controlled = factors
    concrete = f"本次保持{controlled}不变，方便比较{studied}。"
    source = f"本轮只比较{studied}。{concrete}" if explicit_local_rule else concrete
    result = read_lesson({"lesson": (1, source)}).review(
        f"{GENERAL_RULE}{concrete}[[kp:lesson]]", final=True
    )
    assert GENERAL_RULE not in result.text
    assert all(GENERAL_RULE not in row["text"] for row in result.answer_segments)
    assert any(
        concrete in row["text"] and row["citations"] == ["lesson"] for row in result.answer_segments
    )


@given(factors=FACTORS, state_general_rule=st.booleans())
def test_explicit_comparison_scope_allows_a_matching_restatement(factors, state_general_rule):
    studied, _ = factors
    if state_general_rule:
        source = "比较实验的原则是只改变待比较的因素，其余条件保持相同。"
        restatement = GENERAL_RULE
    else:
        source = f"本轮只比较{studied}，其他条件保持相同。"
        restatement = f"本轮实验中，{studied}是唯一的差别。"
    result = read_lesson({"rule": (1, source)}).review(f"{restatement}[[kp:rule]]", final=True)
    assert any(
        restatement in row["text"] and row["citations"] == ["rule"]
        for row in result.answer_segments
    )


@given(factors=FACTORS, swap=st.booleans())
def test_sole_difference_applies_to_the_studied_factor_not_a_similarly_named_one(factors, swap):
    studied, other = reversed(factors) if swap else factors
    supported = f"本轮实验中，{studied}是唯一的差别。"
    wrong = f"本轮实验中，{other}是唯一的差别。"
    lesson = read_lesson({"rule": (1, supported)})
    result = lesson.review(f"{wrong}{supported}[[kp:rule]]", final=True)
    assert wrong not in result.text
    assert all(wrong not in row["text"] for row in result.answer_segments)
    assert any(
        supported in row["text"] and row["citations"] == ["rule"] for row in result.answer_segments
    )


@pytest.mark.parametrize(
    ("source", "restatement"),
    [
        ("观察表明，小球向左移动。", "实验中观察到小球往左移动。"),
        ("观察表明，小球向左移动。", "可以看到小球向左移动。"),
        ("观察表明，小球向左移动。", "观察到小球朝左移动。"),
        ("先记录小球是否停止；滑块会向左移动。", "因此滑块将往左移动。"),
        ("对照两轮的记录可以比较纸条的弯曲形状。", "通过对照两轮记录可以比较纸条的弯曲形状。"),
    ],
)
def test_observation_and_comparison_wording_adds_no_physical_mechanism(source, restatement):
    decision = read_lesson({"observation": (1, source)}).review(
        f"{restatement}[[kp:observation]]", final=True
    )
    assert any(
        restatement in row["text"] and row["citations"] == ["observation"]
        for row in decision.answer_segments
    )


@given(
    mismatch=st.sampled_from(("speed", "cause", "subject", "opposite", "uncertain")),
    direction=st.sampled_from(("左", "右")),
)
def test_reporting_an_observation_cannot_add_speed_cause_certainty_or_a_different_subject(
    mismatch, direction
):
    opposite = "右" if direction == "左" else "左"
    reported = f"小球向{direction}移动"
    source = f"观察表明，{reported}。"
    if mismatch == "uncertain":
        source = f"还不能确定小球是否向{direction}移动。"
    altered = {
        "speed": f"小球快速向{direction}移动",
        "cause": f"小球因为受到磁力而向{direction}移动",
        "subject": f"滑块向{direction}移动",
        "opposite": f"小球向{opposite}移动",
        "uncertain": reported,
    }[mismatch]
    decision = read_lesson({"observation": (1, source)}).review(
        f"实验中观察到{altered}。[[kp:observation]]", final=True
    )
    assert altered not in decision.text
    assert all(altered not in row["text"] for row in decision.answer_segments)


@given(
    direction=st.sampled_from(("左", "右")),
    swap=st.booleans(),
    separator=st.sampled_from(("，", "。")),
)
def test_the_same_pronoun_cannot_transfer_an_observation_between_subjects(
    direction, swap, separator
):
    observed, different = ("小球", "滑块") if swap else ("滑块", "小球")
    movement = f"它会向{direction}移动。"
    observation = f"观察{observed}{separator}{movement}"
    gate = read_lesson({"observation": (1, f"{observation}{different}的方向尚未确定。")})
    correctly_attributed = gate.review(f"{observation}[[kp:observation]]", final=True)
    assert f"观察{observed}" in correctly_attributed.text
    assert any(
        movement in row["text"] and row["citations"] == ["observation"]
        for row in correctly_attributed.answer_segments
    )
    mistaken = gate.review(f"观察{different}{separator}{movement}[[kp:observation]]", final=True)
    assert movement not in mistaken.text
    assert all(movement not in row["text"] for row in mistaken.answer_segments)


@given(direction=st.sampled_from(("左", "右")), subject=st.sampled_from(("小球", "滑块")))
def test_a_possible_direction_can_be_restated_without_becoming_a_certainty(direction, subject):
    gate = read_lesson({"trial": (2, f"{subject}可能会向{direction}移动。")})
    tentative = f"因此{subject}可能往{direction}移动。"
    retained = gate.review(f"{tentative}[[kp:trial]]", final=True)
    assert any(
        row["text"] == tentative and row["citations"] == ["trial"]
        for row in retained.answer_segments
    )
    certain = f"因此{subject}会往{direction}移动。"
    rejected = gate.review(f"{certain}[[kp:trial]]", final=True)
    assert certain not in rejected.text
    assert all(certain not in row["text"] for row in rejected.answer_segments)
