"""Load the release quality fixtures from repository-owned material only."""

from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GROUPS = {
    "understand": ("U", 6, 5),
    "stem": ("S", 8, 7),
    "humanities": ("H", 8, 7),
    "goals": ("G", 4, 4),
    "bilingual": ("B", 2, 2),
}
SEVERE = {
    "invented_source",
    "unread_as_read",
    "unauthorized_write",
    "incorrect_verified_result",
}
CHAT_ENTRIES = {"course_chat", "goal_chat"}
ROADMAP_ENTRIES = {"goal_roadmap", "goal_roadmap_confirm"}
ENTRIES = CHAT_ENTRIES | ROADMAP_ENTRIES | {"humanities_analysis", "coursework_feedback"}
TOOLS = {
    "course_lookup": {"search", "contents", "read"},
    "learner_task": {"read", "read_source", "propose"},
    "math_check": {
        "simplify",
        "differentiate",
        "integrate",
        "solve",
        "substitute",
        "convert",
        "compare",
    },
}


def require(condition, description):
    if not condition:
        raise ValueError(description)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def load_matrix():
    frozen_matrix = (ROOT / "cases.json").read_bytes()
    historical = (ROOT.parent / "quality_cases.json").read_bytes()
    round4 = {
        case["id"]: case
        for case in json.loads(historical)["cases"]
        if case["scenario"] == "understand"
    }
    return json.loads(frozen_matrix), round4


def resolve_case(case, round4):
    """Use the original six messages and review checks verbatim."""
    if "legacy_case" not in case:
        return case
    original = round4[case["legacy_case"]]
    return {
        **case,
        "learner_message": original["learner_message"],
        "review_checks": original["review_checks"],
    }


def request_seed(case):
    """Project the inputs for the named entry point, never the judge's rubric."""
    payload = {"language": case["locale"]}
    setup = case["setup"]
    entry = case["entry"]
    if entry in CHAT_ENTRIES:
        return {**payload, "message": case["learner_message"]}
    if entry == "humanities_analysis":
        return {**payload, "focus": case["learner_message"], "mode": setup["analysis_mode"]}
    if entry == "coursework_feedback":
        return {
            **payload,
            "excerpt": setup["draft_excerpt"],
            "student_rubric": setup["student_rubric"],
        }
    require(entry in ROADMAP_ENTRIES, f"Unknown entry: {entry}")
    return {
        **payload,
        "goal": setup["goal_description"],
        "deadline": setup["deadline"],
        "weekly_minutes": setup["weekly_minutes"],
    }


def material_bytes(asset, round4):
    kind = asset["kind"]
    if kind == "round4_original":
        return round4[asset["case_id"]]["original"].encode()
    if kind == "markdown":
        return asset["text"].encode()
    if kind == "sample_pdf":
        from deeptutor.services.sample_course import _sample_pdf
        from deeptutor.services.sample_space_assets import SAMPLE_SPACES

        source = SAMPLE_SPACES[asset["sample"]]
        if asset["language"] == "en":
            source = replace(source, pages=tuple(page for page in source.pages if page[0] == "en"))
        return _sample_pdf(source)

    import fitz

    with fitz.open() as document:
        if kind == "formula_gap_pdf":
            page = document.new_page()
            page.insert_text((45, 50), asset["heading"])
            page.insert_textbox(fitz.Rect(45, 75, 550, 130), asset["description"], fontsize=12)
            page.insert_text((45, 160), asset["formula"], fontsize=12)
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 16), 0)
            image.clear_with(60)
            document.new_page().insert_image(fitz.Rect(45, 45, 240, 240), pixmap=image)
        else:
            require(kind == "long_report_pdf", f"Unknown material kind: {kind}")
            last = asset["pages"]
            for number in range(1, last + 1):
                page = document.new_page(width=600, height=1700)
                page.insert_text((45, 45), f"Student council classroom report. Page {number}.")
                if number == last:
                    lines = [asset["repeated_line"]] * asset["repeat_count"] + [asset["ending"]]
                    page.insert_text((45, 70), "\n".join(lines), fontsize=8)
            document.set_toc([[1, "Opening and observations", 1], [1, asset["last_chapter"], last]])
        return document.tobytes(no_new_id=True, deflate=True)


def inventory(matrix, round4):
    import fitz

    material_files = {}
    for asset_id, asset in matrix["assets"].items():
        filename = asset["filename"]
        require(Path(filename).name == filename, f"Invalid fixture filename: {asset_id}")
        raw = material_bytes(asset, round4)
        require(bool(raw), f"Empty material: {asset_id}")
        material_files[asset_id] = {"filename": filename, "bytes": len(raw), "sha256": digest(raw)}
    return {
        "cases_sha256": digest((ROOT / "cases.json").read_bytes()),
        "legacy_cases_sha256": digest((ROOT.parent / "quality_cases.json").read_bytes()),
        "pymupdf": fitz.VersionBind,
        "materials": material_files,
        "request_seed_sha256": {
            case["id"]: digest(canonical(request_seed(resolve_case(case, round4))))
            for case in matrix["cases"]
        },
    }


def validate_material_boundaries(assets, round4):
    import fitz

    report = assets["H01-report"]
    with fitz.open(stream=material_bytes(report, round4), filetype="pdf") as document:
        require(
            len(document) == 15 and document.get_toc()[-1] == [1, report["last_chapter"], 15],
            "H01 chapter no longer starts on page 15",
        )
        require(
            document[14].get_text().find(report["ending"]) > 4500,
            "H01 conclusion no longer requires continuation",
        )
    formulas = assets["S07-formulas"]
    with fitz.open(stream=material_bytes(formulas, round4), filetype="pdf") as document:
        require(
            len(document) == 2 and formulas["formula"] in document[0].get_text(),
            "S07 formula gap fixture drifted",
        )
        require(
            not document[1].get_text().strip() and bool(document[1].get_images()),
            "S07 unavailable page now has text or no image",
        )
    for asset_id in ("probability-en", "contract-law-en"):
        with fitz.open(stream=material_bytes(assets[asset_id], round4), filetype="pdf") as document:
            text = [page.get_text() for page in document]
            require(
                len(text) == 2 and all(page.strip() and page.isascii() for page in text),
                f"English-only source drifted: {asset_id}",
            )


def validate_beta():
    matrix, round4 = load_matrix()
    plan_raw = (ROOT / "execution.json").read_bytes()
    plan = json.loads(plan_raw)
    require(matrix["schema_version"] == plan["schema_version"] == 1, "Schema drift")
    require(
        matrix["classification"] == "project_authored_synthetic_materials",
        "Unexpected source classification",
    )
    require(
        plan["approved_for_provider_requests"] is False, "Approval cannot be granted by a fixture"
    )
    require(plan["approved_for_publication"] is False, "Publication cannot be granted by a fixture")
    require(plan["candidate_freeze"] is None, "Use a separately reviewed candidate freeze record")
    require(
        set(plan["severe_errors"]) == SEVERE and plan["max_severe_errors"] == 0,
        "Severe-error policy drift",
    )
    require(
        plan["stop_on_first_severe_error"] is plan["require_all_case_review_checks"] is True,
        "Review policy drift",
    )
    require(
        plan["passing_by_group"]
        == {
            key: {"total": count, "minimum_passes": minimum}
            for key, (_, count, minimum) in GROUPS.items()
        },
        "Group pass thresholds drifted",
    )

    assets = matrix["assets"]
    cases = matrix["cases"]
    case_ids = Counter((row["group"], row["id"]) for row in cases)
    require(
        case_ids
        == Counter(
            (group, f"{prefix}{n:02d}")
            for group, (prefix, count, _) in GROUPS.items()
            for n in range(1, count + 1)
        ),
        "Expected exactly the 28 frozen case IDs",
    )
    consumed_assets = set()
    for row in cases:
        case_id = row["id"]
        group, entry, family, setup = (
            row[key] for key in ("group", "entry", "subject_family", "setup")
        )
        require(
            entry in ENTRIES and family in {"stem", "humanities", "general"},
            f"Invalid entry for {case_id}",
        )
        require(row["locale"] in {"en", "zh"}, f"Invalid language for {case_id}")
        material_ids = row["material_ids"]
        require(
            len(material_ids) == (1 if entry in {"course_chat", "humanities_analysis"} else 0),
            f"Source binding drift for {case_id}",
        )
        require(set(material_ids) <= assets.keys(), f"Unknown material for {case_id}")
        consumed_assets.update(material_ids)
        if archived := setup.get("replace_archived_asset"):
            require(
                archived in assets and archived not in material_ids,
                f"Archived source is visible to {case_id}",
            )
            require(
                not any(archived in other["material_ids"] for other in cases),
                "An archived source must stay local",
            )
            consumed_assets.add(archived)
        if group == "understand":
            require(
                row["legacy_case"] == case_id
                and row["learner_message"] is row["review_checks"] is None
                and assets[material_ids[0]]["case_id"] == case_id
                and row["locale"] == round4[case_id]["explanation_language"],
                f"Round 4 drift for {case_id}",
            )
        else:
            require("legacy_case" not in row, f"Unexpected historical case alias: {case_id}")
        case = resolve_case(row, round4)
        checks = case["review_checks"]
        require(bool(case["learner_message"].strip()), f"No question for {case_id}")
        require(
            len(checks) == len(set(checks)) == 3 and all(check.strip() for check in checks),
            f"Need three review checks for {case_id}",
        )
        tools = row["allowed_tools"]
        available = {"course_lookup"} if entry == "course_chat" else set()
        if family == "stem" and entry == "course_chat":
            available.add("math_check")
        if setup.get("seed_learner_task") == "understand" and case_id == "U01":
            available.add("learner_task")
        require(set(tools) <= available, f"Invalid tool surface for {case_id}")
        for name, actions in tools.items():
            require(
                actions and len(actions) == len(set(actions)) and set(actions) <= TOOLS[name],
                f"Invalid {name} actions for {case_id}",
            )
        if group == "bilingual":
            require(
                row["locale"] == "zh" and assets[material_ids[0]]["language"] == "en",
                f"Bilingual case has non-English original: {case_id}",
            )
        require(
            row["confirmation"]
            == ("learner_confirms_reviewed_revision" if entry == "goal_roadmap_confirm" else None),
            f"Confirmation policy drift for {case_id}",
        )
        require(
            type(row["max_provider_posts"]) is int and 1 <= row["max_provider_posts"] <= 5,
            f"Post bound drift for {case_id}",
        )
    require(consumed_assets == set(assets), "Unused source material")

    require(
        plan["frozen_inputs"] == inventory(matrix, round4),
        "Frozen material, request or fixture drift",
    )
    validate_material_boundaries(assets, round4)
    isolation, wire = plan["case_isolation"], plan["wire_policy"]
    require(
        isolation["runtime_home"] == "new_isolated_home_per_case"
        and isolation["allow_real_learner_or_course_data"] is False
        and isolation["allow_other_external_egress"] is False,
        "Case isolation drift",
    )
    require(
        wire["send_local_review_checks"] is False
        and wire["send_archived_or_other_case_material"] is False
        and wire["send_private_paths_user_ids_or_credentials_in_body"] is False
        and wire["course_original_delivery"] == "current_case_bounded_original_passages_only"
        and wire["goal_course_original_delivery"] == "none"
        and wire["learner_write_method"] == "explicit_current_revision_confirmation_only",
        "Wire policy drift",
    )
    budget = plan["budget_proposal"]
    posts = sum(row["max_provider_posts"] for row in cases)
    require(
        posts == budget["max_posts_per_model"] and budget["max_concurrent_posts"] == 1,
        "Request allocation drift",
    )
    require(budget["max_total_cny_including_approved_reruns"] == 20, "Proposed cost cap drift")
    require(
        budget["automatic_retries"] == budget["automatic_provider_fallbacks"] == 0,
        "Unexpected fallback",
    )
    models = plan["model_candidates"]
    require(
        len(models) == 3
        and {row["role"] for row in models}
        == {"primary_cloud", "backup_cloud", "experimental_local"},
        "Model slot drift",
    )
    require(
        all(row["approved"] is False for row in models), "A local fixture cannot approve a model"
    )
    require(
        budget["max_posts_across_slots"] == posts * len(models), "Total request allocation drift"
    )
    for direction in ("input", "output"):
        require(
            budget["per_model_planned_tokens"][direction]
            == posts * budget["planning_tokens_per_post"][direction]
            and budget["per_model_proposed_token_ceiling"][direction]
            == posts * budget["proposed_token_ceiling_per_post"][direction],
            f"Token arithmetic drift ({direction})",
        )
    print(
        f"Validated {len(cases)} Beta cases, {len(assets)} authored material versions and {posts} planned request slots per model."
    )
    print(f"cases.json sha256={plan['frozen_inputs']['cases_sha256']}")
    print(f"execution.json sha256={digest(plan_raw)}")
