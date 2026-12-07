"""资料库存笔记 — saving a bound answer into the library's notebook.

The saved text and citation cards come from the stored turn result and
every citation is re-opened at save time; ``request_id`` rides the
manual-note idempotency contract so a lost receipt retried reads the same
record back. Target resolution is stable — a stamped ``library_id`` on
the notebook, an explicit course binding, or the library's own identity —
never a name match.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
import pytest

from tests.api import test_study_library, test_study_library_chat
from tests.api.test_study_library import _admin, _as, _build_app, _seed_qa_course
from tests.api.test_study_library_chat import _ask, _result, _runtime

isolated = test_study_library.isolated
model = test_study_library_chat.model
_title_off = test_study_library_chat._title_off


def _notebooks(user) -> list[dict]:
    from deeptutor.services.notebook.service import get_notebook_manager

    with _as(user):
        return get_notebook_manager().list_notebooks()


def _notebook(user, notebook_id: str) -> dict:
    from deeptutor.services.notebook.service import get_notebook_manager

    with _as(user):
        return get_notebook_manager().get_notebook(notebook_id)


def _app_with_notebook(user):
    """The library app plus the notebook router at its production prefix —
    the legacy ``add-record`` save path the course-bound history uses."""
    from deeptutor.api.routers import notebook as notebook_router

    app = _build_app(user)
    app.include_router(notebook_router.router, prefix="/api")
    return app


def test_note_view_keeps_legacy_citation_groups_and_record_revision(isolated):
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.study_library import _saved_note_row

    admin = _admin()
    with _as(admin):
        owner = get_course_service().create(name="旧课程")
        manager = get_notebook_manager()
        book = manager.create_notebook(name="旧笔记")
        get_course_service().attach_resource(owner.id, kind="notebook", ref_id=book["id"])
        source = {
            "course_id": owner.id,
            "point_id": "kp_saved",
            "material_id": "cm_saved",
            "version": "a" * 64,
        }
        metadata = {
            "original_answer_course_citations": [source],
            "edited_answer": True,
            "private_write_hint": "hidden",
        }
        record = manager.add_record(
            [book["id"]],
            "chat",
            title="改写",
            user_query="问题",
            output="我的解释",
            metadata=metadata,
        )["record"]
    with TestClient(_app_with_notebook(admin)) as client:
        endpoint = f"/api/study-libraries/course:{owner.id}/notes"
        (row,) = client.get(endpoint).json()["records"]
        assert row["id"] == record["id"] and row["output"] == record["output"]
        assert row["metadata"] == {
            "original_answer_course_citations": [source],
            "edited_answer": True,
        }
        assert row["citations"] == [] and row["revision"] == 1
        changed = client.put(
            f"/api/notebooks/{book['id']}/records/{record['id']}",
            json={"output": "新的解释", "expected_revision": 1},
        )
        assert changed.status_code == 200
        (row,) = client.get(endpoint).json()["records"]
        assert row["output"] == "新的解释" and row["revision"] == 2
    assert _saved_note_row({"id": "legacy"})["revision"] == 1


def test_library_note_listing_preserves_scope_and_grants(isolated):
    import json

    from deeptutor.multi_user.grants import learner_grant
    from deeptutor.services.notebook.service import get_notebook_manager
    from tests.api.test_study_library import _build_gated_app, _user, _write_grant

    student = _user("library_note_list")
    grant = learner_grant(student.id)
    grant["learning_policy"]["allowed_surfaces"] = ["reading", "chat"]
    _write_grant(student.id, json.dumps(grant))
    with TestClient(_build_gated_app(student)) as client:
        library = client.post("/api/study-libraries", json={"name": "专题"}).json()["library_id"]
        other = client.post("/api/study-libraries", json={"name": "另一个专题"}).json()[
            "library_id"
        ]
        endpoint = f"/api/study-libraries/{library}/notes"
        empty = client.get(endpoint).json()
        assert empty["notebook_id"] is None
        assert empty["records"] == []
        assert _notebooks(student) == []

        with _as(student):
            manager = get_notebook_manager()
            note = manager.create_notebook(name="同名笔记", library_id=library)
            manager.create_notebook(name="同名笔记", library_id=other)
        found = client.get(endpoint).json()
        assert found["notebook_id"] == note["id"]
        assert found["notebook_name"] == "同名笔记"
        assert not found["in_scope"]
        assert found["records"] == []
        assert not client.get(f"/api/study-libraries/{library}").json()["sources"]

        grant["learning_policy"]["allowed_surfaces"] = ["chat"]
        _write_grant(student.id, json.dumps(grant))
        assert client.get(endpoint).status_code == 403


@pytest.mark.asyncio
async def test_answer_saves_into_dedicated_notebook_and_replays(isolated, model):
    """Save the stored answer: a dedicated notebook is created and stamped
    ``library_id``, the record carries the published text plus the
    re-open citation identities re-verified live, and a retry of the same
    ``request_id`` reads the same record back."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        _session, _turn, events = await _ask(runtime, session_id, "二分查找的前提？")
    result = _result(events)
    assert result["status"] == "ok"

    request_id = str(uuid.uuid4())
    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()
        assert receipt["record_id"] and receipt["notebook_id"]
        assert receipt["binding"] == "dedicated"
        assert receipt["replayed"] is False
        assert receipt["citations"]
        assert all(card["status"] == "ok" for card in receipt["citations"])

        notebook = _notebook(admin, receipt["notebook_id"])
        assert notebook["library_id"] == library_id
        # The stamp rides the listing itself — a refresh finds the
        # dedicated notebook from one list call, no fan-out reads.
        listed = next(row for row in _notebooks(admin) if row["id"] == receipt["notebook_id"])
        assert listed["library_id"] == library_id
        record = next(row for row in notebook["records"] if row["id"] == receipt["record_id"])
        assert record["output"] == result["response"]
        assert record["user_query"] == "二分查找的前提？"
        cards = record["metadata"]["library_citations"]
        assert cards and cards[0]["source_key"]
        assert cards[0]["point_id"]

        # A retry of the same request — the receipt that never arrived —
        # reads the same record back.
        again = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert again.status_code == 200
        assert again.json()["replayed"] is True
        assert again.json()["record_id"] == receipt["record_id"]

        # A new request saves a second record.
        fresh = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={
                "session_id": session_id,
                "request_id": str(uuid.uuid4()),
                "title": "留档",
            },
        )
        assert fresh.status_code == 200
        assert fresh.json()["record_id"] != receipt["record_id"]
        assert len(notebook := _notebook(admin, receipt["notebook_id"])["records"]) == 2


@pytest.mark.asyncio
async def test_save_selects_earlier_answer_by_message(isolated, model):
    """``message_id`` picks the named answer, not just the latest."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        await _ask(runtime, session_id, "二分查找的前提？")
        await _ask(runtime, session_id, "那平均数呢？")

    from deeptutor.services.session import get_session_store

    with _as(admin):
        stored = await get_session_store().get_session_with_messages(session_id)
    answers = [m for m in stored["messages"] if m.get("role") == "assistant"]
    assert len(answers) == 2
    first_id = answers[0]["id"]

    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={
                "session_id": session_id,
                "request_id": str(uuid.uuid4()),
                "message_id": first_id,
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["message_id"] == first_id
        record = next(
            row
            for row in _notebook(admin, saved.json()["notebook_id"])["records"]
            if row["id"] == saved.json()["record_id"]
        )
        assert record["user_query"] == "二分查找的前提？"


@pytest.mark.asyncio
async def test_save_rejects_foreign_and_unbound_sessions(isolated, model):
    """Only a conversation bound to *this* library may save here."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        await _ask(runtime, session_id, "二分查找的前提？")

    from deeptutor.services.session import get_session_store

    with _as(admin):
        other = await get_session_store().create_session(title="游离")
        other_id = str(other.get("session_id") or other.get("id"))

    with TestClient(_build_app(admin)) as client:
        foreign = client.post(
            "/api/study-libraries/topic:none/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert foreign.status_code in {400, 403, 404}
        unbound = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": other_id, "request_id": str(uuid.uuid4())},
        )
        assert unbound.status_code == 400


@pytest.mark.asyncio
async def test_replay_keeps_first_answer_after_newer_turns(isolated, model):
    """The pinned save: after the first request fixes its answer, turns
    appended later cannot rebind the retry — the same record reads back
    rather than resolving the newest answer into a conflict."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        _session, _turn, events = await _ask(runtime, session_id, "二分查找的前提？")

    request_id = str(uuid.uuid4())
    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()

    # The conversation moves on — a retry of the *old* request must still
    # read the record the first call wrote.
    with _as(admin):
        runtime = _runtime()
        await _ask(runtime, session_id, "那平均数呢？")

    with TestClient(_build_app(admin)) as client:
        again = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert again.status_code == 200, again.text
        replay = again.json()
        assert replay["replayed"] is True
        assert replay["record_id"] == receipt["record_id"]
        assert replay["notebook_id"] == receipt["notebook_id"]
        assert replay["message_id"] == receipt["message_id"]


@pytest.mark.asyncio
async def test_replay_rechecks_citations_live(isolated, model):
    """Withdrawal after the save does not rewrite the record — a replay
    returns the stored record while its receipt reports the citation's
    live status."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        library_id = client.post("/api/study-libraries", json={"name": "引用库"}).json()[
            "library_id"
        ]
        attached = client.post(
            f"/api/study-libraries/{library_id}/sources",
            json={"material_id": deck.id, "course_id": course.id},
        ).json()
        link_id = attached["binding"]["link_id"]
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        _session, _turn, events = await _ask(runtime, session_id, "二分查找的前提？")
    assert _result(events)["status"] == "ok"

    request_id = str(uuid.uuid4())
    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()
        assert all(card["status"] == "ok" for card in receipt["citations"])

        gone = client.delete(f"/api/study-libraries/{library_id}/sources/{link_id}")
        assert gone.status_code == 200, gone.text

        again = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": request_id},
        )
        assert again.status_code == 200, again.text
        replay = again.json()
        assert replay["replayed"] is True
        assert replay["record_id"] == receipt["record_id"]
        statuses = {card["status"] for card in replay["citations"]}
        assert statuses - {"ok"}, replay["citations"]

        # The stored record keeps its save-time snapshot.
        kept = _notebook(admin, receipt["notebook_id"])
        record = next(row for row in kept["records"] if row["id"] == receipt["record_id"])
        assert record["metadata"]["library_save"]["binding"] == receipt["binding"]
        assert record["metadata"]["library_save"]["session_id"] == session_id


@pytest.mark.asyncio
async def test_first_saves_from_two_sessions_share_one_target(isolated, model):
    """Two sessions first-saving into one library reuse the same target
    notebook — the stamp is resolved under the shared write lock."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        first_session = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]
        second_session = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    import asyncio

    with _as(admin):
        runtime = _runtime()
        await asyncio.gather(
            _ask(runtime, first_session, "二分查找的前提？"),
            _ask(runtime, second_session, "二分查找的前提？"),
        )

        from deeptutor.services.study_library import save_library_note

        # The shared write lock is the contract: two concurrent first saves
        # serialize on it and land in one target.
        one, two = await asyncio.gather(
            save_library_note(
                library_id,
                session_id=first_session,
                request_id=str(uuid.uuid4()),
            ),
            save_library_note(
                library_id,
                session_id=second_session,
                request_id=str(uuid.uuid4()),
            ),
        )
        assert one["notebook_id"] == two["notebook_id"]
        assert one["record_id"] != two["record_id"]


@pytest.mark.asyncio
async def test_course_bound_session_keeps_its_own_save_path(isolated, model):
    """A session bound by the older ``course_id`` preference saves through
    the original notebook entry, not this endpoint — the library save
    refuses it politely while ``add-record`` writes it."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    from deeptutor.services.session import get_session_store

    with _as(admin):
        session = await get_session_store().create_session(title="课内旧会话")
        session_id = str(session.get("session_id") or session.get("id"))
        await get_session_store().update_session_preferences(session_id, {"course_id": course.id})
        from deeptutor.services.notebook.service import get_notebook_manager

        notebook = get_notebook_manager().create_notebook(name="旧路径本")

    with TestClient(_app_with_notebook(admin)) as client:
        refused = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert refused.status_code in {400, 404}

        saved = client.post(
            "/api/notebooks/actions/add-record",
            json={
                "notebook_ids": [notebook["id"]],
                "record_type": "manual",
                "title": "课内旧保存",
                "user_query": "二分查找的前提？",
                "output": "旧回答正文",
                "metadata": {"contains_ai_content": True},
                "client_request_id": str(uuid.uuid4()),
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["record"]["id"]
        kept = _notebook(admin, notebook["id"])
        assert len(kept["records"]) == 1


@pytest.mark.asyncio
async def test_legacy_manual_note_path_still_writes(isolated):
    """The original notebook save entry — explicit target notebooks —
    keeps working untouched alongside the library-scoped one."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.notebook.service import get_notebook_manager

        notebook = get_notebook_manager().create_notebook(name="旧路径本")

    with TestClient(_app_with_notebook(admin)) as client:
        saved = client.post(
            "/api/notebooks/actions/add-record",
            json={
                "notebook_ids": [notebook["id"]],
                "record_type": "manual",
                "title": "课内旧保存",
                "user_query": "旧问题",
                "output": "旧回答正文",
                "metadata": {"contains_ai_content": True},
                "client_request_id": str(uuid.uuid4()),
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["record"]["id"]
        kept = _notebook(admin, notebook["id"])
        assert len(kept["records"]) == 1


@pytest.mark.asyncio
async def test_notebook_library_saves_into_itself(isolated, model):
    """A ``notebook:<id>`` library keeps its identity — saves land in the
    same notebook, binding ``self``."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    with _as(admin):
        from deeptutor.services.notebook.service import get_notebook_manager

        notebook = get_notebook_manager().create_notebook(name="笔记本库")
        # Bind the course's material into the notebook library so it has
        # something to answer from.
        from deeptutor.services.study_membership import get_membership_store

        get_membership_store().add_link(
            library_id=f"notebook:{notebook['id']}",
            kind="course_material",
            ref_id=deck.id,
            course_id=course.id,
            label=deck.filename,
        )
    library_id = f"notebook:{notebook['id']}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        _session, _turn, events = await _ask(runtime, session_id, "二分查找的前提？")
    assert _result(events)["status"] == "ok"

    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()
        assert receipt["binding"] == "self"
        assert receipt["notebook_id"] == notebook["id"]
        kept = _notebook(admin, notebook["id"])
        assert not kept.get("library_id")
        assert len(kept["records"]) == 1


@pytest.mark.asyncio
async def test_reopened_library_reads_saved_notes(isolated, model):
    """A fresh client discovers the saved-notebook binding from the
    library id alone — ``GET /notes`` resolves the same durable target
    the write path used, never a name match, and a library with no
    binding reads an empty list without creating one."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        await _ask(runtime, session_id, "二分查找的前提？")

    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()
        # A look-alike notebook must not become the binding.
        from deeptutor.services.notebook.service import get_notebook_manager

        with _as(admin):
            get_notebook_manager().create_notebook(name=receipt["notebook_name"])

        fresh = client.get(f"/api/study-libraries/{library_id}/notes")
        assert fresh.status_code == 200, fresh.text
        opened = fresh.json()
        assert opened["notebook_id"] == receipt["notebook_id"]
        # The save receipt said *how* the target was minted (dedicated);
        # the read reports the durable relation it resolves by (the
        # stamped library_id) — same notebook, both true.
        assert opened["binding"] == "library_binding"
        assert [row["id"] for row in opened["records"]] == [receipt["record_id"]]
        assert opened["records"][0]["citations"]

        other = client.post("/api/study-libraries", json={"name": "空库"}).json()
        empty = client.get(f"/api/study-libraries/{other['library_id']}/notes")
        assert empty.status_code == 200
        assert empty.json()["notebook_id"] is None
        assert empty.json()["records"] == []
        assert all(
            str(row.get("library_id") or "") != other["library_id"] for row in _notebooks(admin)
        )


@pytest.mark.asyncio
async def test_same_request_id_changed_intent_conflicts(isolated, model):
    """The pin replays only the same save: an identical resend reads the
    record back, but the same ``request_id`` carrying another turn,
    title or summary is a different intent — 409, one record kept."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    endpoint = f"/api/study-libraries/{library_id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(f"{endpoint}/conversations", json={}).json()["session_id"]

    with _as(admin):
        runtime = _runtime()
        _, first_turn, events = await _ask(runtime, session_id, "二分查找的前提？")
        assert _result(events)["status"] == "ok"
        model["cite"] = "16.0"
        _, second_turn, events = await _ask(runtime, session_id, "那平均数呢？")
        assert _result(events)["status"] == "ok"

    data = {
        "session_id": session_id,
        "turn_id": first_turn["id"],
        "request_id": str(uuid.uuid4()),
        "title": "答案一",
        "summary": "摘要一",
    }
    with TestClient(_build_app(admin)) as client:
        first = client.post(f"{endpoint}/notes", json=data)
        assert first.status_code == 200, first.text
        receipt = first.json()
        resend = client.post(f"{endpoint}/notes", json=data)
        assert resend.status_code == 200
        assert resend.json()["replayed"] is True
        assert resend.json()["record_id"] == receipt["record_id"]

        for change in (
            {"turn_id": second_turn["id"]},
            {"title": "不同标题"},
            {"summary": "不同摘要"},
        ):
            mutated = client.post(f"{endpoint}/notes", json={**data, **change})
            assert mutated.status_code == 409, (change, mutated.status_code)
        records = _notebook(admin, receipt["notebook_id"])["records"]
        assert len(records) == 1


@pytest.mark.asyncio
async def test_saved_note_lists_as_one_opt_in_source(isolated, model):
    """The bound notes notebook appears once in ``sources`` — unselected
    by default (``qa_scope=opt_in``) but retrievable and locatable by
    its ``notebook:<id>`` key; another library sees no such row and a
    library with no saved notes lists none."""
    marker = "NOTESRC8417"
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["answer"] = f"平均数是 16。{marker} [[ev:1]]"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        other_library = client.post("/api/study-libraries", json={"name": "对照库"}).json()[
            "library_id"
        ]
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        _session, _turn, events = await _ask(_runtime(), session_id, "12、16、20 的平均数？")
    assert _result(events)["status"] == "ok"

    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()

        rows = [
            row
            for row in client.get(f"/api/study-libraries/{library_id}").json()["sources"]
            if row["kind"] == "notebook" and row["ref"].get("notebook_id") == receipt["notebook_id"]
        ]
        assert len(rows) == 1
        row = rows[0]
        assert row["key"] == f"notebook:{receipt['notebook_id']}"
        assert row["qa_scope"] == "opt_in" and row["qa_ready"]
        assert row["detail"]["record_count"] == 1

        # Unselected by default — neither the implicit scope nor an
        # explicit empty selection may quote the notebook.
        for payload in ({"question": marker}, {"question": marker, "select": []}):
            reply = client.post(f"/api/study-libraries/{library_id}/retrieve", json=payload)
            assert reply.status_code == 200
            assert not any(hit["source_kind"] == "notebook" for hit in reply.json()["passages"])

        opted = client.post(
            f"/api/study-libraries/{library_id}/retrieve",
            json={"question": marker, "select": [row["key"]]},
        )
        assert opted.status_code == 200
        hits = opted.json()["passages"]
        assert len(hits) == 1 and hits[0]["record_id"] == receipt["record_id"]
        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": row["key"],
                "record_id": hits[0]["record_id"],
                "version": hits[0]["version"],
            },
        )
        assert located.status_code == 200 and located.json()["status"] == "ok"

        # The row belongs to this library's binding alone.
        elsewhere = client.get(f"/api/study-libraries/{other_library}")
        assert not [item for item in elsewhere.json()["sources"] if item["kind"] == "notebook"]
        foreign = client.post(
            f"/api/study-libraries/{other_library}/retrieve",
            json={"question": marker, "select": [row["key"]]},
        )
        assert foreign.status_code == 200 and not foreign.json()["passages"]


@pytest.mark.asyncio
async def test_source_view_does_not_rewrite_a_legacy_index(isolated):
    """A stamped notebook missing from the index still lists as the
    library's opt-in source — discovered from the file itself — and the
    lookup leaves ``notebooks_index.json`` byte for byte unchanged."""
    import json as _json

    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = client.post("/api/study-libraries", json={"name": "旧数据读回"}).json()[
            "library_id"
        ]
        with _as(admin):
            from deeptutor.services.notebook.service import get_notebook_manager

            manager = get_notebook_manager()
            notebook = manager.create_notebook(name="手记", library_id=library_id)
            manager.add_record(
                [notebook["id"]],
                record_type="manual",
                title="课前",
                user_query="旧问题",
                output="旧笔记正文",
                client_request_id=str(uuid.uuid4()),
            )
            index = _json.loads(manager.index_file.read_text(encoding="utf-8"))
            index["notebooks"] = [row for row in index["notebooks"] if row["id"] != notebook["id"]]
            manager.index_file.write_text(_json.dumps(index), encoding="utf-8")
            index_file = manager.index_file
            before = index_file.read_bytes()

        view = client.get(f"/api/study-libraries/{library_id}")
        assert view.status_code == 200, view.text
        keys = [row["key"] for row in view.json()["sources"]]
        assert keys.count(f"notebook:{notebook['id']}") == 1
        assert index_file.read_bytes() == before


@pytest.mark.asyncio
async def test_unreadable_bound_notebook_fails_save_without_replacement(isolated, model):
    """The bound notebook's file damaged mid-flight: the next save keeps
    the same binding — a diagnosable 503, no replacement notebook minted,
    the corrupt file untouched — and restoring the file reads the same
    notebook id back for a clean retry."""
    import json as _json

    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        session_id = client.post(
            f"/api/study-libraries/{library_id}/conversations", json={}
        ).json()["session_id"]

    with _as(admin):
        _session, _turn, events = await _ask(_runtime(), session_id, "二分查找的前提？")
    assert _result(events)["status"] == "ok"

    with TestClient(_build_app(admin)) as client:
        saved = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert saved.status_code == 200, saved.text
        target = saved.json()["notebook_id"]

        with _as(admin):
            from deeptutor.services.notebook.service import get_notebook_manager

            manager = get_notebook_manager()
            damaged_file = manager.base_dir / f"{target}.json"
            good_bytes = damaged_file.read_bytes()
            assert good_bytes
            damaged_file.write_bytes(b'{"records": [')
            listed = {item.name for item in manager.base_dir.glob("*.json")}

        retry = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert retry.status_code == 503
        assert damaged_file.read_bytes() == b'{"records": ['
        assert {item.name for item in damaged_file.parent.glob("*.json")} == listed

        # The bound id is still reported — the read stays honest while
        # the file is damaged.
        reopened = client.get(f"/api/study-libraries/{library_id}/notes")
        assert reopened.status_code == 200
        body = reopened.json()
        assert body["notebook_id"] == target and body["unreadable"] is True

        with _as(admin):
            damaged_file.write_bytes(good_bytes)

        healed = client.get(f"/api/study-libraries/{library_id}/notes")
        assert healed.status_code == 200
        assert healed.json()["notebook_id"] == target
        assert healed.json()["records"]
        saved_again = client.post(
            f"/api/study-libraries/{library_id}/notes",
            json={"session_id": session_id, "request_id": str(uuid.uuid4())},
        )
        assert saved_again.status_code == 200
        assert saved_again.json()["notebook_id"] == target
