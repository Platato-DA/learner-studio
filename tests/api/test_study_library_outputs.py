"""资料库测验与思维导图 — quizzes and mind maps on the dialogue's contract.

Same evidence story as the chat suite: generation runs over the resolved
scope, the model only ever sees evidence rows this call issued, and every
citation it names is re-opened through ``locate_source`` before it is
persisted — and again on every read. Only the model call is doubled; the
stub answers JSON naming the ``[evN]`` markers the prompt actually carried.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from deeptutor.services import study_outputs
from tests.api import test_study_library
from tests.api.test_study_library import (
    _admin,
    _as,
    _build_app,
    _import,
    _import_pdf,
    _seed_qa_course,
)

# Re-exported fixture — the shared isolation lands here under its own name.
isolated = test_study_library.isolated


@pytest.fixture
def outputs_model(monkeypatch):
    """A scripted generation model — ``quiz``/``tree`` pin the exact JSON the
    model returns; unset, it answers one verified item per marker it was
    actually shown. ``calls`` records prompts for auditing the evidence the
    model was handed."""

    state = {"calls": [], "quiz": None, "tree": None}

    async def _complete(**kwargs):
        prompt = str(kwargs.get("prompt") or "")
        system = str(kwargs.get("system_prompt") or "")
        state["calls"].append(prompt)
        markers = [int(n) for n in re.findall(r"\[ev(\d+)\]", prompt)]
        if "出题助手" in system or "short quizzes" in system:
            quiz = state["quiz"]
            if callable(quiz):
                return json.dumps(quiz(markers), ensure_ascii=False)
            if quiz is not None:
                return json.dumps(quiz, ensure_ascii=False)
            ev = markers[0] if markers else 1
            return json.dumps(
                {
                    "items": [
                        {
                            "kind": "choice",
                            "prompt": "该证据支持哪个结论？",
                            "options": ["结论甲", "结论乙"],
                            "answer": "结论甲",
                            "explanation": "题干即证据原句。",
                            "ev": ev,
                        }
                    ]
                },
                ensure_ascii=False,
            )
        if "思维导图" in system or "mind map" in system:
            tree = state["tree"]
            return json.dumps(tree(markers) if callable(tree) else tree or {}, ensure_ascii=False)
        return json.dumps({})

    monkeypatch.setattr(
        study_outputs,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="stub-outputs"), None),
    )
    monkeypatch.setattr(study_outputs, "reset_llm_selection", lambda _token: None)
    monkeypatch.setattr(study_outputs, "complete", _complete)
    return state


def _three_item_quiz(markers):
    """One gradable choice item, one wrong-able true/false and one free item
    needing review — each citing evidence the prompt actually issued."""
    ev = markers[0] if markers else 1
    last = markers[-1] if markers else ev
    return {
        "items": [
            {
                "kind": "choice",
                "prompt": "题干一？",
                "options": ["正确项", "干扰项"],
                "answer": "正确项",
                "explanation": "解析一",
                "ev": ev,
            },
            {
                "kind": "truefalse",
                "prompt": "题干二为真？",
                "answer": "true",
                "explanation": "解析二",
                "ev": last,
            },
            {
                "kind": "free",
                "prompt": "开放题干三？",
                "answer": "参考答案",
                "explanation": "解析三",
                "ev": ev,
            },
        ]
    }


def _simple_tree(markers):
    ev = markers[0] if markers else 1
    last = markers[-1] if markers else ev
    return {
        "title": "检索课",
        "children": [
            {
                "title": "二分查找",
                "children": [{"title": "有序前提", "ev": ev}],
            },
            {"title": "平均数", "ev": last},
        ],
    }


# ── Quiz generation and citation verification ────────────────────────────


@pytest.mark.asyncio
async def test_quiz_generates_verified_items_and_persists(isolated, outputs_model):
    """A generated quiz only keeps items whose ``ev`` re-opens under the
    current version — the forged id is dropped, the kept cards carry the
    same identity the locate endpoint re-opens."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = lambda markers: {
        "items": [
            {
                "kind": "choice",
                "prompt": "二分查找要求数组处于什么状态？",
                "options": ["有序", "无序"],
                "answer": "有序",
                "explanation": "证据首句即要求 sorted。",
                "ev": markers[0] if markers else 1,
            },
            {
                "kind": "numeric",
                "prompt": "12、16、20 的平均数？",
                "answer": "16",
                "explanation": "48/3。",
                "ev": markers[-1] if markers else 1,
            },
            {  # A citation this call never issued cannot ship.
                "kind": "short",
                "prompt": "伪造出处题？",
                "answer": "x",
                "explanation": "",
                "ev": 999,
            },
        ]
    }

    with TestClient(_build_app(admin)) as client:
        created = client.post(f"/api/study-libraries/{library_id}/quizzes", json={})
        assert created.status_code == 200, created.text
        quiz = created.json()
        assert quiz["status"] == "ready"
        assert quiz["dropped"] == 1
        assert len(quiz["items"]) == 2
        for item in quiz["items"]:
            card = item["citation"]
            assert card["source_key"].startswith("course_material:")
            assert card["material_id"] in {deck.id, stats.id}
            assert card["version"] and card["point_id"]
            located = client.get(
                f"/api/study-libraries/{library_id}/locate",
                params={
                    "source": card["source_key"],
                    "point_id": card["point_id"],
                    "material_id": card["material_id"],
                    "version": card["version"],
                },
            )
            assert located.json()["status"] == "ok"

        # Reopen reports each stored citation's live state.
        reread = client.get(f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}").json()
        assert all(item["citation_status"] == "ok" for item in reread["items"])
        rows = client.get(f"/api/study-libraries/{library_id}/quizzes").json()
        assert [row["id"] for row in rows["quizzes"]] == [quiz["id"]]


@pytest.mark.asyncio
async def test_quiz_with_no_verified_item_persists_nothing(isolated, outputs_model):
    """All-forged or all-unsourced items fail visibly — the caller retries
    and the library never lists a broken artifact."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = {
        "items": [
            {"kind": "short", "prompt": "q", "answer": "a", "ev": 999},
            {"kind": "short", "prompt": "q2", "answer": "a", "ev": "nope"},
        ]
    }

    with TestClient(_build_app(admin)) as client:
        created = client.post(f"/api/study-libraries/{library_id}/quizzes", json={})
        body = created.json()
        assert body["status"] == "unverified_output" and body["dropped"] == 2
        assert client.get(f"/api/study-libraries/{library_id}/quizzes").json()["quizzes"] == []


@pytest.mark.asyncio
async def test_quiz_empty_scope_and_model_failure_states(isolated, outputs_model):
    """No usable evidence is ``no_evidence`` without a model call; a model
    that answers nothing parseable is ``generation_failed`` and persists
    nothing either — both retryable, neither overwrites anything."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with TestClient(_build_app(admin)) as client:
        empty = client.post(
            f"/api/study-libraries/{library_id}/quizzes",
            json={"select": [{"key": "course_material:not_here"}]},
        ).json()
        assert empty["status"] == "no_evidence"
        assert outputs_model["calls"] == []

        async def broken(**_kwargs):
            return "not json at all"

        import deeptutor.services.study_outputs as outputs_module

        original = outputs_module.complete
        outputs_module.complete = broken
        try:
            failed = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        finally:
            outputs_module.complete = original
        assert failed["status"] == "generation_failed"
        assert client.get(f"/api/study-libraries/{library_id}/quizzes").json()["quizzes"] == []


@pytest.mark.asyncio
async def test_quiz_select_narrows_generation_scope(isolated, outputs_model):
    """An explicit ``select`` deselects sources for this generation — the
    prompt only carries evidence the selection admitted, and the stored
    scope echoes what was used and what was left out."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(
            f"/api/study-libraries/{library_id}/quizzes",
            json={"select": [f"course_material:{stats.id}"]},
        ).json()
        assert quiz["status"] == "ready"
        assert quiz["scope"]["selection"] == "explicit"
        assert [row["key"] for row in quiz["scope"]["included"]] == [f"course_material:{stats.id}"]
        assert any(
            row.get("key") == f"course_material:{deck.id}" for row in quiz["scope"]["excluded"]
        )
        assert all(item["citation"]["material_id"] == stats.id for item in quiz["items"])
        prompt = outputs_model["calls"][0]
        assert "16.0" in prompt and "sorted" not in prompt


# ── Attempts, review and redo-wrong-only ──────────────────────────────────


@pytest.mark.asyncio
async def test_attempt_grade_review_and_redo_wrong_only(isolated, outputs_model):
    """One correct, one incorrect and one reviewable answer; the human
    verdict sits beside the recorded auto-verdict; a redo only accepts the
    items still wrong or unreviewed — the original attempt stays intact."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        assert [item["item_id"] for item in quiz["items"]] == ["it_1", "it_2", "it_3"]

        attempt = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_1": "正确项", "it_2": "false", "it_3": "开放作答"}},
        ).json()
        assert attempt["summary"] == {"correct": 1, "incorrect": 1, "needs_review": 1, "total": 3}
        verdicts = {row["item_id"]: row["verdict"] for row in attempt["answers"]}
        assert verdicts == {"it_1": "correct", "it_2": "incorrect", "it_3": "needs_review"}

        reviewed = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}"
            f"/attempts/{attempt['id']}/review",
            json={"item_id": "it_3", "verdict": "correct"},
        ).json()
        row3 = next(r for r in reviewed["answers"] if r["item_id"] == "it_3")
        assert row3["verdict"] == "needs_review"  # the recorded auto-verdict
        assert row3["review"]["verdict"] == "correct"  # the human verdict beside it

        # Only it_2 is still open — it_3 was reviewed correct.
        rejected = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_1": "正确项"}, "redo_of": attempt["id"]},
        )
        assert rejected.status_code == 409
        rejected = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_3": "重答"}, "redo_of": attempt["id"]},
        )
        assert rejected.status_code == 409

        redo = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_2": "true"}, "redo_of": attempt["id"]},
        ).json()
        assert redo["redo_of"] == attempt["id"]
        assert redo["summary"] == {"correct": 1, "incorrect": 0, "needs_review": 0, "total": 1}
        assert redo["answers"][0]["verdict"] == "correct"

        # The original attempt is untouched and both attempts read back.
        attempts = client.get(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts"
        ).json()["attempts"]
        assert [a["id"] for a in attempts] == [attempt["id"], redo["id"]]
        assert len(attempts[0]["answers"]) == 3
        kept3 = next(r for r in attempts[0]["answers"] if r["item_id"] == "it_3")
        assert kept3["review"]["verdict"] == "correct"

        # Everything redone → nothing left to redo.
        nothing = client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_2": "true"}, "redo_of": redo["id"]},
        )
        assert nothing.status_code == 409


# ── Citation states on reopen ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_withdrawn_and_reversioned_sources_report_live_state(isolated, outputs_model):
    """Detach the cited source → ``missing``; replace the original under the
    same material id → ``stale``. The stored card never silently re-points."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz
    outputs_model["tree"] = _simple_tree

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()

        with _as(admin):
            from deeptutor.services.course_materials import (
                get_course_material_service,
            )

            # Replace the stats original — same material id, new version.
            changed = test_study_library._FIXTURES / "统计学-示例课件.pdf"
            get_course_material_service().replace_original(
                course.id,
                stats.id,
                filename="统计学-示例课件.pdf",
                data=changed.read_bytes() + b"% a new edition",
                background=False,
            )

        reread = client.get(f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}").json()
        states = {
            item["citation"]["material_id"]: item["citation_status"] for item in reread["items"]
        }
        assert states[stats.id] == "stale"
        assert states[deck.id] == "ok"

    # Withdraw the cited source from a second library — its card reports
    # missing where the stored quiz read-back still names it.
    with _as(admin):
        from deeptutor.services.study_library import (
            attach_library_source,
            create_library,
            detach_library_source,
        )

        topic = await create_library(name="撤下来源主题")
        library_b = topic["library_id"]
        attached = await attach_library_source(library_b, material_id=deck.id, course_id=course.id)
        link_id = attached["binding"]["link_id"]

    with TestClient(_build_app(admin)) as client:
        quiz_b = client.post(f"/api/study-libraries/{library_b}/quizzes", json={}).json()
        assert quiz_b["status"] == "ready"
        with _as(admin):
            await detach_library_source(library_b, link_id)
        reread = client.get(f"/api/study-libraries/{library_b}/quizzes/{quiz_b['id']}").json()
        assert all(item["citation_status"] == "missing" for item in reread["items"])


# ── Contrast library ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_two_libraries_each_quiz_from_own_sources(isolated, outputs_model):
    """Same source name, different content, second library — each quiz cites
    only its own library's material, and the prompts carried disjoint
    evidence sets."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_a = f"course:{course.id}"

    with _as(admin):
        from deeptutor.services.courses import get_course_service
        from deeptutor.services.study_library import (
            attach_library_source,
            create_library,
        )

        other = get_course_service().create(name="对照课")
        opposite = _import_pdf(admin, other.id, "deck.pdf", "二分查找不要求数组有序。")
        topic = await create_library(name="对照主题")
        library_b = topic["library_id"]
        await attach_library_source(library_b, material_id=opposite.id, course_id=other.id)

    with TestClient(_build_app(admin)) as client:
        quiz_a = client.post(f"/api/study-libraries/{library_a}/quizzes", json={}).json()
        quiz_b = client.post(f"/api/study-libraries/{library_b}/quizzes", json={}).json()
        assert quiz_a["status"] == quiz_b["status"] == "ready"
        materials_a = {i["citation"]["material_id"] for i in quiz_a["items"]}
        materials_b = {i["citation"]["material_id"] for i in quiz_b["items"]}
        assert materials_a != materials_b
        assert materials_b == {opposite.id}
        # The topic library lists its own quiz, not the course library's.
        assert [
            r["id"]
            for r in client.get(f"/api/study-libraries/{library_b}/quizzes").json()["quizzes"]
        ] == [quiz_b["id"]]
        # Library B's prompt never saw library A's evidence.
        prompt_b = outputs_model["calls"][-1]
        assert "不要求" in prompt_b and "16.0" not in prompt_b

        # A quiz from one library is not readable through the other.
        assert (
            client.get(f"/api/study-libraries/{library_b}/quizzes/{quiz_a['id']}").status_code
            == 404
        )


# ── Mind map ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_mindmap_tree_citations_and_conversation_entry(isolated, outputs_model):
    """A generated tree keeps only nodes whose ev re-opens; leaves without a
    verified citation stay honestly uncited; every node carries the question
    that takes its topic back into this library's conversation."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["tree"] = lambda markers: {
        "title": "检索课",
        "children": [
            {
                "title": "二分查找",
                "children": [
                    {"title": "有序前提", "ev": markers[0] if markers else 1},
                    {"title": "凭空节点", "ev": 999},
                ],
            },
            {"title": "平均数", "ev": markers[-1] if markers else 1},
        ],
    }

    with TestClient(_build_app(admin)) as client:
        created = client.post(f"/api/study-libraries/{library_id}/mindmaps", json={}).json()
        assert created["status"] == "ready"
        tree = created["tree"]
        assert tree["title"] == "检索课"
        binary = tree["children"][0]
        assert binary["title"] == "二分查找" and "citation" not in binary
        leaf = binary["children"][0]
        assert leaf["title"] == "有序前提"
        assert leaf["citation"]["material_id"] in {deck.id, stats.id}
        # The forged ev was stripped — the node survives uncited.
        ghost = binary["children"][1]
        assert ghost["title"] == "凭空节点" and "citation" not in ghost
        # Every node carries its conversation-entry question.
        assert leaf["question"] == "有序前提"

        reread = client.get(f"/api/study-libraries/{library_id}/mindmaps/{created['id']}").json()
        nodes = {
            node["title"]: node
            for node in (reread["tree"]["children"][0]["children"] + reread["tree"]["children"][1:])
        }
        assert nodes["有序前提"]["citation_status"] == "ok"
        assert "citation_status" not in nodes["凭空节点"]
        assert [
            row["id"]
            for row in client.get(f"/api/study-libraries/{library_id}/mindmaps").json()["mindmaps"]
        ] == [created["id"]]


@pytest.mark.asyncio
async def test_mindmap_unverified_tree_persists_nothing(isolated, outputs_model):
    """A tree where no leaf cites anything verifiable is a failed
    generation — nothing is written, the caller retries."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["tree"] = {"title": "空", "children": [{"title": "x", "ev": 999}]}

    with TestClient(_build_app(admin)) as client:
        body = client.post(f"/api/study-libraries/{library_id}/mindmaps", json={}).json()
        assert body["status"] == "unverified_output"
        assert client.get(f"/api/study-libraries/{library_id}/mindmaps").json()["mindmaps"] == []


# ── Backup roundtrip ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_outputs_export_in_package_and_validate(isolated, outputs_model):
    """Quizzes, attempts and mind maps are members of the same workspace
    package — validate re-reads them and the manifest counts match the
    records on disk."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz
    outputs_model["tree"] = _simple_tree

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        client.post(
            f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts",
            json={"answers": {"it_1": "正确项"}},
        )
        client.post(f"/api/study-libraries/{library_id}/mindmaps", json={})

    with _as(admin):
        from pathlib import Path
        import tempfile

        from deeptutor.services.study_backup.service import (
            get_study_backup_service,
            validate_package,
        )

        service = get_study_backup_service()
        raw = service.export()
        with tempfile.TemporaryDirectory() as scratch:
            manifest, files = validate_package(raw, Path(scratch))
        output_names = [name for name in files if name.startswith("study-libraries/outputs/")]
        assert len(output_names) == 3  # quiz + attempt + mindmap
        counts = manifest["counts"]
        assert counts["study_outputs"] == 3
        assert counts["quiz_items"] == 3
        assert counts["quiz_attempts"] == 1
        assert counts["mindmap_nodes"] == 4  # root + branch + 2 leaves


# ── fix batch: idempotent attempts, point narrowing, web/notebook sources ──


@pytest.mark.asyncio
async def test_attempt_id_replays_and_conflicts(isolated, outputs_model):
    """The stable client id fixes one submission: same id + same content
    reads back the recorded attempt once; same id + different content is a
    conflict; a new id is a new attempt."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        path = f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts"
        body = {"attempt_id": "client-attempt-1", "answers": {"it_1": "正确项"}}
        committed = client.post(path, json=body)
        retry = client.post(path, json=body)
        assert committed.status_code == retry.status_code == 200
        assert committed.json()["id"] == retry.json()["id"]
        assert retry.json()["replayed"] is True
        history = client.get(path).json()["attempts"]
        assert [row["id"] for row in history] == [committed.json()["id"]]

        conflict = client.post(
            path, json={"attempt_id": "client-attempt-1", "answers": {"it_1": "干扰项"}}
        )
        assert conflict.status_code == 409
        newer = client.post(
            path, json={"attempt_id": "client-attempt-2", "answers": {"it_1": "正确项"}}
        )
        assert newer.status_code == 200
        assert newer.json()["id"] != committed.json()["id"]
        assert len(client.get(path).json()["attempts"]) == 2


@pytest.mark.asyncio
async def test_point_id_narrows_quiz_scope(isolated, outputs_model):
    """A select row with ``point_id`` generates over just that knowledge
    point — the model only ever sees it; a missing or unusable point is a
    named boundary, never a silent whole-material fallback."""
    admin = _admin()
    course, deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    points = [p for p in deck.knowledge_points if p.status != "stale" and p.evidence]
    chosen = next(
        p for p in points if any("The array must be sorted" in e.quote for e in p.evidence)
    )

    with TestClient(_build_app(admin)) as client:
        result = client.post(
            f"/api/study-libraries/{library_id}/quizzes",
            json={
                "select": [{"key": f"course_material:{deck.id}", "point_id": chosen.id}],
                "count": 1,
            },
        ).json()
        assert result["status"] == "ready"
        prompt = outputs_model["calls"][-1]
        assert prompt.count("[ev") == 1
        assert "The array must be sorted" in prompt
        assert "random access" not in prompt
        assert [i["citation"]["point_id"] for i in result["items"]] == [chosen.id]

        boundary = client.post(
            f"/api/study-libraries/{library_id}/quizzes",
            json={"select": [{"key": f"course_material:{deck.id}", "point_id": "kp_ghost"}]},
        ).json()
        assert boundary["status"] == "no_evidence"
        assert any(row.get("reason") == "point_not_found" for row in boundary["skipped"])


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["quizzes", "mindmaps"])
async def test_saved_web_link_generates_outputs(isolated, outputs_model, monkeypatch, kind):
    """A saved page read to ``ready`` is evidence like any qa source —
    generation cites its stored chunks at the stored body version, and the
    citation re-opens through the shared locate contract."""
    actor = _admin()
    url = "https://example.org/library-example"
    body = (
        "Fourier transforms decompose a signal into frequencies. The FFT computes those components."
    )
    test_study_library._stub_fetch(
        monkeypatch,
        {url: type("O", (), {"ok": True, "markdown": body, "url": url, "title": "FFT note"})()},
    )
    outputs_model["tree"] = _simple_tree

    with TestClient(_build_app(actor)) as client:
        library = client.post("/api/study-libraries", json={"name": "信号专题"}).json()[
            "library_id"
        ]
        prefix = f"/api/study-libraries/{library}"
        link = client.post(f"{prefix}/links", json={"url": url}).json()["link"]
        read = client.post(f"{prefix}/links/{link['id']}/read")
        assert read.status_code == 200 and read.json()["link"]["status"] == "ready"
        source = next(
            row
            for row in client.get(prefix).json()["sources"]
            if row["key"] == f"web_link:{link['id']}"
        )
        check = client.post(f"{prefix}/{kind}", json={"select": [source["key"]]}).json()
        assert check["status"] == "ready", check
        assert any("Fourier" in prompt for prompt in outputs_model["calls"])
        parts = check["items"] if kind == "quizzes" else list(_walk_nodes(check["tree"]))
        cited = [p["citation"] for p in parts if p.get("citation")]
        assert cited
        for card in cited:
            assert card["source_key"] == source["key"]
            assert card["version"] == source["ref"]["version"]
            located = client.get(
                f"{prefix}/locate",
                params={
                    "source": card["source_key"],
                    "point_id": card.get("point_id") or "",
                    "version": card.get("version") or "",
                },
            ).json()
            assert located["status"] == "ok"


def _walk_nodes(node):
    yield node
    for child in node.get("children") or []:
        yield from _walk_nodes(child)


@pytest.mark.asyncio
async def test_unverifiable_map_leaf_is_not_actionable(isolated, outputs_model):
    """A leaf whose ev fails verification keeps its title in the tree but
    carries no ``question`` — it cannot be sent back into the conversation
    as if it were a supported topic; a parent backed by cited children
    stays askable."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["tree"] = {
        "title": "检索课",
        "children": [
            {"title": "二分查找", "children": [{"title": "有序前提", "ev": 1}]},
            {"title": "本课程规定每题测量 73 次", "ev": 999},
        ],
    }

    with TestClient(_build_app(admin)) as client:
        created = client.post(f"/api/study-libraries/{library_id}/mindmaps", json={}).json()
        assert created["status"] == "ready" and created["dropped"] == 1
        saved = client.get(f"/api/study-libraries/{library_id}/mindmaps/{created['id']}").json()
        nodes = {n["title"]: n for n in _walk_nodes(saved["tree"])}
        assert "question" not in nodes["本课程规定每题测量 73 次"]
        assert nodes["二分查找"]["question"] == "二分查找"  # backed by the cited child
        assert nodes["有序前提"]["question"] == "有序前提"


@pytest.mark.asyncio
async def test_requested_count_is_a_hard_cap(isolated, outputs_model):
    """The stored quiz never exceeds the requested size — extra model items
    are dropped like invalid ones."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with TestClient(_build_app(admin)) as client:
        result = client.post(f"/api/study-libraries/{library_id}/quizzes", json={"count": 1}).json()
        assert result["status"] == "ready"
        assert len(result["items"]) == 1


@pytest.mark.asyncio
async def test_redo_accepts_only_effectively_wrong_items(isolated, outputs_model):
    """``needs_review`` is not wrong — an unreviewed open answer stays in
    the original attempt and a redo naming it conflicts; only auto-graded
    or human-confirmed incorrect items enter the redo set, and the attempt
    receipt names them."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with TestClient(_build_app(admin)) as client:
        quiz = client.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        path = f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts"
        original = client.post(path, json={"answers": {"it_2": "false", "it_3": "开放作答"}}).json()
        assert original["summary"] == {"correct": 0, "incorrect": 1, "needs_review": 1, "total": 2}
        assert original["redo_items"] == ["it_2"]

        pending = client.post(path, json={"redo_of": original["id"], "answers": {"it_3": "重答"}})
        assert pending.status_code == 409
        assert client.get(path).json()["attempts"] == [original]

        wrong = client.post(path, json={"redo_of": original["id"], "answers": {"it_2": "true"}})
        assert wrong.status_code == 200
        assert wrong.json()["summary"]["correct"] == 1


# ── Concurrency and point ownership ──────────────────────────────────────


@pytest.mark.asyncio
async def test_same_attempt_id_from_two_clients_records_once(isolated, outputs_model, monkeypatch):
    """Two clients retrying one ``attempt_id`` — the recheck, grading and
    write run under the shared study-data lock, so the second submission
    replays the recorded attempt instead of double-writing."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import sleep

    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with (
        TestClient(_build_app(admin)) as first,
        TestClient(_build_app(admin)) as second,
    ):
        quiz = first.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        attempts = f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts"
        real_docs = study_outputs._docs

        def slow_docs(workspace, pattern):
            docs = real_docs(workspace, pattern)
            if pattern is study_outputs.ATTEMPT_ID:
                sleep(0.2)
            return docs

        start = Barrier(2, timeout=5)
        payload = {
            "attempt_id": "shared-client-id",
            "answers": {"it_1": "正确项"},
        }

        def send(client):
            start.wait()
            return client.post(attempts, json=payload)

        with monkeypatch.context() as delay:
            delay.setattr(study_outputs, "_docs", slow_docs)
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = [
                    future.result(timeout=10)
                    for future in (
                        pool.submit(send, first),
                        pool.submit(send, second),
                    )
                ]

        assert [r.status_code for r in responses] == [200, 200]
        ids = {r.json()["id"] for r in responses}
        history = first.get(attempts).json()["attempts"]
        assert len(ids) == 1 and [row["id"] for row in history] == list(ids)


@pytest.mark.asyncio
async def test_two_reviews_on_one_attempt_both_persist(isolated, outputs_model, monkeypatch):
    """A review is a read-modify-write under the same lock — two reviewers
    landing on different items of one attempt keep both verdicts, the
    effective states and the redo set."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import sleep

    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    outputs_model["quiz"] = _three_item_quiz

    with (
        TestClient(_build_app(admin)) as first,
        TestClient(_build_app(admin)) as second,
    ):
        quiz = first.post(f"/api/study-libraries/{library_id}/quizzes", json={}).json()
        attempts = f"/api/study-libraries/{library_id}/quizzes/{quiz['id']}/attempts"
        original = first.post(attempts, json={"answers": {"it_2": "", "it_3": "待复核"}}).json()
        real_get = study_outputs._get_doc

        def slow_get(workspace, doc_id, pattern):
            doc = real_get(workspace, doc_id, pattern)
            if doc_id == original["id"]:
                sleep(0.2)
            return doc

        start = Barrier(2, timeout=5)

        def send(client, item_id, verdict):
            start.wait()
            return client.post(
                f"{attempts}/{original['id']}/review",
                json={"item_id": item_id, "verdict": verdict},
            )

        with monkeypatch.context() as delay:
            delay.setattr(study_outputs, "_get_doc", slow_get)
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = [
                    future.result(timeout=10)
                    for future in (
                        pool.submit(send, first, "it_2", "correct"),
                        pool.submit(send, second, "it_3", "incorrect"),
                    )
                ]

        assert [r.status_code for r in responses] == [200, 200]
        reopened = first.get(attempts).json()["attempts"][0]
        reviews = {
            row["item_id"]: (row.get("review") or {}).get("verdict") for row in reopened["answers"]
        }
        assert reviews == {"it_2": "correct", "it_3": "incorrect"}
        assert reopened["states"] == {
            "correct": 1,
            "incorrect": 1,
            "needs_review": 0,
        }
        assert reopened["redo_items"] == ["it_3"]


@pytest.mark.asyncio
async def test_point_filter_stays_with_each_course_qualified_ref(
    isolated, outputs_model, monkeypatch
):
    """Two courses holding originals that share one material id — as after
    independent restores — keep their selected points apart: a ``ref``
    carrying ``course_id`` narrows to that owner's copy, so the model is
    handed one picked point per source, not the union spread on both."""
    import uuid as uuid_module

    from deeptutor.services.course_materials import service as material_service
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    identical = (test_study_library._FIXTURES / "deck.pptx").read_bytes()
    with _as(admin):
        registry = get_course_service()
        owner_a = registry.create(name="算法 A")
        owner_b = registry.create(name="算法 B")
        source_a = _import(admin, owner_a.id, "讲义-A.pptx", identical)
        shared = iter([uuid_module.UUID(hex=source_a.id.removeprefix("cm_") + "0" * 20)])
        with monkeypatch.context() as same_id:
            same_id.setattr(
                material_service,
                "uuid",
                SimpleNamespace(uuid4=lambda: next(shared, uuid_module.uuid4())),
            )
            source_b = _import(admin, owner_b.id, "讲义-B.pptx", identical)
    assert source_a.id == source_b.id

    with TestClient(_build_app(admin)) as client:
        library = client.post("/api/study-libraries", json={"name": "两课"})
        assert library.status_code == 200
        path = f"/api/study-libraries/{library.json()['library_id']}"
        for material in (source_a, source_b):
            attached = client.post(
                f"{path}/sources",
                json={
                    "material_id": material.id,
                    "course_id": material.course_id,
                },
            )
            assert attached.status_code == 200
        rows = {row["ref"]["course_id"]: row for row in client.get(path).json()["sources"]}
        point_a = source_a.knowledge_points[0]
        point_b = next(point for point in source_b.knowledge_points if point.title != point_a.title)
        response = client.post(
            f"{path}/quizzes",
            json={
                "select": [
                    {"ref": rows[owner_a.id]["ref"], "point_id": point_a.id},
                    {"ref": rows[owner_b.id]["ref"], "point_id": point_b.id},
                ],
                "count": 2,
            },
        )
        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        prompts = re.findall(r"^\[ev\d+\].*$", outputs_model["calls"][-1], re.MULTILINE)
        assert len(prompts) == 2
        assert sum(point_a.title in line for line in prompts) == 1
        assert sum(point_b.title in line for line in prompts) == 1
