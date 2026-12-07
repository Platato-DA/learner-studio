# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Task board persistence, validation and authenticated workspace isolation."""

from concurrent.futures import ThreadPoolExecutor

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from deeptutor.api.routers import auth, task_board
from deeptutor.services.auth import TokenPayload
from deeptutor.services.task_board import (
    CanvasPos,
    CreateCard,
    LinkStatus,
    LinkTasks,
    StatusColors,
    TaskBoard,
    TaskBoardStore,
    UpdateCard,
    get_task_board_store,
)
from deeptutor.services.workspace import get_content_workspace_service
from deeptutor.services.workspace.activity import WorkspaceActivityMiddleware
from deeptutor.services.workspace.context import workspace_context


@pytest.fixture
def client(mu_isolated_root, monkeypatch):
    """Use real auth/scope dependencies, with fixture identities and isolated disk."""
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setattr(
        auth,
        "decode_token",
        lambda token: (
            TokenPayload(username=token, role="user", user_id=token)
            if token in {"alice", "bob"}
            else None
        ),
    )
    app = FastAPI()
    app.add_middleware(WorkspaceActivityMiddleware)
    app.include_router(
        task_board.router,
        prefix="/api/task-board",
        dependencies=[Depends(auth.require_learning_surface)],
    )
    with TestClient(app) as result:
        yield result


def headers(user="alice"):
    return {"Authorization": f"Bearer {user}"}


def test_authentication_is_required_for_reads_and_writes(client):
    for authorization in ({}, headers("invalid")):
        assert client.get("/api/task-board", headers=authorization).status_code == 401
        assert (
            client.post("/api/task-board/cards", json={"title": "Review"}, headers=authorization)
        ).status_code == 401
        assert (
            client.patch("/api/task-board/cards/unknown", json={}, headers=authorization)
        ).status_code == 401


def test_learning_policy_allows_board_reads_and_writes_only_with_chat_surface(client, monkeypatch):
    from deeptutor.multi_user.grants import learner_grant, save_grant
    from deeptutor.multi_user.identity import save_user

    save_user("admin", "placeholder", role="admin")
    learner = save_user("alice", "placeholder", preset="learner")
    monkeypatch.setattr(
        auth,
        "decode_token",
        lambda token: (
            TokenPayload(username="alice", role="user", user_id=learner["id"])
            if token == "alice"
            else None
        ),
    )

    grant = learner_grant(learner["id"])
    save_grant(learner["id"], grant)

    assert client.get("/api/task-board", headers=headers()).status_code == 200
    created = client.post("/api/task-board/cards", json={"title": "Practice"}, headers=headers())
    assert created.status_code == 201
    card_id = created.json()["cards"][0]["id"]
    updated = client.patch(
        f"/api/task-board/cards/{card_id}", json={"status": "doing"}, headers=headers()
    )
    assert updated.status_code == 200
    assert updated.json()["cards"][0]["status"] == "doing"

    grant["learning_policy"]["allowed_surfaces"] = ["reading"]
    save_grant(learner["id"], grant)
    assert client.get("/api/task-board", headers=headers()).status_code == 403
    assert (
        client.post("/api/task-board/cards", json={"title": "Hidden"}, headers=headers())
    ).status_code == 403
    assert (
        client.patch(f"/api/task-board/cards/{card_id}", json={"status": "done"}, headers=headers())
    ).status_code == 403


def test_create_edit_move_archive_restore_and_reload(client):
    assert (
        client.get("/api/task-board", headers=headers()).json() == TaskBoard(cards=[]).model_dump()
    )
    response = client.post(
        "/api/task-board/cards", json={"title": "  Review derivatives  "}, headers=headers()
    )
    assert response.status_code == 201
    card = response.json()["cards"][0]
    assert card["title"] == "Review derivatives"
    assert card["status"] == "todo"
    url = f"/api/task-board/cards/{card['id']}"
    for changes in (
        {"note": "Try three examples", "title": "Practice derivatives"},
        {"status": "doing"},
        {"status": "done"},
        {"archived": True},
        {"archived": False},
    ):
        response = client.patch(url, json=changes, headers=headers())
        assert response.status_code == 200
        assert all(response.json()["cards"][0][key] == value for key, value in changes.items())
    saved = client.get("/api/task-board", headers=headers()).json()["cards"][0]
    assert saved["title"] == "Practice derivatives"
    assert saved["note"] == "Try three examples"
    assert saved["status"] == "done"
    assert not saved["archived"]
    assert saved["created_at"] == card["created_at"]
    assert saved["updated_at"] >= card["updated_at"]


def test_confirmation_requires_same_account_and_applies_once_under_concurrent_retries(
    client, as_user
):
    response = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Exam", "kind": "exam", "artifact": "Mine"},
    )
    card = response.json()["cards"][0]
    url = f"/api/task-board/cards/{card['id']}"
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        store.link_tasks("learning", LinkTasks(task_ids=[card["id"]]))
        arguments = {
            "expected_updated_at": card["updated_at"],
            "next_action": "Try a variant",
            "artifact_append": "Plan",
        }
        proposal = store.propose(card["id"], "", "learning", **arguments)
        assert store.propose(card["id"], "", "learning", **arguments) == proposal
        assert store.card(card["id"]).artifact == "Mine"

    listing = client.get(f"{url}/suggestions", headers=headers()).json()["items"]
    assert [row["id"] for row in listing] == [proposal.id]
    endpoint = f"{url}/suggestions/{proposal.id}/confirm"
    assert client.post(endpoint, headers=headers("bob")).status_code == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post(endpoint, headers=headers()), range(2)))
    assert [result.status_code for result in results] == [200, 200]
    assert sorted(result.json()["replayed"] for result in results) == [False, True]
    assert len({result.json()["suggestion"]["applied_updated_at"] for result in results}) == 1
    saved = results[0].json()["board"]["cards"][0]
    # Accepting a draft no longer pastes it over the live draft: it becomes the
    # baseline, and the card holds the student's copy with the proposal under it.
    assert saved["artifact"] == "Mine\n\nPlan" and saved["next_action"] == "Try a variant"
    assert saved["evidence_state"] == "unverified" and saved["status"] == "todo"
    applied = next(result for result in results if not result.json()["replayed"])
    staged = applied.json()["staged_draft"]
    assert staged == {"baseline_version": 2, "working_version": 3, "origin": "agent_baseline"}
    assert (
        next(result for result in results if result.json()["replayed"]).json()["staged_draft"]
        is None
    )
    versions = client.get(f"{url}/artifact-versions", headers=headers()).json()["items"]
    assert [(row["version"], row["origin"]) for row in versions] == [
        (3, "learner"),
        (2, "agent_baseline"),
        (1, "learner"),
    ]
    # The baseline is the whole copy the student starts from, not just the
    # appended suggestion: pre-existing prose is not an edit made after it.
    assert versions[1]["artifact"] == "Mine\n\nPlan"


def test_card_sources_and_confirmation_keep_authorized_original_version(client, as_user):
    import asyncio

    from deeptutor.knowledge.selected_source_library import publish_source_library
    from deeptutor.learning.selected_reading import read_selected_files
    from deeptutor.multi_user.knowledge_access import current_kb_manager
    from deeptutor.services.manual_study.models import SourceResolveRequest
    from deeptutor.services.manual_study.sources import check_sources, resolve_source
    from deeptutor.services.path_service import get_path_service
    from deeptutor.tools.learner_task import LearnerTaskTool

    def seed(workspace_id):
        with workspace_context(workspace_id):
            raw = get_path_service().get_knowledge_bases_root() / "originals" / "raw"
            raw.mkdir(parents=True)
            original = raw / "chapter.md"
            original.write_text("A synthetic chapter", encoding="utf-8")
            publish_source_library(current_kb_manager(), "originals")
            resolved = resolve_source(
                SourceResolveRequest(kb_ref="originals", document_key=original.name)
            )
            ref = resolved["source_ref"]
            text = read_selected_files(ref["kb_ref"], [original.name])["sources"][0]["ref"]
            return original, {**text, "origin_account": ref["origin_account"]}

    with as_user("alice"):
        workspaces = get_content_workspace_service()
        source_ws = workspaces.create_workspace("Originals")["workspace_id"]
        other_ws = workspaces.create_workspace("Other originals")["workspace_id"]
        original, source = seed(source_ws)
        _, unrelated = seed(other_ws)
        assert source["source_digest"] == unrelated["source_digest"]
    with as_user("bob"):
        seed("")
        assert not check_sources([source])["items"][0]["available"]

    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Use a real original", "workspace_id": source_ws},
    ).json()["cards"][0]
    url = f"/api/task-board/cards/{created['id']}"
    for bad_ref in (
        unrelated,
        {**source, "origin_account": "0" * 64},
        {**source, "text_digest": "0" * 64},
    ):
        denied = client.put(
            f"{url}/sources",
            headers=headers(),
            json={
                "sources": [bad_ref],
                "expected_updated_at": created["updated_at"],
            },
        )
        assert denied.status_code == 409
    assert client.get(f"{url}/sources", headers=headers("bob")).status_code == 404
    attached = client.put(
        f"{url}/sources",
        headers=headers(),
        json={
            "sources": [source],
            "expected_updated_at": created["updated_at"],
        },
    )
    assert attached.status_code == 200, attached.text
    saved = attached.json()["cards"][0]
    bound = client.get(f"{url}/sources", headers=headers()).json()["items"][0]
    assert bound["available"] and bound["source_ref"] == source
    assert f"source_digest={source['source_digest']}" in bound["url"]
    assert f"dt_workspace={source_ws}" in bound["url"]

    with as_user("alice"), workspace_context(source_ws):
        store = get_task_board_store(migrate_legacy=False)
        store.link_tasks("learning", LinkTasks(workspace_id=source_ws, task_ids=[saved["id"]]))
        suggestion = store.propose(
            saved["id"],
            source_ws,
            "learning",
            expected_updated_at=saved["updated_at"],
            next_action="Review the claim",
            artifact_append="Grounded draft",
        )

        def read(index):
            return asyncio.run(
                LearnerTaskTool().execute(
                    action="read_source",
                    source_index=index,
                    _learner_session_id="learning",
                )
            )

        result = read(0)
        assert result.success and "A synthetic chapter" in result.content
        assert not read(1).success
        original.write_text("An edited chapter", encoding="utf-8")
        assert not read(0).success
    stale = client.get(f"{url}/sources", headers=headers()).json()["items"][0]
    assert not stale["available"] and "url" not in stale and stale["source_ref"] == source
    assert (
        client.post(f"{url}/suggestions/{suggestion.id}/confirm", headers=headers()).status_code
        == 409
    )
    assert client.get(f"{url}/artifact-versions", headers=headers()).json() == {"items": []}


@pytest.mark.parametrize("kind", ["understand", "exam", "coursework"])
@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize("boundary", [False, True], ids=["normal", "boundary"])
def test_studio_task_loop_via_real_sources_tool_and_confirmation(
    client, as_user, kind, language, boundary
):
    import asyncio
    import json

    from deeptutor.knowledge.selected_source_library import publish_source_library
    from deeptutor.multi_user.knowledge_access import current_kb_manager
    from deeptutor.services.manual_study.models import SourceResolveRequest
    from deeptutor.services.manual_study.sources import resolve_source
    from deeptutor.services.path_service import get_path_service
    from deeptutor.tools.learner_task import LearnerTaskTool

    prompt = {
        "understand": ("解释材料中的对照条件", "Explain the control condition"),
        "exam": ("为复习设计一次独立尝试", "Plan an independent attempt for review"),
        "coursework": ("依据原文检查论证", "Check the argument against the original"),
    }[kind][language == "en"]
    original_text, learner_draft = (
        ("合成材料：实验必须保留对照条件。", "学生原稿。")
        if language == "zh"
        else ("Synthetic material: keep the control condition.", "My draft.")
    )
    with as_user("alice"):
        raw = get_path_service().get_knowledge_bases_root() / "synthetic" / "raw"
        raw.mkdir(parents=True)
        original = raw / "chapter.md"
        original.write_text(original_text, encoding="utf-8")
        publish_source_library(current_kb_manager(), "synthetic")
        reference = resolve_source(
            SourceResolveRequest(kb_ref="synthetic", document_key=original.name)
        )["source_ref"]

    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={
            "title": prompt,
            "kind": kind,
            "workspace_id": "",
            "artifact": learner_draft,
            "explanation_language": language,
            "output_language": language,
        },
    ).json()["cards"][0]
    url = f"/api/task-board/cards/{created['id']}"
    attached = client.put(
        f"{url}/sources",
        headers=headers(),
        json={
            "sources": [reference],
            "expected_updated_at": created["updated_at"],
        },
    )
    assert attached.status_code == 200, attached.text
    card = attached.json()["cards"][0]

    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        store.link_tasks("task-loop", LinkTasks(task_ids=[card["id"]]))
        tool = LearnerTaskTool()
        read = asyncio.run(
            tool.execute(action="read_source", source_index=0, _learner_session_id="task-loop")
        )
        assert read.success
        source = json.loads(read.content)["sources"][0]
        assert source["text"] == original_text
        assert source["source_ref"]["source_digest"] == reference["source_digest"]
        assert read.sources[0]["source_ref"] == source["source_ref"]
        staged = asyncio.run(
            tool.execute(
                action="propose",
                next_action=prompt,
                artifact_append=prompt,
                expected_updated_at=card["updated_at"],
                _learner_session_id="task-loop",
            )
        )
        assert (
            staged.success
            and staged.metadata["confirmation_required"]
            and not staged.metadata["saved"]
        )
        assert staged.sources == []
        assert store.card(card["id"]).artifact == learner_draft
        if boundary:
            if language == "zh":
                original.write_text("资料已更新。", encoding="utf-8")
            else:
                store.link_tasks("task-loop", LinkTasks(task_ids=[]))

    confirmation = client.post(
        f"{url}/suggestions/{staged.metadata['suggestion_id']}/confirm", headers=headers()
    )
    actual = client.get("/api/task-board", headers=headers()).json()["cards"][0]
    versions = client.get(f"{url}/artifact-versions", headers=headers()).json()["items"]
    assert (
        actual["kind"] == kind
        and actual["explanation_language"] == actual["output_language"] == language
    )
    assert actual["evidence_state"] == "unverified" and actual["status"] == "todo"
    if boundary:
        assert confirmation.status_code == 409
        assert actual["artifact"] == learner_draft and actual["next_action"] == ""
        assert len(versions) == 1
    else:
        assert confirmation.status_code == 200, confirmation.text
        assert actual["artifact"].startswith(learner_draft) and actual["artifact"].endswith(prompt)
        assert actual["next_action"] == prompt
        # The whole copy the student starts from is the baseline; the proposal
        # is kept as the suggestion's own record. Nothing is labelled "confirmed
        # by a person" any more.
        assert [row["origin"] for row in versions] == ["learner", "agent_baseline", "learner"]
        assert versions[1]["artifact"] == f"{learner_draft}\n\n{prompt}"
        assert versions[1]["artifact"] == actual["artifact"]
        assert versions[0]["sources"][0]["source_digest"] == reference["source_digest"]
    assert versions[-1]["artifact"] == learner_draft


@pytest.mark.parametrize(
    "payload",
    [{"title": " "}, {"title": "x" * 161}, {"title": "Valid", "note": "x" * 2001}, {"id": "x"}],
)
def test_rejects_invalid_new_cards(client, payload):
    assert client.post("/api/task-board/cards", json=payload, headers=headers()).status_code == 422
    assert (
        client.get("/api/task-board", headers=headers()).json() == TaskBoard(cards=[]).model_dump()
    )


@pytest.mark.parametrize(
    "payload",
    [{"status": "invalid"}, {"title": None}, {"note": None}, {"archived": None}, {"id": "x"}],
)
def test_invalid_changes_do_not_modify_existing_cards(client, payload):
    board = client.post("/api/task-board/cards", json={"title": "Review"}, headers=headers()).json()
    created_id = board.pop("created_card_id")
    card_id = board["cards"][0]["id"]
    assert created_id == card_id
    response = client.patch(f"/api/task-board/cards/{card_id}", json=payload, headers=headers())
    assert response.status_code == 422
    assert client.get("/api/task-board", headers=headers()).json() == board


def test_course_assignment_uses_the_authenticated_workspace_and_keeps_private_tasks(
    client, as_user
):
    from deeptutor.services.courses import get_course_service

    with as_user("alice"):
        course = get_course_service().create(name="Statistics")
    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Prepare", "course_id": course.id, "kind": "exam"},
    )
    assert created.status_code == 201
    card_id = created.json()["created_card_id"]
    card = next(card for card in created.json()["cards"] if card["id"] == card_id)
    assert card["workspace_id"] == "" and card["course_id"] == course.id
    assert (
        client.post(
            "/api/task-board/cards",
            headers=headers("bob"),
            json={"title": "Foreign", "course_id": course.id},
        ).status_code
        == 404
    )
    before = client.get("/api/task-board", headers=headers()).json()
    assert (
        client.patch(
            f"/api/task-board/cards/{card_id}",
            headers=headers(),
            json={"course_id": "missing"},
        ).status_code
        == 404
    )
    assert client.get("/api/task-board", headers=headers()).json() == before
    assert (
        client.patch(
            f"/api/task-board/cards/{card_id}",
            headers=headers("bob"),
            json={"artifact": "overwrite"},
        ).status_code
        == 404
    )


def test_switching_task_workspace_requires_clearing_or_rebinding_course(client, as_user):
    from deeptutor.services.courses import get_course_service

    with as_user("alice"):
        first = get_content_workspace_service().create_workspace("First")
        second = get_content_workspace_service().create_workspace("Second")
        with workspace_context(first["workspace_id"]):
            course = get_course_service().create(name="Course")
    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Draft", "workspace_id": first["workspace_id"], "course_id": course.id},
    )
    assert created.status_code == 201
    url = f"/api/task-board/cards/{created.json()['created_card_id']}"
    assert (
        client.patch(
            url,
            headers=headers(),
            json={"workspace_id": second["workspace_id"]},
        ).status_code
        == 404
    )
    changed = client.patch(
        url,
        headers=headers(),
        json={"workspace_id": second["workspace_id"], "course_id": ""},
    )
    assert changed.status_code == 200
    assert changed.json()["cards"][0]["workspace_id"] == second["workspace_id"]
    assert changed.json()["cards"][0]["course_id"] == ""


def test_interleaved_assignment_does_not_combine_course_and_workspace_from_different_edits(
    client,
    as_user,
    monkeypatch,
):
    from deeptutor.services.courses import get_course_service

    with as_user("alice"):
        first = get_course_service().create(name="Original")
        replacement = get_course_service().create(name="Replacement")
        other = get_content_workspace_service().create_workspace("Other")
        with workspace_context(other["workspace_id"]):
            other_course = get_course_service().create(name="Other course")
    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Task", "course_id": first.id},
    )
    card_id = created.json()["created_card_id"]
    validate = task_board._validate_assignment

    def interleaved(workspace_id, course_id):
        result = validate(workspace_id, course_id)
        get_task_board_store().update(
            card_id,
            UpdateCard(workspace_id=other["workspace_id"], course_id=other_course.id),
        )
        return result

    monkeypatch.setattr(task_board, "_validate_assignment", interleaved)
    response = client.patch(
        f"/api/task-board/cards/{card_id}",
        headers=headers(),
        json={"course_id": replacement.id},
    )
    assert response.status_code == 409
    card = client.get("/api/task-board", headers=headers()).json()["cards"][0]
    assert (card["workspace_id"], card["course_id"]) == (other["workspace_id"], other_course.id)


def test_stale_draft_patch_preserves_newer_saved_work(client):
    created = client.post(
        "/api/task-board/cards",
        headers=headers(),
        json={"title": "Essay", "artifact": "Original"},
    ).json()
    card = created["cards"][0]
    url = f"/api/task-board/cards/{created['created_card_id']}"
    latest = client.patch(url, headers=headers(), json={"artifact": "Newest draft"})
    assert latest.status_code == 200
    conflict = client.patch(
        url,
        headers=headers(),
        json={"artifact": "Stale draft", "expected_updated_at": card["updated_at"]},
    )
    assert conflict.status_code == 409
    assert client.get("/api/task-board", headers=headers()).json() == latest.json()


def test_other_accounts_cannot_read_or_modify_cards(client):
    card = client.post(
        "/api/task-board/cards", json={"title": "Private task"}, headers=headers()
    ).json()["cards"][0]
    assert (
        client.get("/api/task-board", headers=headers("bob")).json()
        == TaskBoard(cards=[]).model_dump()
    )
    response = client.patch(
        f"/api/task-board/cards/{card['id']}", json={"archived": True}, headers=headers("bob")
    )
    assert response.status_code == 404
    assert client.get("/api/task-board", headers=headers()).json()["cards"] == [card]


def test_independent_board_and_assignment_workspace_guards(client, as_user):
    with as_user("alice"):
        service = get_content_workspace_service()
        first = service.create_workspace("First")
        second = service.create_workspace("Second")
    card = client.post(
        "/api/task-board/cards",
        json={"title": "Independent task"},
        headers=headers(),
        params={"dt_workspace": first["workspace_id"]},
    ).json()["cards"][0]
    assert card["workspace_id"] is None
    for workspace in ("", first["workspace_id"], second["workspace_id"]):
        assert client.get(
            "/api/task-board", headers=headers(), params={"dt_workspace": workspace}
        ).json()["cards"] == [card]
    url = f"/api/task-board/cards/{card['id']}"
    assigned = client.patch(
        url, json={"workspace_id": first["workspace_id"]}, headers=headers()
    ).json()["cards"][0]
    assert assigned["workspace_id"] == first["workspace_id"]
    assert client.patch(url, json={"workspace_id": "missing"}, headers=headers()).status_code == 404
    with as_user("bob"):
        other = get_content_workspace_service().create_workspace("Private")
    assert (
        client.patch(
            url, json={"workspace_id": other["workspace_id"]}, headers=headers()
        ).status_code
        == 404
    )
    with as_user("alice"):
        service.update_workspace(first["workspace_id"], archived=True)
    assert (
        client.patch(
            url, json={"workspace_id": first["workspace_id"]}, headers=headers()
        ).status_code
        == 404
    )
    # Selecting an archived workspace does not lock the independent board.
    assert (
        client.patch(
            url,
            json={"status": "done"},
            headers=headers(),
            params={"dt_workspace": first["workspace_id"]},
        ).status_code
        == 200
    )
    assert (
        client.patch(url, json={"workspace_id": None}, headers=headers()).json()["cards"][0][
            "workspace_id"
        ]
        is None
    )


def test_idea_card_with_position_round_trip(client):
    created = client.post(
        "/api/task-board/cards",
        json={"title": "Quick note", "kind": "idea", "pos": {"x": 120.5, "y": -40, "r": 0.1}},
        headers=headers(),
    )
    assert created.status_code == 201, created.text
    card = next(c for c in created.json()["cards"] if c["title"] == "Quick note")
    assert card["kind"] == "idea"
    assert card["pos"] == {"x": 120.5, "y": -40, "r": 0.1}

    updated = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"pos": {"x": 0, "y": 0, "r": 0}, "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert updated.status_code == 200, updated.text
    moved = next(c for c in updated.json()["cards"] if c["id"] == card["id"])
    assert moved["pos"] == {"x": 0, "y": 0, "r": 0}


def test_canvas_positions_round_trip(client):
    board = client.get("/api/task-board", headers=headers()).json()
    assert board["canvas_positions"] == {}

    put = client.put(
        "/api/task-board/canvas-positions/doubt%3Aabc",
        json={"pos": {"x": 10, "y": 20, "r": 0}},
        headers=headers(),
    )
    assert put.status_code == 200, put.text
    assert put.json()["canvas_positions"]["doubt:abc"] == {"x": 10, "y": 20, "r": 0}

    cleared = client.put(
        "/api/task-board/canvas-positions/doubt%3Aabc",
        json={"pos": None},
        headers=headers(),
    )
    assert cleared.status_code == 200
    assert "doubt:abc" not in cleared.json()["canvas_positions"]


def test_pos_only_patch_preserves_updated_at_and_etag(client):
    created = client.post(
        "/api/task-board/cards",
        json={"title": "Drag me", "kind": "idea"},
        headers=headers(),
    )
    card = next(c for c in created.json()["cards"] if c["title"] == "Drag me")

    moved = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"pos": {"x": 5, "y": 6, "r": 0}, "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert moved.status_code == 200, moved.text
    after = next(c for c in moved.json()["cards"] if c["id"] == card["id"])
    # Position writes are drags, not edits: the etag stays valid for the next
    # write and pending suggestions remain confirmable.
    assert after["pos"] == {"x": 5.0, "y": 6.0, "r": 0.0}
    assert after["updated_at"] == card["updated_at"]

    again = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"pos": {"x": 9, "y": 9, "r": 0.5}, "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert again.status_code == 200, again.text

    edited = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"note": "content change", "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert edited.status_code == 200, edited.text
    bumped = next(c for c in edited.json()["cards"] if c["id"] == card["id"])
    assert bumped["updated_at"] != card["updated_at"]


def test_canvas_pos_rejects_non_finite(client):
    # Non-finite coords must never reach the JSON board payload: json.dumps
    # would emit bare Infinity/NaN and brick every consumer's response.json().
    with pytest.raises(ValidationError):
        CanvasPos.model_validate({"x": float("inf"), "y": 0, "r": 0})
    with pytest.raises(ValidationError):
        CanvasPos.model_validate({"x": 0, "y": float("nan"), "r": 0})


def test_pos_patch_clears_with_null(client):
    created = client.post(
        "/api/task-board/cards",
        json={"title": "Coords", "kind": "idea"},
        headers=headers(),
    )
    card = next(c for c in created.json()["cards"] if c["title"] == "Coords")

    placed = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"pos": {"x": 1, "y": 2, "r": 0}, "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert placed.status_code == 200
    cleared = client.patch(
        f"/api/task-board/cards/{card['id']}",
        json={"pos": None, "expected_updated_at": card["updated_at"]},
        headers=headers(),
    )
    assert cleared.status_code == 200, cleared.text
    assert next(c for c in cleared.json()["cards"] if c["id"] == card["id"])["pos"] is None


def test_concurrent_connections_preserve_cards_and_independent_fields(tmp_path):
    path = tmp_path / "task-board" / "cards.sqlite"
    assert TaskBoardStore(path).read().cards == []
    assert not path.exists()
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(
            pool.map(
                lambda i: TaskBoardStore(path).create(CreateCard(title=f"Task {i}")), range(24)
            )
        )
    cards = TaskBoardStore(path).read().cards
    assert len(cards) == 24
    assert len({card.id for card in cards}) == 24
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                TaskBoardStore(path).update, cards[0].id, UpdateCard(note="Keep this note")
            ),
            pool.submit(TaskBoardStore(path).update, cards[0].id, UpdateCard(status="done")),
        ]
        for future in futures:
            future.result()
    updated = TaskBoardStore(path).read().cards[0]
    assert updated.note == "Keep this note"
    assert updated.status == "done"


def test_associations_preserve_latest_order_and_independent_status_switch(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    first = store.create(CreateCard(title="First")).cards[0]
    second = store.create(CreateCard(title="Second")).cards[1]
    linked = store.link_tasks(
        "chat", LinkTasks(workspace_id="study", task_ids=[first.id, second.id])
    )
    assert linked.session_links[0].task_ids == [first.id, second.id]
    reordered = store.link_tasks(
        "chat", LinkTasks(workspace_id="study", task_ids=[second.id, first.id])
    )
    assert reordered.session_links[0].task_ids == [first.id, second.id]
    disabled = store.link_status("chat", LinkStatus(workspace_id="study", enabled=False))
    assert not disabled.session_links[0].status_link_enabled
    assert disabled.session_links[0].task_ids == [first.id, second.id]
    removed = store.link_tasks("chat", LinkTasks(workspace_id="study", task_ids=[first.id]))
    assert removed.session_links[0].task_ids == [first.id]
    relinked = store.link_tasks(
        "chat", LinkTasks(workspace_id="study", task_ids=[first.id, second.id])
    )
    assert relinked.session_links[0].status_link_enabled
    assert relinked.session_links[0].task_ids[-1] == second.id
    store.move_session_links(["chat"], "study", "other")
    assert store.read().session_links[0].workspace_id == "other"


def test_workspace_task_context_and_linked_context_use_live_cards(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    assigned = store.create(CreateCard(title="Workspace task")).cards[0]
    linked = store.create(CreateCard(title="Linked task")).cards[1]
    store.update(assigned.id, UpdateCard(workspace_id="study"))
    store.link_tasks("chat-one", LinkTasks(workspace_id="study", task_ids=[linked.id]))
    assert store.context_text("study", "chat-two") == ""
    assert "Linked task" not in store.context_text("study", "chat-two")
    assert "Workspace task" not in store.context_text("study", "chat-one")
    assert "Linked task" in store.context_text("study", "chat-one")
    store.update(linked.id, UpdateCard(status="done", note="Newest note"))
    assert "Newest note" in store.context_text("study", "chat-one")
    assert '"status": "done"' in store.context_text("study", "chat-one")
    assert store.context_text("other", "chat-one") == ""
    store.update(assigned.id, UpdateCard(archived=True))
    assert store.context_text("study", "chat-two") == ""


def test_link_validation_is_transactional_and_colors_are_durable(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    card = store.create(CreateCard(title="Keep")).cards[0]
    original = store.link_tasks("chat", LinkTasks(task_ids=[card.id]))
    with pytest.raises(KeyError):
        store.link_tasks("chat", LinkTasks(task_ids=["missing"]))
    assert store.read() == original
    colors = StatusColors(todo="#123456", doing="#abcdef", done="#777777")
    saved = store.set_colors(colors)
    assert TaskBoardStore(store.path).read().colors == colors
    assert saved.revision > original.revision
    store.update(card.id, UpdateCard(archived=True))
    with pytest.raises(KeyError):
        store.link_tasks("other-chat", LinkTasks(task_ids=[card.id]))


def test_legacy_workspace_tasks_are_imported_once_without_losing_archive_state(as_user):
    from deeptutor.services.path_service import get_path_service

    with as_user("alice"):
        service = get_content_workspace_service()
        workspace = service.create_workspace("Original")
        with workspace_context(workspace["workspace_id"]):
            legacy_path = get_path_service().get_workspace_dir() / "task-board" / "cards.sqlite"
            legacy = TaskBoardStore(legacy_path)
            card = legacy.create(CreateCard(title="Legacy task")).cards[0]
            legacy.update(card.id, UpdateCard(status="done", archived=True))
        store = get_task_board_store()
        imported = store.read().cards[0]
        assert imported.title == "Legacy task"
        assert imported.archived and imported.status == "done"
        assert imported.workspace_id == workspace["workspace_id"]
        store.update(imported.id, UpdateCard(title="New title", archived=False))
        assert len(get_task_board_store().read().cards) == 1
        assert get_task_board_store().read().cards[0].title == "New title"
        assert legacy_path.exists()


def test_session_link_routes_validate_session_and_account(client, as_user):
    import asyncio

    from deeptutor.services.session import get_session_store

    with as_user("alice"):
        session = asyncio.run(get_session_store().create_session())
    card = client.post("/api/task-board/cards", json={"title": "Task"}, headers=headers()).json()[
        "cards"
    ][0]
    url = f"/api/task-board/sessions/{session['id']}"
    assert client.put(url, json={"task_ids": [card["id"]]}, headers=headers()).status_code == 200
    assert (
        client.put(url, json={"task_ids": [card["id"]]}, headers=headers("bob")).status_code == 404
    )
    assert (
        client.put(
            "/api/task-board/sessions/missing", json={"task_ids": [card["id"]]}, headers=headers()
        ).status_code
        == 404
    )
    updated = client.patch(url + "/status", json={"enabled": False}, headers=headers()).json()
    assert not updated["session_links"][0]["status_link_enabled"]
    assert (
        client.put(
            "/api/task-board/colors", json={"todo": "not-a-color"}, headers=headers()
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/task-board/colors",
            json={"todo": "#111111", "doing": "#222222", "done": "#333333"},
            headers=headers(),
        ).status_code
        == 200
    )
    assert (
        client.get("/api/task-board", headers=headers("bob")).json()["colors"]
        == StatusColors().model_dump()
    )


@pytest.mark.asyncio
async def test_events_observe_commits_from_another_store_connection(as_user, monkeypatch):
    import json

    class Request:
        async def is_disconnected(self):
            return False

    async def valid_session(*args, **kwargs):
        return True

    monkeypatch.setattr(task_board, "revalidate_request_session", valid_session)
    with as_user("alice"):
        stream = await task_board.board_events(Request(), None)
        assert "no-transform" in stream.headers["cache-control"]
        assert stream.headers["content-encoding"] == "identity"
        events = stream.body_iterator
        first = await anext(events)
        assert json.loads(first.split("data: ")[1])["revision"] == 0
        writer = TaskBoardStore(get_task_board_store().path)
        writer.create(CreateCard(title="Other worker"))
        second = await anext(events)
        snapshot = json.loads(second.split("data: ")[1])
        assert snapshot["cards"][0]["title"] == "Other worker"
        assert snapshot["revision"] == 1
        await events.aclose()
