"""Verify fixture integrity and preregistered coverage without any network/model calls."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def validate():
    import fitz

    frozen = ROOT / "evidence" / "preregistered-set-sha256.json"
    if frozen.exists():
        for name, expected_hash in json.loads(frozen.read_text()).items():
            assert Path(name).name == name, "Invalid frozen annotation path"
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected_hash, (
                f"Preregistered annotation changed: {name}"
            )
    manifest = json.loads((ROOT / "manifest.json").read_text())
    flows = json.loads((ROOT / "flows.json").read_text())
    cards = json.loads((ROOT / "scenarios.json").read_text())
    grades = json.loads((ROOT / "grading-samples.json").read_text())
    checked = []
    for item in manifest["materials"]:
        path = ROOT / item["path"]
        raw = path.read_bytes()
        assert path.resolve().is_relative_to((ROOT / "materials").resolve())
        assert hashlib.sha256(raw).hexdigest() == item["sha256"], item["path"]
        assert len(raw) == item["bytes"] and item["synthetic"] is True
        if item["kind"] == "text_pdf":
            with fitz.open(path) as doc:
                assert len(doc) == 2
                for number, anchors in item["anchors_by_page"].items():
                    text = doc[int(number) - 1].get_text()
                    assert all(anchor in text for anchor in anchors), item["path"]
                    assert any("\u4e00" <= c <= "\u9fff" for c in text), item["path"]
        if item["kind"] == "image_only_pdf":
            with fitz.open(path) as doc:
                assert all(not page.get_text().strip() for page in doc)
        checked.append(item["id"])
    ids = set(checked)
    assert len(ids) == len(checked) == 14
    assert len(flows) == 6 and len(cards) == 24 and len(grades) == 12
    assert Counter(f["discipline"] for f in flows) == dict(law=2, stem=2, humanities=2)
    assert Counter(c["discipline"] for c in cards) == dict(law=8, stem=8, humanities=8)
    assert Counter(g["expected_result"] for g in grades) == dict(correct=6, incorrect=3, partial=3)
    assert len({s["id"] for s in grades}) == 12
    for flow in flows:
        assert flow["primary_material"] in ids
        assert len(flow["followup_prompts"]) >= 4
        assert flow["status"] == "not_run" and flow["real_api_calls"] == 0
    for card in cards:
        assert set(card["selected_material_ids"]).issubset(ids)
        assert card["retrieval_k"] == 8 and card["conclusion"] == "not_run"
    grade_ids = {g["id"] for g in grades}
    assigned = [g for f in flows for g in f["grading_sample_ids"]]
    assert set(assigned) == grade_ids and len(assigned) == 12
    result = {
        "fixture_schema": "g2-fixtures/1",
        "materials_checked": 14,
        "text_pdfs_checked": 3,
        "image_only_pdf_checked": 1,
        "flows_prepared": 6,
        "scenarios_prepared": 24,
        "grading_samples_prepared": 12,
        "grading_distribution": dict(Counter(g["expected_result"] for g in grades)),
        "retrieval_eligible_scenarios": sum(c["retrieval_denominator_eligible"] for c in cards),
        "network_calls": 0,
        "real_model_calls": 0,
        "result": "pass_fixture_integrity_only",
        "not_proven": [
            "teaching quality",
            "semantic grading quality",
            "retrieval hit rate",
            "real resource observation",
            "G2 adoption",
        ],
    }
    (ROOT / "evidence" / "fixture-validation.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    validate()
