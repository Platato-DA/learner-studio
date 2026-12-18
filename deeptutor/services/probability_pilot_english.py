"""English copy for the local, reviewed question bank.

The keys in each translation refer to the bank's option identities. Numeric
choices share the original notation. Students only see their presentation's
labels, in the same order in both languages.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from deeptutor.services.probability_pilot_bank import question_by_id


@dataclass(frozen=True, slots=True)
class English:
    stem: str
    hint: str
    explanation: str
    choices: dict[str, str] = field(default_factory=dict)
    feedback: dict[str, str] = field(default_factory=dict)
    check: str = ""  # Alternate explanation after a correct follow-up.


def _comparison_choices(item_id: str) -> dict[str, str]:
    # The probabilities are language-neutral. Translate only the verdict so
    # the English options cannot silently drift from the reviewed arithmetic.
    question = question_by_id(item_id)
    if question is None:
        raise ValueError(item_id)
    labels = {"独立": "Independent", "不独立": "Dependent"}
    options = {}
    for key, value in question.choices.items():
        verdict, _, comparison = value.partition(" · ")
        options[key] = f"{labels[verdict]} · {comparison}"
    return options


ENGLISH = {
    "c1-g1-first": English(
        "In a class of 40, 16 belong to a club and 10 both belong and play ball. "
        "One club member is chosen uniformly at random. What is the probability that they play ball?",
        "Which people can be selected under the stated condition?",
        "Of the 16 club members, 10 play ball. P(ball | club) = 10/16 = 5/8.",
        feedback={
            "A": "10/40 uses the whole class. Check who can be selected.",
            "C": "You counted people who do not play ball. Check the requested event.",
            "D": "You excluded everyone who satisfies both conditions from the class. Check the group and event.",
        },
    ),
    "c1-g1-followup": English(
        "Are we drawing from the whole class or from the club members?",
        "Look for the group that the question says to choose from.",
        "Only club members can be chosen. Of those 16 students, 10 play ball, giving 10/16 = 5/8.",
        {"A": "All 40 students", "B": "16 club members"},
        check="The group is right. Of 16 club members, 10 play ball. Check that you entered 10/16 = 5/8.",
    ),
    "c1-g1-new": English(
        "Of 50 assignments, 20 are in English, 12 are excellent and 8 are both. "
        "Draw one uniformly at random. Given that it is excellent, what is the probability it is in English?",
        "Identify the group after “given that” before counting the favorable cases.",
        "Among the 12 excellent assignments, 8 are in English. P(English | excellent) = 8/12 = 2/3.",
        feedback={
            "A": "8/20 reverses the condition. Start with the 12 excellent assignments.",
            "C": "38/50 counts work that was not excellent among all assignments. Start with the excellent ones.",
            "D": "42/50 excludes the assignments that are both excellent and in English. Check the group and event.",
        },
    ),
    "c1-g1-var-a": English(
        "Of 80 magazines, 30 are in Chinese, 18 are illustrated and 12 are both. "
        "Select one uniformly. Given that it is in Chinese, what is the probability it is illustrated?",
        "Which magazines remain after you apply the condition?",
        "12 of the 30 Chinese-language magazines are illustrated, so the probability is 12/30 = 2/5.",
    ),
    "c1-g1-var-b": English(
        "Of 200 passengers, 80 checked baggage, 70 ordered a meal and 50 did both. "
        "Choose a passenger uniformly. Given that they checked baggage, how likely are they to have ordered a meal?",
        "Separate filtering the passengers from counting the meal orders.",
        "50 of the 80 passengers who checked baggage ordered a meal. The probability is 50/80 = 5/8.",
    ),
    "c1-g1-delayed": English(
        "Choose one of these 60 students uniformly. Given that the student plays ball, "
        "what is the probability they belong to the club?\n"
        "Students | Play ball | Do not play\nClub | 15 | 9\nOutside club | 5 | 31",
        "Does the condition select a row or a column?",
        "15 + 5 = 20 students play ball and 15 of them are in the club. "
        "The answer is 15/20 = 3/4. The reverse condition would give 15/24.",
    ),
    "c1-g2-first": English(
        "In a class of 45, 25 can swim, 12 can cycle and 8 can do both. "
        "A student is chosen uniformly. Given that they can cycle, what is the probability they can swim?",
        "Which students satisfy the condition?",
        "8 of the 12 cyclists can swim, so the probability is 8/12 = 2/3.",
    ),
    "c1-g2-followup": English(
        "How many students are eligible once we know the student can cycle?",
        "Which set does the given skill describe?",
        "There are 12 cyclists. The 25 swimmers and the 8 who can do both are different sets. "
        "The probability is 8/12 = 2/3.",
        {"A": "45 (whole class)", "B": "25 (swimmers)", "C": "12 (cyclists)", "D": "8 (both)"},
        check="The group is right. Of 12 cyclists, 8 can swim. Check the ratio 8/12 = 2/3.",
    ),
    "c1-g2-new": English(
        "Of 100 laptops, 40 are silver, 28 are ultralight and 16 are both. "
        "Select one uniformly. Given that it is ultralight, what is the probability it is silver?",
        "Distinguish the known feature from the feature you need to predict.",
        "16 of the 28 ultralight laptops are silver. The probability is 16/28 = 4/7.",
    ),
    "c1-g2-var-a": English(
        "A game log records 30 moves, 18 hits and 11 critical hits among those hits. "
        "Pick a move uniformly. Given a hit, what is the probability it was critical?",
        "Which records remain eligible?",
        "11 of the 18 hits were critical. The probability is 11/18.",
    ),
    "c1-g2-var-b": English(
        "Of 120 surveys, 48 came from first-year students, 50 listed a club preference and 27 did both. "
        "Pick one uniformly. Given that it came from a first-year student, how likely is it to list a preference?",
        "Distinguish the group of respondents from the survey response.",
        "27 of the 48 first-year surveys list a preference. The probability is 27/48 = 9/16.",
    ),
    "c1-g2-delayed": English(
        "Choose a rush order uniformly. What is the probability it came from the online store?\n"
        "Orders → Online 60% → Rush 25%, standard 75%\n"
        "Orders → In store 40% → Rush 50%, standard 50%",
        "Trace each route to a rush order and compare the two contributions.",
        "Online rush orders account for 0.6×0.25 = 3/20. In-store rush orders account for "
        "0.4×0.5 = 4/20. The conditional share is (3/20)/(7/20) = 3/7.",
    ),
    "c1-g3-first": English(
        "Of 50 parts, 40 are grade one and 32 of those meet the size requirement. "
        "Select one uniformly. Given that it is grade one, how likely is it to meet the requirement?",
        "Identify the eligible set before counting the parts of the right size.",
        "32 of the 40 grade-one parts meet the requirement. The probability is 32/40 = 4/5.",
    ),
    "c1-g3-followup": English(
        "How many parts are eligible given that the part is grade one?",
        "What does the condition tell you to keep?",
        "40 parts are grade one. Of those, 32 meet the size requirement, giving 32/40 = 4/5. "
        "The other 10 parts are outside grade one.",
        {
            "A": "50 (all parts)",
            "B": "40 (grade one)",
            "C": "32 (grade one and correct size)",
            "D": "10 (other grades)",
        },
        check="The group is right. Check that you used 32 out of 40 grade-one parts, giving 4/5.",
    ),
    "c1-g3-new": English(
        "Of 80 résumés, 30 mention internships, 24 mention projects and 18 mention both. "
        "Select one uniformly. Given that it mentions projects, how likely is it to mention internships?",
        "First filter the résumés by the known experience.",
        "18 of the 24 résumés that mention projects also list an internship. The probability is 18/24 = 3/4.",
    ),
    "c1-g3-var-a": English(
        "Of 60 cards, 20 are red, 15 are patterned and 11 are both. "
        "Select one uniformly. Given that it is patterned, what is the probability it is red?",
        "Identify the condition and the target separately.",
        "11 of the 15 patterned cards are red. The probability is 11/15.",
    ),
    "c1-g3-var-b": English(
        "Of 200 students, 60 speak Spanish, 50 speak French and 25 speak both. "
        "Choose one uniformly. Given that they speak French, how likely are they to speak Spanish?",
        "Identify the given language before counting students who speak both.",
        "25 of the 50 French speakers also speak Spanish. The probability is 25/50 = 1/2.",
    ),
    "c1-g3-delayed": English(
        "Box A contains 3 red and 2 blue balls. Box B contains 1 red and 3 blue. "
        "Choose a box uniformly and then a ball uniformly from that box. "
        "Given a red ball, what is the probability it came from A?",
        "Draw the two paths that give the observed outcome and label each with its probability.",
        "The paths to red have probabilities 1/2×3/5 = 3/10 and 1/2×1/4 = 1/8. "
        "The probability for A given red is (3/10)/(17/40) = 12/17.",
    ),
    "c2-g1-first": English(
        "Roll a fair six-sided die. A means an even result and B means a result above 4. "
        "Which conclusion and reason are both correct?",
        "List the outcomes in each event and the outcomes they share.",
        "A = {2,4,6}, B = {5,6} and their intersection is {6}. "
        "P(A∩B) = 1/6 = (1/2)×(1/3). The events are independent even though they overlap.",
        _comparison_choices("c2-g1-first"),
    ),
    "c2-g1-followup": English(
        "Which comparison tests whether two events are independent?",
        "Think about how knowing one event occurred should affect the chance of the other.",
        "Independence requires P(A∩B) = P(A)×P(B). For mutually exclusive events it is the union that equals the sum of the probabilities.",
        {
            "A": "P(A∩B) and P(A)×P(B)",
            "B": "P(A∪B) and P(A)+P(B)",
            "C": "P(A∪B) and P(A)×P(B)",
            "D": "P(A∩B) and P(A)+P(B)",
        },
        check="The comparison is right. P(A∩B) = 1/6 and P(A)×P(B) = 1/2×1/3 = 1/6, so the events are independent.",
    ),
    "c2-g1-new": English(
        "Choose an integer uniformly from 1 through 10. A means an even number and B means a multiple of 5. "
        "Which conclusion and reason are both correct?",
        "Calculate P(A), P(B) and P(A∩B).",
        "A contains 2, 4, 6, 8 and 10. B contains 5 and 10. Only 10 is in both. "
        "P(A∩B) = 1/10 = 1/2×1/5, so the events are independent.",
        _comparison_choices("c2-g1-new"),
    ),
    "c2-g1-var-a": English(
        "P(A) = 1/2, P(B) = 1/4 and P(A∪B) = 3/4. Which conclusion and reason are both correct?",
        "How often do you count the overlap when adding the two probabilities?",
        "P(A∩B) = P(A) + P(B) − P(A∪B) = 1/2 + 1/4 − 3/4 = 0. "
        "P(A)×P(B) = 1/8 = 2/16 differs from zero, so the events are dependent.",
        _comparison_choices("c2-g1-var-a"),
    ),
    "c2-g1-var-b": English(
        "A fair spinner has 12 equally likely numbered sectors. A means one of 4 red sectors, "
        "B means one of 6 even sectors and 2 sectors are both. Which conclusion and reason are both correct?",
        "Write the three probabilities and compare the intersection with the product.",
        "P(A) = 4/12, P(B) = 6/12 and P(A∩B) = 2/12. Their product is 24/144 = 2/12, so the events are independent.",
        _comparison_choices("c2-g1-var-b"),
    ),
    "c2-g1-delayed": English(
        "Select one of 100 vehicles uniformly. 40 are electric, 25 are white and 10 are both. "
        "A means electric and B means white. Which conclusion and reason are both correct?",
        "Turn the three counts into probabilities and check independence.",
        "P(A) = 0.4, P(B) = 0.25 and P(A∩B) = 0.10. The product 0.4×0.25 equals 0.10, so the events are independent.",
        _comparison_choices("c2-g1-delayed"),
    ),
    "c2-g2-first": English(
        "Roll a fair six-sided die. A means a 1 and B means a 2. They are mutually exclusive. "
        "Which conclusion and reason are both correct?",
        "Find P(A∩B) and compare it with the product of the two probabilities.",
        "A single roll cannot be both 1 and 2. P(A∩B) = 0 differs from 1/6×1/6 = 1/36, so the events are dependent.",
        _comparison_choices("c2-g2-first"),
    ),
    "c2-g2-followup": English(
        "A and B are mutually exclusive with P(A)>0 and P(B)>0. Which statement holds?",
        "Consider whether both events can occur, then consider each event separately.",
        "Mutually exclusive events cannot occur together. Their intersection has probability zero, "
        "but the two positive probabilities have a positive product. They are dependent.",
        check="The comparison is right. In the die example, P(A∩B) = 0 and the product is 1/36 > 0, so independence fails.",
    ),
    "c2-g2-new": English(
        "Draw one ball uniformly from 5 red and 5 blue balls. A means red and B means blue. "
        "Which conclusion and reason are both correct?",
        "List the possible outcomes for a single draw, then test for independence.",
        "One ball cannot be both red and blue. P(A∩B) = 0 but P(A)×P(B) = 1/4, so the events are dependent.",
        _comparison_choices("c2-g2-new"),
    ),
    "c2-g2-var-a": English(
        "P(A) = 0.3, P(B) = 0.4 and P(A∪B) = 0.58. Which conclusion and reason are both correct?",
        "Sketch the events and their union. Which region has been counted twice?",
        "P(A∩B) = P(A) + P(B) − P(A∪B) = 0.3 + 0.4 − 0.58 = 0.12. "
        "The product P(A)×P(B) = 0.3×0.4 = 0.12 matches the intersection, so the events are independent.",
        _comparison_choices("c2-g2-var-a"),
    ),
    "c2-g2-var-b": English(
        "One student is chosen uniformly at random from a class of 30, including Ming and Hong, for duty today. "
        "A means Ming is chosen and B means Hong is chosen. Which conclusion and reason are both correct?",
        "Can the two students be chosen together?",
        "Each student has probability 1/30. Only one is chosen, so P(A∩B) = 0 while P(A)×P(B) = 1/900. The events are dependent.",
        _comparison_choices("c2-g2-var-b"),
    ),
    "c2-g2-delayed": English(
        "Draw one ticket uniformly from 100. One wins first prize, three win second prize and none wins both. "
        "A means first prize and B means second prize. Which conclusion and reason are both correct?",
        "Consider the intersection and the individual chances separately.",
        "No ticket wins both. P(A∩B) = 0 while P(A)×P(B) = 0.01×0.03 = 0.0003, so the events are dependent.",
        _comparison_choices("c2-g2-delayed"),
    ),
    "c2-g3-first": English(
        "Two players take one independent shot each with hit probabilities 0.6 and 0.5. "
        "What is the probability both score?",
        "Distinguish both players scoring from at least one scoring.",
        "The shots are independent. The probability both score is 0.6×0.5 = 0.3.",
    ),
    "c2-g3-followup": English(
        "Which formula always gives the probability that two independent events both occur?",
        "Distinguish both players scoring from at least one scoring.",
        "For independent events, the probability both occur equals the product. Here it is 0.6×0.5 = 0.3.",
        check="The formula is right. Check the multiplication and the input. The result is 0.6×0.5 = 0.3.",
    ),
    "c2-g3-new": English(
        "Events A and B are independent. P(A) = 0.4 and P(B) = 0.7. What is the probability that both occur?",
        "Write the event in symbols and use independence.",
        "P(A∩B) = P(A)×P(B) = 0.4×0.7 = 0.28.",
    ),
    "c2-g3-var-a": English(
        "Events A and B are independent. P(A) = 0.5 and P(B) = 0.2. What is the probability that both occur?",
        "Is the requested event an intersection or a union?",
        "P(A∩B) = 0.5×0.2 = 0.1.",
    ),
    "c2-g3-var-b": English(
        "Events A and B are independent. P(A) = 1/3 and P(B) = 3/4. What is the probability that both occur?",
        "Write both events occurring together in set notation.",
        "P(A∩B) = 1/3×3/4 = 1/4.",
    ),
    "c2-g3-delayed": English(
        "An ideal series circuit conducts if and only if both switches are closed. "
        "They close independently with probabilities 0.8 and 0.9. What is the probability the circuit conducts?",
        "Translate the circuit condition into an event involving the switches.",
        "Both independent switches must close. The probability is 0.8×0.9 = 0.72.",
    ),
}
