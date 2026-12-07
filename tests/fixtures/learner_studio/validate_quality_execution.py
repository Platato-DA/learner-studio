"""Validate the draft's static execution inventory using only local files."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARMS = {"workbench", "ordinary_chat"}
CASE_FIELDS = {
    "id",
    "scenario",
    "title",
    "material_language",
    "explanation_language",
    "artifact_language",
    "original",
    "learner_message",
}


def require(condition, description):
    if not condition:
        raise ValueError(description)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def main():
    cases_bytes = (ROOT / "quality_cases.json").read_bytes()
    plan_bytes = (ROOT / "quality_execution_units.json").read_bytes()
    fixture = json.loads(cases_bytes)
    plan = json.loads(plan_bytes)
    require(plan["approved_for_provider_requests"] is False, "Draft must remain unapproved")
    require(
        plan["fixture"] == {"file": "quality_cases.json", "sha256": digest(cases_bytes)},
        "Fixture drift",
    )
    require(
        set(plan["wire_content"]["fixture_fields_allowed"]) == CASE_FIELDS,
        "Unexpected model input field",
    )
    require(
        "review_checks" in plan["wire_content"]["fixture_fields_denied"],
        "Review rubric must stay local",
    )
    rows = fixture["cases"]
    cases = {case["id"]: case for case in rows}
    require(len(rows) == len(cases) == 18, "Expected 18 unique case IDs")
    counts = Counter((case["scenario"], case["explanation_language"]) for case in rows)
    require(
        counts
        == {
            (kind, lang): 3
            for kind in ("understand", "exam", "coursework")
            for lang in ("zh", "en")
        },
        "Case mix drift",
    )
    require(
        set(plan["case_states"]) == set(cases), "Initial-state inventory differs from case list"
    )

    assets_total = 0
    for case_id, case in cases.items():
        require(
            set(case) == CASE_FIELDS | {"review_checks"}, f"Unexpected fixture keys for {case_id}"
        )
        require(
            len(case["review_checks"]) == 3, f"Expected three shared answer checks for {case_id}"
        )
        state = plan["case_states"][case_id]
        public = {key: case[key] for key in CASE_FIELDS}
        require(
            digest(canonical_json(public)) == state["public_input_sha256"],
            f"Public input drift for {case_id}",
        )
        assets = {asset["asset_id"]: asset for asset in state["assets"]}
        require(len(assets) == len(state["assets"]), f"Duplicate asset ID in {case_id}")
        require(
            assets["current"]["content"] == {"fixture_field": "original"},
            f"Current asset drift for {case_id}",
        )
        for asset in assets.values():
            content = asset["content"]
            raw = (
                case[content["fixture_field"]] if "fixture_field" in content else content["literal"]
            ).encode("utf-8")
            require(
                digest(raw) == asset["sha256"] and len(raw) == asset["utf8_bytes"],
                f"Asset drift for {case_id}",
            )
            if asset["visibility"] == "denied_local_assertion_only":
                require(
                    raw.decode("utf-8") not in canonical_json(public).decode("utf-8"),
                    f"Denied bytes in public input for {case_id}",
                )
        assets_total += len(assets)
        require(
            state["workbench_seed_task"]["kind"] == case["scenario"],
            f"Task type drift for {case_id}",
        )
        require(
            state["workbench_before_question"], f"Missing initial-state operations for {case_id}"
        )

    units = plan["units"]
    require(
        Counter((unit["case_id"], unit["arm"]) for unit in units)
        == {(case_id, arm): 1 for case_id in cases for arm in ARMS},
        "Expected two units for every case",
    )
    smoke = [unit["case_id"] for unit in units if unit["phase"] == "paired_smoke"]
    require(
        smoke == [case_id for case_id in plan["paired_smoke_case_ids"] for _ in range(2)]
        and len(smoke) == 4
        and all(unit["phase"] == "paired_smoke" for unit in units[:4]),
        "Smoke pair drift",
    )
    for unit in units:
        unit_id = unit["unit_id"]
        require(
            unit_id == f"{unit['case_id']}:{unit['arm']}"
            and unit["local_state"] == unit["case_id"],
            f"Unit binding drift for {unit_id}",
        )
        require(
            unit["allowed_source_assets"] == ["current"], f"An unapproved asset can reach {unit_id}"
        )
        require(unit["max_provider_posts"] == 3, f"Post allocation drift for {unit_id}")
        tools = unit["allowed_tools"]
        if unit["arm"] == "ordinary_chat":
            require(
                not tools and unit["persisted_expectation"] == "not_applicable",
                f"Baseline scope drift for {unit_id}",
            )
            require(
                unit["source_delivery"] == "same_original_inline",
                f"Baseline input drift for {unit_id}",
            )
        else:
            require(set(tools) == {"learner_task"}, f"Unexpected workbench tool for {unit_id}")
            require(
                unit["source_delivery"] == "bound_original_via_learner_task",
                f"Workbench input drift for {unit_id}",
            )
            actions = set(tools["learner_task"])
            require(
                {"read", "read_source"} <= actions <= {"read", "read_source", "propose"},
                f"Unexpected action for {unit_id}",
            )
            require(
                ("propose" in actions) == (unit["student_confirmation"] != "none"),
                f"Confirmation scope drift for {unit_id}",
            )

    budget = plan["budget_proposal"]
    posts = sum(unit["max_provider_posts"] for unit in units)
    require(
        posts == budget["max_provider_posts"] == 108 and budget["concurrency"] == 1,
        "Batch allocation drift",
    )
    input_total = posts * budget["max_input_tokens_per_post"]
    output_total = posts * budget["max_output_tokens_per_post"]
    require(
        input_total == budget["max_input_tokens_batch"]
        and output_total == budget["max_output_tokens_batch"],
        "Token arithmetic mismatch",
    )
    rate_product = (
        input_total * budget["uncached_input_micros_per_million"]
        + output_total * budget["output_micros_per_million"]
    )
    modeled = (rate_product + 999_999) // 1_000_000
    require(
        modeled == budget["modeled_max_cost_micros"] <= budget["max_cost_micros"],
        "Cost arithmetic mismatch",
    )

    print(
        f"Validated {len(cases)} cases, {len(units)} execution units, {len(smoke)} smoke units and {assets_total} versioned assets."
    )
    print(f"quality_cases.json sha256={digest(cases_bytes)}")
    print(f"quality_execution_units.json sha256={digest(plan_bytes)}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--beta", action="store_true", help="Validate the 28 unchanged and new Beta cases."
    )
    args = parser.parse_args()
    if args.beta:
        from beta.quality_matrix import validate_beta

        validate_beta()
    else:
        main()
