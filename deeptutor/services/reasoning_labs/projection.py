"""Construct the public lab-artifact.v1 without forwarding private pack data."""

from fractions import Fraction
from typing import Any, Literal, NamedTuple

from .contracts import CheckedRun, ErrorCode, PackError, StudyCase
from .registry import profile_for

_PROMPTS = {
    "home": (
        "Keep both speeds and ride all the way home. What is the average speed?",
        "保持两段速率，骑回起点。全程平均速率是多少？",
    ),
    "equal_time": (
        "Ride for the same time each way. What is the average speed?",
        "去程和回程用时相同。全程平均速率是多少？",
    ),
    "grow_blue": (
        "Give more unstarred books blue covers. What fraction of blue books have a star?",
        "给更多无星书换上蓝封面。蓝封书中有星的占几成？",
    ),
    "swap_given": (
        "Keep the new covers. What fraction of starred books are blue?",
        "保持换封面后的书不变。带星书中蓝封的占几成？",
    ),
    "stay_out": (
        "Only students with badges entered. Is a badge holder staying out consistent with this?",
        "只有佩证的学生入场了。有人佩证却没入场，与原句相容吗？",
    ),
    "enter_without_badge": (
        "Only students with badges entered. Is entering without a badge consistent with this?",
        "只有佩证的学生入场了。有人没佩证却入场了，与原句相容吗？",
    ),
    "admit_either": (
        "In the speed (A) and accuracy (B) tests, {both} passed both, {aOnly} passed only A, "
        "{bOnly} passed only B and {neither} passed neither. Among all players who passed "
        "at least one test, what fraction passed the accuracy test?",
        "速度（A）和准确率（B）都达标的有 {both} 人，仅速度达标 {aOnly} 人，仅准确率达标 {bOnly} 人，"
        "两项都未达标 {neither} 人。速度或准确率至少一项达标就入选。所有入选者中，准确率达标的占几分之几？",
    ),
    "add_volatility": (
        "Stake {betPct}% of your current points each round. Replace a fixed return with "
        "independent fair coin flips at the same expected rate of return. Your stake "
        "gains {gainPct}% on heads or loses {lossPct}% on tails. In two flips, you get "
        "one head and one tail. What is the ratio of your final balance to your starting balance?",
        "每轮押上当前积分的 {betPct}%。把固定回报改为每轮独立抛一次公平硬币，"
        "每轮的期望收益率不变。押出的积分遇正面增加 {gainPct}%，遇反面减少 {lossPct}%。"
        "两轮恰好一正一反，最终总积分是最初的几倍？",
    ),
    "raise_dimension": (
        "Each coordinate ranges over [−1, 1]. Keep the central {innerNum}/{innerDen} of "
        "each interval. "
        "Go from one dimension to {dimAfter}. What fraction of the volume is outside the core?",
        "每个坐标的取值范围都是 [−1, 1]。每个方向只保留居中且占全长 {innerNum}/{innerDen} 的一段。"
        "从 1 维升到 {dimAfter} 维后，外壳占总体积的几分之几？",
    ),
    "rearrange": (
        "In 1 − 1/2 + 1/3 − 1/4 + … keep each sign's terms in order. Instead of alternating, "
        "take {posPerNeg} positives then one negative. What is the sum after {groups} groups?",
        "将 1 − 1/2 + 1/3 − 1/4 + … 的正项和负项各自按原顺序排队。"
        "把一正一负改成每组先取 {posPerNeg} 个正项再取 1 个负项。取完 {groups} 组，和是多少？",
    ),
    "add_keys": (
        "Each key independently picks a bucket uniformly at random. Start with two keys "
        "and add the rest. What does the selected rule predict for the probability "
        "that at least two keys share a bucket?",
        "每个键都独立、等概率地落入一个桶。从两个键增加到给定数量后，"
        "用所选规则预测，至少有两个键落入同一桶的概率是多少？",
    ),
    "increase_big": (
        "Increase A and keep B fixed. {rounding} What do (A + B) − A and B + (A − A) each give?",
        "增大 A，保持 B 不变。比较 (A + B) − A 和 B + (A − A)。{rounding}两种算法各得到多少？",
    ),
    "open_shortcut": (
        "Model {commuters} drivers as a continuous flow split evenly between S→A→T and "
        "S→B→T. On S→A and B→T, travel time in minutes equals each road’s flow divided by "
        "{ratePerMin}. S→B and A→T each take {fixedMinutes} minutes. A zero-minute one-way "
        "shortcut A→B opens. How long does S→T take when no one can save time by switching "
        "routes alone?",
        "把 {commuters} 名通勤者的车流看作连续可分，起初均分在 S→A→T 和 S→B→T 两条路上。"
        "S→A 和 B→T 各自的耗时（分钟）等于该段流量除以 {ratePerMin}，S→B 和 A→T 各用 "
        "{fixedMinutes} 分钟。零耗时的单向捷径 A→B 开通后，当任何人单独改道都无法缩短行程时，"
        "从 S 到 T 要几分钟？",
    ),
    "add_cause_b": (
        "In the first scenario only A occurs. In the second, A and B occur independently "
        "at the same time. Either alone suffices for the outcome. Under NESS, is A a "
        "necessary element of at least one sufficient set of actual events in the second scenario?",
        "第一种情形只有 A 发生。第二种情形中，A 和 B 同时独立发生，任一事件单独发生都足以导致结果。"
        "按 NESS 检验，第二种情形中的 A 是某个充分条件集合中的必要要素吗？",
    ),
}


class ProbabilityCopy(NamedTuple):
    title: str
    change: str
    rules: dict[str, str]
    question: str
    explanation: str


# Keep rule labels and the reveal explanation out of the prediction artifact.
PROBABILITY_COPY = {
    "bayes": {
        "en": ProbabilityCopy(
            "What does a positive test tell you?",
            "Lower the prevalence",
            {
                "sensitivity": "Share testing positive among people with the condition",
                "positive_predictive_value": "Share with the condition among people who tested positive",
            },
            "In a simulated screening of {population} people, {sensitivity}% of those with the "
            "condition test positive and {specificity}% of those without it test negative. "
            "Prevalence drops from 50% to {prevalence}%. What fraction of those who test "
            "positive have the condition?",
            "The test is unchanged. The group without the condition is now large enough "
            "that false positives outnumber true positives.",
        ),
        "zh-CN": ProbabilityCopy(
            "检测呈阳性，意味着什么？",
            "降低患病率",
            {
                "sensitivity": "患病者中测出阳性的比例",
                "positive_predictive_value": "阳性者中真正患病的比例",
            },
            "模拟筛查每次检测 {population} 人。患病者中有 {sensitivity}% 测出阳性，"
            "未患病者中有 {specificity}% 测出阴性。患病率从 50% 降到 {prevalence}% 后，"
            "测出阳性的人里，真正患病的占几分之几？",
            "检测方法没变。未患病的人变多了，测出阳性的人里，反而是没患病的占多数。",
        ),
    },
    "simpson": {
        "en": ProbabilityCopy(
            "Which clinic has the higher recovery rate?",
            "Change the mix of mild and severe cases",
            {
                "pooled": "Pool patients using actual group sizes",
                "equal_weights": "Give each group 50% of the weight at each clinic",
            },
            "Two fictional clinics each see {patientsPerClinic} patients. Recovery rates for "
            "mild and severe cases stay fixed. A's rates are {mildA}% and {severeA}%. B's are "
            "{mildB}% and {severeB}%. Both start with an even split. Now {severeShareA}% of "
            "A's cases and {severeShareB}% of B's are severe. At each clinic, give the mild "
            "group and the severe group 50% of the weight each. What is A's recovery rate "
            "divided by B's?",
            "A has the higher recovery rate in both groups but sees more severe cases. "
            "These figures alone cannot tell us which clinic provides better care.",
        ),
        "zh-CN": ProbabilityCopy(
            "哪家诊所的治愈率更高？",
            "调整两家诊所接诊的轻重症比例",
            {"pooled": "按实际人数合并", "equal_weights": "轻症组和重症组各占一半"},
            "两家虚构诊所各接诊 {patientsPerClinic} 人。轻症和重症的治愈率保持不变，"
            "A 分别为 {mildA}% 和 {severeA}%，B 分别为 {mildB}% 和 {severeB}%。"
            "起初两家轻重症各半，现在重症占 A 的 {severeShareA}%、B 的 {severeShareB}%。"
            "如果两家都按轻重症各半来算，A 的治愈率是 B 的多少倍？",
            "轻症和重症分开看，都是 A 的治愈率更高，但 A 接诊的重症更多。"
            "仅凭这些数据无法判断哪家治疗效果更好。",
        ),
    },
}


def probability_question(case: StudyCase, locale: str) -> str:
    """Render only validated, public inputs. The second clinic's share is complementary."""
    kind = profile_for(case.profile).kind
    values = dict(case.facts)
    if kind == "simpson":
        values["severeShareB"] = 100 - int(values["severeShareA"])
    return PROBABILITY_COPY[kind][locale].question.format_map(values)


def _percent(rate: str) -> str:
    # Both group rates and weights are integer percentages, so basis points are exact.
    points = Fraction(rate) * 10000
    if points.denominator != 1:
        raise PackError(ErrorCode.E_ORACLE, "/derived", "expected whole basis points")
    units, decimals = divmod(points.numerator, 100)
    return f"{units}.{decimals:02}".rstrip("0").rstrip(".") + "%"


def _probability_reveal(run: CheckedRun, locale: str) -> dict[str, Any]:
    profile = profile_for(run.case.profile)
    copy = PROBABILITY_COPY[profile.kind][locale]
    default, reference = profile.rules
    selected = run.rule or default
    zh = locale == "zh-CN"
    after = run.derived["after"]
    if profile.kind == "bayes":
        true_positives = after["tp"]
        positives = true_positives + after["fp"]
        summary = (
            f"{positives} 人测出阳性，其中 {true_positives} 人真正患病。"
            if zh
            else f"Of the {positives} positive tests, {true_positives} came from people with the condition."
        )
    else:
        # The original cohorts already have the requested 50/50 mix.
        before = run.derived["before"]
        a, b = _percent(after["A"]["rate"]), _percent(after["B"]["rate"])
        equal_a, equal_b = _percent(before["A"]["rate"]), _percent(before["B"]["rate"])
        summary = (
            f"按实际人数，A {a}、B {b}，A/B 小于 1。两组各占一半，A {equal_a}、B {equal_b}，A/B 大于 1。"
            if zh
            else f"B leads overall (A {a} vs B {b}, A/B < 1). "
            f"A leads when the groups count equally (A {equal_a} vs B {equal_b}, A/B > 1)."
        )
    parts = [summary, copy.explanation]
    if selected == reference:
        parts.insert(
            0,
            f"两列现在都用同一种方法，结果都是 {run.after[1]}。"
            if zh
            else f"Both columns now use the same rule and give {run.after[1]}.",
        )
    return {
        "labels": [copy.rules[selected], copy.rules[reference]],
        "explanation": ("" if zh else " ").join(parts),
    }


def _ergodicity_explanation(run: CheckedRun, locale: str) -> str:
    # The spread preserves the mean, even when both columns show the chosen path.
    mean = run.before[1]
    path = f"{run.derived['heads']} × {run.derived['tails']} = {run.after[1]}"
    if locale == "zh-CN":
        return (
            f"四条等可能路径的平均倍数是 {mean}。题目指定一正一反，无论先后，"
            f"两轮的积分倍数相乘都得到 {path}。仅凭这两轮无法推断长期规律。"
        )
    return (
        f"The four equally likely paths have a mean multiplier of {mean}. "
        f"With one head and one tail in either order, the multiplier is {path}. "
        "Two rounds alone cannot establish a long-run pattern."
    )


def _causation_explanation(locale: str) -> str:
    if locale == "zh-CN":
        return (
            "去掉 A，单靠 B 仍会造成同一结果，所以若无检验给出否定答案。"
            "A 单独就足够，且是充分集 {A} 中的必要要素，所以 NESS 给出肯定答案。"
            "两项检验只讨论事实因果，不判定法律责任。"
        )
    return (
        "Without A, B alone still produces the outcome, so the but-for test says no. "
        "A is a necessary part of the sufficient set {A}, so NESS says yes. "
        "These tests address factual causation only. They do not decide legal liability."
    )


def _collider_explanation(run: CheckedRun, locale: str) -> str:
    # On a pool_rate rerun neither column holds the speed subgroup's rate.
    counts = run.derived
    speed = Fraction(counts["cells_after"][0], counts["a_passed"])
    pool = run.after[1]
    share = f"{counts['b_passed']}/{counts['admitted']}"
    if share != pool:
        share += f"（{pool}）" if locale == "zh-CN" else f" ({pool})"
    if locale == "zh-CN":
        columns = (
            f"筛选后，两列同为 {pool}，因为两种方法都统计全体入选者。"
            if run.rule == "pool_rate"
            else "第一列只统计速度达标者，第二列统计全体入选者。"
        )
        return (
            f"速度达标者中，准确率达标的仍占 {speed}。全体入选者中，准确率达标的占 {share}。"
            f"{columns}这种负关联来自筛选，不能据此推断因果关系。"
        )
    columns = (
        f"Both columns show {pool} after selection because both methods count all admitted players. "
        if run.rule == "pool_rate"
        else "The first column counts only speed-passers. The second counts all admitted players. "
    )
    return (
        f"Among speed-passers, the accuracy pass rate is still {speed}. Among all admitted "
        f"players, it is {share}. {columns}Selection creates a negative association. "
        "It does not show that greater speed causes lower accuracy."
    )


_RULE_NAMES = {
    "linear_shell": ("One-axis estimate", "按单轴长度估算"),
    "volume_shell": ("Volume calculation", "按体积计算"),
    "order_invariant": ("Original alternating sum", "按原顺序求和"),
    "rearranged_sum": ("Rearranged sum", "按新顺序求和"),
}

_EXPLANATIONS = {
    "shell": (
        "“{linear_shell}” gives {before} for the shell. “{volume_shell}” gives {after}. "
        "The core still occupies {core} of the cube. "
        "A point stays in the core only if all d coordinates lie in the central interval. "
        "Keeping a fraction r on each axis leaves rᵈ in the core and 1 − rᵈ in the shell.",
        "{linear_shell}，外壳占比 {before}。{volume_shell}，外壳占比 {after}，内核仍占 {core}。"
        "一个点的 d 个坐标都落在中段，它才在内核里。每个方向保留的长度比例都是 r，"
        "内核的体积占比就是 rᵈ，外壳占比是 1 − rᵈ。",
    ),
    "series": (
        "The “{rearranged_sum}” is {gain} higher than the “{order_invariant}”. "
        "The original order uses {terms_before} terms "
        "and the new order uses {terms_after}. Reordering the same finite set would leave "
        "its sum unchanged. The infinite series "
        "converges conditionally. Both orders use every term once. After N groups with p "
        "positives each, the extra positive terms numbered N + 1 through pN contribute a "
        "gap tending to (ln p)/2. Here the limit shifts from ln 2 to ln 2 + (ln {p})/2.",
        "与“{order_invariant}”相比，“{rearranged_sum}”得到的部分和增加了 {gain}。"
        "两次分别取了 {terms_before} 项和 {terms_after} 项，"
        "同一组有限项换序求和仍会得到相同的数。这个无穷级数条件收敛，两种顺序中每一项都只出现一次。"
        "每组取 p 个正项时，前 N 组多取了正项队列中第 N + 1 到第 pN 项。"
        "它们的和趋于 (ln p)/2，所以这里的极限从 ln 2 变成 ln 2 + (ln {p})/2。",
    ),
}


def _volume_percent(value: Fraction) -> str:
    # Only the display is rounded. Keep the exact fractions in the comparison.
    exact = value * 10_000
    scaled = round(exact)
    if value < 1 and scaled == 10_000:
        return ">99.99%"
    whole, hundredths = divmod(scaled, 100)
    prefix = "" if scaled == exact else "≈"
    return f"{prefix}{whole}.{hundredths:02d}%"


_RULE_LABELS = {
    "linear": ("Mean number of other keys in the first key’s bucket", "其他键命中首键桶的期望个数"),
    "single_target": ("Chance of a collision with the first key", "与首键碰撞的概率"),
    "any_pair": ("Chance that any two keys share a bucket", "任意两键同桶的概率"),
    "add_first": ("(A + B) − A (add first)", "(A + B) − A（先加后减）"),
    "cancel_first": ("B + (A − A) (cancel A first)", "B + (A − A)（先抵消 A）"),
}


def precision_instruction(digits: int | str, locale: str) -> str:
    if locale == "en":
        return f"Round each step to {digits} significant decimal digits, with ties to even."
    return f"每步都保留 {digits} 位十进制有效数字。若正好在两个可表示数中间，选末位为偶数的那个。"


def _birthday_explanation(run: CheckedRun, locale: str) -> str:
    linear = run.derived["linear"][1]
    target = run.derived["single_target"][1]
    pairs = run.derived["pair_counts"][1]
    collision = run.after[1]
    if locale == "en":
        return (
            f"The expected number of other keys in the first key’s bucket is {linear}. "
            f"The probability that at least one other key hits that bucket is {target}. "
            f"Across all {pairs} pairs, the probability that any two keys share a bucket is "
            f"{collision}."
        )
    return (
        f"其他键命中首键所在桶的期望个数是 {linear}。"
        f"其余键中至少一个命中该桶的概率是 {target}。"
        f"任意两键同桶指全部 {pairs} 对键中至少一对碰撞，概率是 {collision}。"
    )


def _precision_traces(run: CheckedRun) -> dict[str, dict[str, str]]:
    # Both orders stay visible even when the selected rule matches the reference.
    facts, steps = run.case.facts, run.derived
    small = facts["small"]
    traces: dict[str, dict[str, str]] = {"add_first": {}, "cancel_first": {}}
    for i, (stage, key, pair) in enumerate(
        (("before", "bigBefore", run.before), ("after", "bigAfter", run.after))
    ):
        big = facts[key]
        exact = steps["exact_sums"][i]
        rounded = steps["rounded_sums"][i]
        residual = steps["residuals"][i]
        difference = steps["differences"][i]
        rounding = f" → {rounded}" if exact != rounded else ""
        traces["add_first"][stage] = (
            f"{big} + {small} = {exact}{rounding}, {rounded} − {big} = {residual}"
        )
        traces["cancel_first"][stage] = (
            f"{big} − {big} = {difference}, {small} + {difference} = {pair[1]}"
        )
    return traces


def _precision_explanation(run: CheckedRun, locale: str) -> str:
    exact = run.derived["exact_sums"][1]
    rounded = run.derived["rounded_sums"][1]
    if exact == rounded:
        return "The sum is exact." if locale == "en" else "加法所得的和可以精确表示。"
    lost = run.derived["residuals"][1] == "0"
    if locale == "en":
        effect = "lost" if lost else "distorted"
        return (
            f"In (A + B) − A, the first addition rounds {exact} to {rounded}. B is already "
            f"{effect} before subtraction. In B + (A − A), cancelling A first preserves B."
        )
    effect = "完全丢失" if lost else "产生偏差"
    return (
        f"在 (A + B) − A 中，第一步加法舍入把 {exact} 变成了 {rounded}，"
        f"小量 B 在减法之前就已{effect}。B + (A − A) 先抵消 A，保留了 B。"
    )


_WAREHOUSE = {"actorA": "West fire", "actorB": "East fire", "outcome": "Warehouse destroyed"}
_WAREHOUSE_PROMPT = (
    "In the first scenario, only the west fire (A) starts. In the second, the west fire "
    "and east fire (B) start independently at the same time. There are no other causes. "
    "Each fire alone would have destroyed the warehouse. NESS asks whether an event is "
    "a necessary element of a sufficient set of actual events. Under the NESS test, "
    "was the west fire a cause of the loss in the second scenario?",
    "第一种情形只有西侧起火（A）。第二种情形中，西侧（A）和东侧（B）同时独立起火。"
    "没有其他起火原因，任一场火都足以烧毁仓库。NESS 指“充分条件集合中的必要要素”。"
    "一组实际发生的事件足以造成损害，去掉该要素后，这一组就不再充分。"
    "按 NESS 检验，第二种情形中西侧的火是损害的事实原因吗？",
)


def _shortcut_reveal(run: CheckedRun, locale: str) -> str:
    old, new = run.before[1], run.after[1]
    alternative = run.derived["minutes_after"]["SAT"]
    if locale == "en":
        return (
            f"The “Pre-opening 50-50 split” benchmark is {old} minutes. "
            "At Wardrop equilibrium (a non-atomic Nash equilibrium), everyone uses the "
            f"shortcut. The full S→A→B→T trip takes {new} minutes. A driver switching "
            f"alone to either original route would need {alternative} minutes."
        )
    return (
        f"开通前的均分基准为 {old} 分钟。开通后，所有人都走捷径，S→A→B→T 全程用时 {new} 分钟。"
        f"若一人单独改走任一条原路线，就要 {alternative} 分钟。这就是沃德罗普均衡（非原子纳什均衡）。"
    )


def project(
    case: StudyCase,
    evaluated: CheckedRun,
    *,
    phase: Literal["prepare", "reveal"],
    request_id: str,
    run_id: str,
    rev: int,
    locale: str,
    binding_ref: str,
    rule_ref: str | None,
) -> dict[str, Any]:
    if phase not in ("prepare", "reveal") or locale not in ("en", "zh-CN"):
        raise PackError(ErrorCode.E_DOMAIN, "", "invalid phase or locale")
    if evaluated.case != case or evaluated.rule != rule_ref:
        raise PackError(ErrorCode.E_DOMAIN, "/rule_ref", "run does not match case and rule")

    change = evaluated.change
    profile = profile_for(case.profile)
    kind = profile.kind
    facts = case.facts
    reveal = phase == "reveal"
    language = 0 if locale == "en" else 1
    prompt = (
        probability_question(case, locale)
        if kind in PROBABILITY_COPY
        else _PROMPTS[change][language]
    )
    if kind == "trip":
        view = {k: facts[k] for k in ("outKmh", "backKmh", "outHours")}
        response = {"kind": "rational", "unit": "km/h"}
    elif kind == "grid":
        view = {k: facts[k] for k in ("total", "starred", "both", "blueAfter")}
        view["blueBefore"] = facts["starred"]
        response = {"kind": "rational"}
    elif kind in PROBABILITY_COPY:
        keys = (
            ("population", "sensitivity", "specificity", "prevalence")
            if kind == "bayes"
            else ("patientsPerClinic", "mildA", "severeA", "mildB", "severeB", "severeShareA")
        )
        view = {k: facts[k] for k in keys}
        response = {"kind": "rational"}
    elif kind == "collider":
        view = {k: facts[k] for k in ("both", "aOnly", "bOnly", "neither")}
        response = {"kind": "rational"}
        prompt = prompt.format_map(view)
    elif kind == "ergodicity":
        view = {k: facts[k] for k in ("gainPct", "lossPct", "betPct")}
        response = {"kind": "rational"}
        prompt = prompt.format_map(view)
    elif kind == "shell":
        view = {k: facts[k] for k in ("innerNum", "innerDen", "dimAfter")}
        response = {"kind": "rational"}
    elif kind == "series":
        view = {k: facts[k] for k in ("groups", "posPerNeg")}
        response = {"kind": "rational"}
    elif kind == "birthday":
        view = {k: facts[k] for k in ("buckets", "itemsAfter")}
        response = {"kind": "rational"}
    elif kind == "precision":
        view = {k: facts[k] for k in ("bigBefore", "bigAfter", "small", "precisionDigits")}
        response = {"kind": "rational"}
        prompt = prompt.format(rounding=precision_instruction(facts["precisionDigits"], locale))
    elif kind == "braess":
        view = {k: facts[k] for k in ("commuters", "ratePerMin", "fixedMinutes")}
        response = {"kind": "rational", "unit": "min"}
        prompt = prompt.format_map(facts)
        if reveal:
            prompt += "\n" + _shortcut_reveal(evaluated, locale)
    elif kind == "causation":
        view = {k: facts[k] for k in ("actorA", "actorB", "outcome")}
        response = {"kind": "boolean"}
        if facts == _WAREHOUSE:
            prompt = _WAREHOUSE_PROMPT[language]
    else:
        view = {
            "event": facts["event"],
            "required": facts["required"],
            "entered": change == "enter_without_badge",
            "badge": change == "stay_out",
        }
        response = {"kind": "boolean"}

    if kind in _EXPLANATIONS:
        prompt = prompt.format_map(view)
        if reveal:
            before, after = Fraction(evaluated.before[1]), Fraction(evaluated.after[1])
            names = {rule: _RULE_NAMES[rule][language] for rule in profile.rules}
            if kind == "shell":
                details = {
                    "before": _volume_percent(before),
                    "after": _volume_percent(after),
                    "core": evaluated.derived["core_by_dimension"][-1],
                }
            else:
                details = {
                    **evaluated.derived,
                    "p": facts["posPerNeg"],
                    "gain": _volume_percent(after / before - 1),
                }
            prompt += " " + _EXPLANATIONS[kind][language].format(**names, **details)
    if kind in ("birthday", "precision"):
        selected = profile.rules[0] if rule_ref is None else rule_ref
        label = _RULE_LABELS[selected][language]
        prompt += f" This run tests “{label}”." if locale == "en" else f"本次检验「{label}」。"

    artifact: dict[str, Any] = {
        "schema": "lab-artifact.v1",
        "request_id": request_id,
        "run_id": run_id,
        "rev": rev,
        "mode": "teaching",
        "state": "await_acceptance" if reveal else "await_prediction",
        "origin": {"kind": "pack", "id": case.id, "rev": case.rev},
        "profile": case.profile,
        "binding_ref": binding_ref,
        "rule_ref": rule_ref,
        "view": {"kind": kind, **view},
        "change": change,
        "prompt": prompt,
        "response": response,
        "allowed": ["revise", "undo", "dismiss"] if reveal else ["predict", "reveal", "dismiss"],
    }
    if reveal:
        comparison: dict[str, Any] = {
            "before": list(evaluated.before),
            "after": list(evaluated.after),
            "first_diff": evaluated.first_diff,
            "derived": evaluated.derived,
            "oracle": evaluated.oracle,
        }
        if kind in PROBABILITY_COPY:
            comparison.update(_probability_reveal(evaluated, locale))
        elif kind == "collider":
            comparison["explanation"] = _collider_explanation(evaluated, locale)
        elif kind == "ergodicity":
            comparison["explanation"] = _ergodicity_explanation(evaluated, locale)
        elif kind == "causation":
            comparison["explanation"] = _causation_explanation(locale)
        elif kind in ("birthday", "precision"):
            comparison["rule_labels"] = {r: _RULE_LABELS[r][language] for r in profile.rules}
        if kind == "birthday":
            comparison["explanation"] = _birthday_explanation(evaluated, locale)
        elif kind == "precision":
            comparison["traces"] = _precision_traces(evaluated)
            comparison["explanation"] = _precision_explanation(evaluated, locale)
        artifact["comparison"] = comparison
    return artifact
