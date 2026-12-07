"""学习台资料库对话 — library-bound conversations over the real turn pipeline.

Everything below runs the production path: ``start_turn`` admission (binding,
immutability, access re-verification), the ``study_library`` capability
(retrieve → evidence ids → model → locate re-check → RESULT with structured
citations), persistence and re-read. Only the model call is doubled — the
stub sees the exact prompt the model would receive and answers with the
evidence ids it was actually handed.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from deeptutor.capabilities import study_library as cap_module
from deeptutor.services.session.turn_runtime import TurnRuntimeManager
from tests.api import test_study_library
from tests.api.test_study_library import (
    _admin,
    _as,
    _build_app,
    _import_pdf,
    _seed_qa_course,
)

# Re-exported fixture — pytest collects decorated names from the module
# namespace, so the shared isolation lands here under its own name.
isolated = test_study_library.isolated


async def _noop_async(*_args, **_kwargs):
    return None


@pytest.fixture(autouse=True)
def _title_off(monkeypatch):
    monkeypatch.setattr(TurnRuntimeManager, "_maybe_generate_session_title", _noop_async)


@pytest.fixture
def model(monkeypatch):
    """A scripted model double — ``answer`` pins the reply verbatim, ``cite``
    picks the evidence line containing the needle, ``calls`` records every
    prompt so a test can audit exactly what the model was handed."""
    state = {"calls": [], "answer": None, "cite": ""}

    async def _complete(config, prompt, *, system_prompt="", **_kwargs):
        state["calls"].append({"prompt": prompt, "system_prompt": system_prompt})
        if state["answer"] is not None:
            return state["answer"]
        # ``cite`` is a needle found anywhere in an evidence line — title,
        # locator or quote; the cited id is the marker that opened it.
        picked = None
        needle = state["cite"]
        if needle:
            at = prompt.find(needle)
            if at >= 0:
                earlier = re.findall(r"\[(ev\d+)\]", prompt[:at])
                picked = earlier[-1] if earlier else None
        if picked is None:
            markers = re.findall(r"\[(ev\d+)\]", prompt)
            picked = markers[0] if markers else None
        return f"依据本库证据回答 [[ev:{picked[2:]}]]。" if picked else "本库没有可用证据。"

    monkeypatch.setattr(cap_module, "complete_with_config", _complete)
    monkeypatch.setattr(cap_module, "get_llm_config", lambda: SimpleNamespace(model="stub-1"))
    return state


def _runtime():
    from deeptutor.services.session import get_session_store

    return TurnRuntimeManager(get_session_store())


async def _ask(runtime, session_id, content, **fields):
    # ``study_library_id`` is only present when the caller names it — on the
    # wire an explicit null is a clear-binding attempt, while an absent key
    # rides the stored preference.
    payload = {
        "type": "start_turn",
        "content": content,
        "session_id": session_id,
        "capability": None,
        "config": {},
        "language": "zh",
        "tools": [],
        "knowledge_bases": [],
        "attachments": [],
        **fields,
    }
    session, turn = await runtime.start_turn(payload)
    events = [event async for event in runtime.subscribe_turn(turn["id"], after_seq=0)]
    return session, turn, events


def _result(events):
    return next(e["metadata"] for e in events if e["type"] == "result")


def _done(events):
    return next(e for e in events if e["type"] == "done")


def _content(events):
    return "".join(e.get("content") or "" for e in events if e["type"] == "content")


# ── Conversation lifecycle ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_conversation_ask_cite_reopen_and_continue(isolated, model):
    """The full loop: create the bound conversation through the real entry,
    ask, see the cited slide 1 re-open through locate, re-read the saved
    turn, then continue — the stored binding carries the follow-up."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with TestClient(_build_app(admin)) as client:
        opened = client.post(f"/api/study-libraries/{library_id}/conversations", json={})
        assert opened.status_code == 200
        body = opened.json()
        assert body["created"] is True and body["library_id"] == library_id
        assert body["capability"] == "study_library"
        session_id = body["session_id"]

    with _as(admin):
        runtime = _runtime()
        _session, turn, events = await _ask(runtime, session_id, "二分查找的前提？")
        assert _done(events)["metadata"]["status"] == "completed"
        result = _result(events)
        assert result["status"] == "ok" and result["library_id"] == library_id
        cited = result["citations"]
        assert len(cited) == 1
        card = cited[0]
        assert card["kind"] == "course_material" and card["scope"] == "library"
        assert card["locator"]["kind"] == "point" and card["locator"]["page"] == 1
        assert card["point_id"] and card["version"] == deck.version
        assert card["material_id"] == deck.id
        assert "sorted" in card["quote"].lower()
        assert result["dropped_citations"] == []
        assert result["unresolved_citations"] == []
        # The model saw numbered server evidence, and only it.
        prompt = model["calls"][0]["prompt"]
        assert "[ev1]" in prompt and "二分查找" in prompt

        # The citation re-opens through the real locate seam after refresh —
        # exactly the identifiers the turn persisted on the assistant row.
        from deeptutor.services.session import get_session_store
        from deeptutor.services.study_retrieval import locate_source

        stored = await get_session_store().get_session_with_messages(session_id)
        assistant = next(m for m in stored["messages"] if m["role"] == "assistant")
        saved = next(e for e in assistant["events"] if e["type"] == "result")["metadata"]
        point_id = saved["citations"][0].get("point_id")

        reopened = await locate_source(
            library_id,
            card["source_key"],
            {"point_id": point_id, "material_id": card["material_id"], "version": card["version"]},
        )
        assert reopened["status"] == "ok"
        assert reopened["locator"]["page"] == 1
        assert reopened["citation"]["quote"] == card["quote"]

        # History listed under this library alone.
        with TestClient(_build_app(admin)) as client:
            rows = client.get(f"/api/study-libraries/{library_id}/conversations").json()[
                "conversations"
            ]
            assert [row["session_id"] for row in rows] == [session_id]

        # The follow-up rides the stored binding — no library id resent.
        _s2, _t2, events2 = await _ask(runtime, session_id, "那 sorted 是什么意思？")
        assert _done(events2)["metadata"]["status"] == "completed"
        assert _result(events2)["library_id"] == library_id
        # History reached the model as context — never as evidence.
        assert "user: 二分查找的前提？" in model["calls"][1]["prompt"]


@pytest.mark.asyncio
async def test_binding_is_immutable_and_capability_is_coupled(isolated, model):
    """The library scope is set once: a second id, a foreign capability or a
    bare ``study_library`` request are all refused at admission."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    other = None
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        other = get_course_service().create(name="第二门课")
    library_a = f"course:{course.id}"
    library_b = f"course:{other.id}"

    with _as(admin):
        runtime = _runtime()
        _session, turn, _events = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_a
        )
        session_id = turn["session_id"]

        # Same library keeps working.
        _s, _t, ok = await _ask(runtime, session_id, "继续问")
        assert _done(ok)["metadata"]["status"] == "completed"

        # A different library on the same conversation is a scope change.
        with pytest.raises(RuntimeError, match="separate conversation"):
            await _ask(runtime, session_id, "换库", study_library_id=library_b)

        # So is clearing the binding mid-conversation.
        with pytest.raises(RuntimeError, match="separate conversation"):
            await _ask(runtime, session_id, "脱离资料库", study_library_id="")

        # A bound conversation only runs its own capability.
        with pytest.raises(RuntimeError, match="only runs its own capability"):
            await _ask(runtime, session_id, "换个模式", capability="deep_solve")

        # A bare study_library turn without a binding is refused too.
        with pytest.raises(RuntimeError, match="needs a bound library"):
            await _ask(runtime, None, "游离请求", capability="study_library")

        # And course binding and library binding are mutually exclusive.
        with pytest.raises(RuntimeError, match="one course or one library"):
            await _ask(
                runtime,
                None,
                "双重归属",
                study_library_id=library_a,
                course_id=course.id,
            )


@pytest.mark.asyncio
async def test_unknown_library_and_gone_library(isolated, model):
    """A library that never existed or was deleted between turns reads as an
    understandable admission error, not a half-bound conversation."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with _as(admin):
        runtime = _runtime()
        with pytest.raises(RuntimeError, match="unavailable"):
            await _ask(runtime, None, "问", study_library_id="topic:no-such-topic")

        _session, turn, _events = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_id
        )
        session_id = turn["session_id"]
        # The course disappears — the next turn refuses at admission.
        from deeptutor.services.courses import get_course_service

        get_course_service().delete(course.id)
        with pytest.raises(RuntimeError, match="unavailable"):
            await _ask(runtime, session_id, "库没了")


@pytest.mark.asyncio
async def test_web_supplement_is_opt_in_and_one_shot(isolated, model, monkeypatch):
    """Default turns run zero searches; ``web: true`` runs exactly one — the
    submitted question — and its result is cited as a separately labelled
    scope with its URL, never persisted."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    queries: list[str] = []

    def fake_search(query: str, **_kwargs):
        queries.append(query)
        return {
            "provider": "stub",
            "search_results": [
                {
                    "title": "二分查找入门",
                    "url": "https://example.org/binary-search",
                    "snippet": "二分查找每次把有序区间减半",
                    "source": "stub",
                }
            ],
        }

    monkeypatch.setattr("deeptutor.services.search.web_search", fake_search)

    with _as(admin):
        runtime = _runtime()
        _s, turn, events = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_id
        )
        session_id = turn["session_id"]
        assert _done(events)["metadata"]["status"] == "completed"
        assert queries == [] and _result(events)["web"]["status"] == "off"

        model["cite"] = "二分查找入门"
        _s2, _t2, events2 = await _ask(
            runtime, session_id, "二分查找的前提？", config={"web": True}
        )
        result = _result(events2)
        assert queries == ["二分查找的前提？"]
        assert result["web"]["status"] == "ok"
        assert result["web"]["query"] == "二分查找的前提？"
        web_cite = next(c for c in result["citations"] if c["scope"] == "web")
        assert web_cite["url"] == "https://example.org/binary-search"
        assert web_cite["kind"] == "web_result"
        assert web_cite["locator"]["kind"] == "web"

        # One-shot: the supplement wrote nothing into the library.
        with TestClient(_build_app(admin)) as client:
            view = client.get(f"/api/study-libraries/{library_id}").json()
            assert view["links"] == []

        # A failing search still yields the turn, marked.
        def broken(_query: str, **_kwargs):
            raise RuntimeError("provider offline")

        monkeypatch.setattr("deeptutor.services.search.web_search", broken)
        model["cite"] = "sorted"
        _s3, _t3, events3 = await _ask(
            runtime, session_id, "二分查找的前提？", config={"web": True}
        )
        result3 = _result(events3)
        assert result3["web"]["status"] == "unavailable"
        assert result3["status"] == "ok"


@pytest.mark.asyncio
async def test_forged_and_withdrawn_citations_are_reported(isolated, model, monkeypatch):
    """An id the model invented lands in ``unresolved_citations``; a source
    withdrawn between retrieve and verify lands in ``dropped_citations``
    with its real status — only still-valid evidence stays in the answer."""
    admin = _admin()
    course, _deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    model["cite"] = "sorted"

    with _as(admin):
        runtime = _runtime()
        _s, turn, _events = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_id
        )
        session_id = turn["session_id"]

        # Forged id: the answer commits, the forgery is named.
        model["answer"] = "二分查找要求有序 [[ev99]]，见 [[ev1]]。"
        _s, _t, events = await _ask(runtime, session_id, "二分查找的前提？")
        result = _result(events)
        assert result["status"] == "ok"
        assert result["unresolved_citations"] == ["ev99"]
        assert [c["id"] for c in result["citations"]] == ["ev1"]

        # Withdrawal mid-turn: retrieve hands the deck over, the model cites
        # it and a second source, and by verify time the deck is gone — that
        # citation drops with its true state while the still-valid one keeps
        # the answer publishable.
        model["answer"] = "二分查找需要有序 [[ev:1]]，另见 [[ev:2]]。"
        import deeptutor.services.study_retrieval as retrieval

        real = retrieval.locate_source
        calls = {"n": 0}

        async def withdrawn(library_id_, source_key, citation):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"status": "missing", "reason": "not_found"}
            return await real(library_id_, source_key, citation)

        monkeypatch.setattr(retrieval, "locate_source", withdrawn)
        _s, _t, events = await _ask(runtime, session_id, "二分查找的前提？")
        result = _result(events)
        assert result["status"] == "ok"
        assert result["dropped_citations"]
        dropped = result["dropped_citations"][0]
        assert dropped["status"] == "missing"


@pytest.mark.asyncio
async def test_no_evidence_has_an_incomplete_result_and_terminal_reason(isolated, model):
    """A question nothing covers answers the gap deterministically — no
    model call, ``status: no_evidence``, empty citations — and the turn
    retains its reason in the result and the durable terminal status."""
    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with _as(admin):
        runtime = _runtime()
        _s, _t, events = await _ask(
            runtime, None, "光合作用在哪里进行？", study_library_id=library_id
        )
        assert _done(events)["metadata"]["status"] == "failed"
        result = _result(events)
        assert result["status"] == "no_evidence"
        assert result["outcome_kind"] == "no_evidence" and result["completed"] is False
        assert result["citations"] == []
        assert model["calls"] == []
        assert _content(events)


@pytest.mark.asyncio
async def test_old_kb_hits_are_verified_before_model_and_persistence(isolated, model, monkeypatch):
    import hashlib

    import pymupdf

    from deeptutor.multi_user.knowledge_access import current_kb_manager
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.rag.service import RAGService
    from deeptutor.services.session import get_session_store
    from deeptutor.services.study_retrieval import locate_source

    admin = _admin()
    course, deck, _ = _seed_qa_course(admin)
    old_excerpt = "Legacy calibration is sixteen."
    kb_name = "legacy-calibration"
    kb_ref = f"account:kb:{kb_name}"
    source_key = f"knowledge_base:{kb_ref}"
    library_id = f"kb:{kb_ref}"

    def pdf_bytes(second_page):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((60, 80), "First sheet")
            pdf.new_page().insert_text((60, 80), second_page)
            pdf.set_page_labels(
                [{"startpage": 0, "prefix": "Appendix-", "style": "D", "firstpagenum": 9}]
            )
            return pdf.tobytes()

    with _as(admin):
        manager = current_kb_manager()
        filename = manager.base_dir / kb_name / "raw" / "Sources.pdf"
        filename.parent.mkdir(parents=True)
        original_bytes = pdf_bytes(old_excerpt)
        filename.write_bytes(original_bytes)
        manager.config.setdefault("knowledge_bases", {})[kb_name] = {
            "path": kb_name,
            "status": "ready",
            "rag_provider": "llamaindex",
        }
        manager._save_config()
        get_course_service().attach_resource(course.id, kind="knowledge_base", ref_id=kb_ref)
        hit = {
            "source": str(filename),
            "title": filename.name,
            "content": old_excerpt,
            "page": "Appendix-10",
            "page_label": "Appendix-10",
        }

        async def search(*_args, **_kwargs):
            return {"sources": [dict(hit)]}

        monkeypatch.setattr(RAGService, "search", search)
        runtime = _runtime()
        question = "What is the calibration?"
        for edition in (original_bytes, pdf_bytes("Legacy calibration is thirty-seven.")):
            filename.write_bytes(edition)
            _, turn, events = await _ask(runtime, None, question, study_library_id=library_id)
            gap = _result(events)
            assert gap["status"] == "no_evidence"
            assert gap["gaps"] == ["kb_index_needs_refresh"]
            assert gap["citations"] == [] and model["calls"] == []
            stored = await get_session_store().get_session_with_messages(turn["session_id"])
            saved = next(row for row in stored["messages"] if row["role"] == "assistant")
            assert "重新索引" in saved["content"]
            assert old_excerpt not in saved["content"]
            assert not next(event for event in saved["events"] if event["type"] == "result")[
                "metadata"
            ]["citations"]
        historical = await locate_source(library_id, source_key, {"file": str(filename), "page": 2})
        assert (
            historical["status"] == "missing" and historical["reason"] == "kb_index_needs_refresh"
        )

        # A mixed selection continues with its verifiable course material. The
        # rejected KB passage cannot reach even the model prompt.
        _, _, mixed = await _ask(
            runtime, None, "二分查找的前提是什么？", study_library_id=f"course:{course.id}"
        )
        assert _result(mixed)["status"] == "ok"
        assert _result(mixed)["gaps"] == ["kb_index_needs_refresh"]
        assert _result(mixed)["citations"][0]["material_id"] == deck.id
        assert old_excerpt not in model["calls"][-1]["prompt"]

        stored_digest = hashlib.sha256(original_bytes).hexdigest()
        hit["source_digest"] = stored_digest
        _, _, replaced = await _ask(runtime, None, question, study_library_id=library_id)
        assert _result(replaced)["status"] == "no_evidence"
        assert len(model["calls"]) == 1
        filename.write_bytes(original_bytes)
        _, _, verified = await _ask(runtime, None, question, study_library_id=library_id)
        citation = _result(verified)["citations"][0]
        assert citation["digest"] == stored_digest and citation["quote"] == old_excerpt
        assert citation["locator"]["page"] == 2 and citation["file"] == filename.name


@pytest.mark.asyncio
async def test_select_narrows_the_verified_scope(isolated, model):
    """``select`` unchecks sources per turn — a question that needs the
    deselected deck reports the gap instead of answering from memory."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    deck_key = f"course_material:{deck.id}"

    with _as(admin):
        runtime = _runtime()
        _s, turn, _events = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_id
        )
        session_id = turn["session_id"]

        model["cite"] = "16.0"
        _s, _t, events = await _ask(
            runtime,
            session_id,
            "二分查找的前提？",
            config={"select": [f"course_material:{stats.id}"]},
        )
        result = _result(events)
        excluded = result["scope"]["excluded"]
        assert any(row.get("key") == deck_key for row in excluded)
        assert all(row.get("key") != deck_key for row in result["scope"]["included"])


@pytest.mark.asyncio
async def test_two_libraries_each_keep_their_own_answers(isolated, model):
    """The same question in the course library and a standalone topic
    library is two conversations, each citing only its own sources."""
    admin = _admin()
    course, deck, _stats = _seed_qa_course(admin)
    library_a = f"course:{course.id}"

    with _as(admin):
        from deeptutor.services.courses import get_course_service
        from deeptutor.services.study_library import create_library

        # Topic library B holds a *different* material with the opposite
        # claim about the same question.
        other = get_course_service().create(name="对照课")
        opposite = _import_pdf(
            admin,
            other.id,
            "异说.pdf",
            "二分查找不要求数组有序，可以原地交换。",
        )
        topic = await create_library(name="对照主题")
        library_b = topic["library_id"]
        from deeptutor.services.study_library import attach_library_source

        await attach_library_source(library_b, material_id=opposite.id, course_id=other.id)

        runtime = _runtime()
        model["cite"] = "sorted"
        _s, turn_a, events_a = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_a
        )
        result_a = _result(events_a)
        assert result_a["citations"][0]["locator"]["page"] == 1
        assert result_a["citations"][0]["material_id"] == deck.id

        model["cite"] = "不要求数组有序"
        _s, turn_b, events_b = await _ask(
            runtime, None, "二分查找的前提？", study_library_id=library_b
        )
        result_b = _result(events_b)
        assert result_b["citations"][0]["material_id"] == opposite.id
        assert "不要求数组有序" in result_b["citations"][0]["quote"]

        # Each library's list holds exactly its own conversation.
        with TestClient(_build_app(admin)) as client:
            rows_a = client.get(f"/api/study-libraries/{library_a}/conversations").json()[
                "conversations"
            ]
            rows_b = client.get(f"/api/study-libraries/{library_b}/conversations").json()[
                "conversations"
            ]
            assert [r["session_id"] for r in rows_a] == [turn_a["session_id"]]
            assert [r["session_id"] for r in rows_b] == [turn_b["session_id"]]


@pytest.mark.asyncio
async def test_withdrawn_only_source_never_publishes_its_claim(isolated, model, monkeypatch):
    """The source is detached while the model writes — by verify time the
    only citation fails, so the gap state is what commits: the claim itself
    is neither emitted nor persisted."""
    from deeptutor.capabilities import study_library as capability
    from deeptutor.services import study_library
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, deck, _stats = _seed_qa_course(admin)
    claim = "The array must be sorted."

    with _as(admin):
        created = await study_library.create_library(name="Synthetic scope")
        library_id = created["library_id"]
        attached = await study_library.attach_library_source(
            library_id, material_id=deck.id, course_id=course.id
        )
        row_id = attached["binding"]["link_id"]

        async def answer_after_withdrawal(_config, prompt, **_kwargs):
            await study_library.detach_library_source(library_id, row_id)
            return f"{claim} [[ev:1]]"

        monkeypatch.setattr(capability, "complete_with_config", answer_after_withdrawal)
        _s, turn, events = await _ask(
            _runtime(),
            None,
            "What must be true of the array?",
            study_library_id=library_id,
        )
        result = _result(events)
        assert result["status"] == "evidence_unavailable"
        assert result["dropped_citations"]
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        assert claim not in _content(events)
        assert claim not in json.dumps(saved, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("marker", [" [[ev:999]]", ""], ids=["invented-id", "no-id"])
async def test_unverified_answer_never_publishes_or_persists(isolated, model, marker):
    """An id this turn never issued, and an answer with no marker at all,
    both commit ``unverified_answer`` — the claim reaches neither the
    reader nor the saved history."""
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, _deck, _stats = _seed_qa_course(admin)
    claim = "The array must be sorted."

    with _as(admin):
        model["answer"] = f"{claim}{marker}"
        _s, turn, events = await _ask(
            _runtime(),
            None,
            "What must be true of the array?",
            study_library_id=f"course:{course.id}",
        )
        result = _result(events)
        assert result["status"] == "unverified_answer", result
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        assert claim not in _content(events)
        assert claim not in json.dumps(saved, ensure_ascii=False)


@pytest.mark.asyncio
async def test_conversations_include_the_course_bound_legacy_session(isolated):
    """A session that predates the desk binding but already carries this
    course's ``course_id`` preference is listed by the same history entry,
    once, next to the library-bound conversations — other courses' and
    unbound sessions stay out."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service
        from deeptutor.services.session import get_session_store

        course = get_course_service().create(name="Synthetic existing course")
        other = get_course_service().create(name="Other course")
        store = get_session_store()
        legacy = await store.create_session(title="Existing course history")
        await store.update_session_preferences(legacy["id"], {"course_id": course.id})
        await store.add_message(legacy["id"], role="user", content="Which sample?")
        await store.add_message(legacy["id"], role="assistant", content="Sample A.")
        other_course = await store.create_session(title="Other course history")
        await store.update_session_preferences(other_course["id"], {"course_id": other.id})
        unbound = await store.create_session(title="General history")

        bound = await store.create_session(title="Desk conversation")
        await store.update_session_preferences(
            bound["id"], {"study_library_id": f"course:{course.id}"}
        )

    with TestClient(_build_app(admin)) as client:
        url = f"/api/study-libraries/course:{course.id}/conversations"
        rows = client.get(url).json()["conversations"]
        ids = [row["session_id"] for row in rows]
        assert sorted(ids) == sorted([legacy["id"], bound["id"]])
        assert other_course["id"] not in ids and unbound["id"] not in ids
        by_id = {row["session_id"]: row for row in rows}
        assert by_id[legacy["id"]]["binding"] == "course"
        assert by_id[bound["id"]]["binding"] == "study_library"
        # Two reads of the merged list never repeat a row.
        again = client.get(url).json()["conversations"]
        assert [row["session_id"] for row in again] == ids

    # The same ids reopen with their messages through the session store —
    # the shared ``/api/sessions/{id}`` entry resolves them unchanged.
    with _as(admin):
        reopened = await get_session_store().get_session_with_messages(legacy["id"])
        assert len(reopened["messages"]) == 2


@pytest.mark.asyncio
async def test_mixed_claims_keep_only_what_verifies(isolated, model, monkeypatch):
    """Two claims in one answer; the deck behind the first is detached while
    the model writes. The claim that lost its basis is cut from the emitted
    content and the saved turn — the surviving claim keeps its verified
    citation, with the scope-change notice attached."""
    from deeptutor.capabilities import study_library as capability
    from deeptutor.services import study_library
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, deck, pdf = _seed_qa_course(admin)
    kept_claim = "The mean of the sample is 16."
    dropped_claim = "The array must be sorted."

    def marker(prompt: str, excerpt: str) -> int:
        fields = re.split(r"^\[ev(\d+)\]", prompt, flags=re.MULTILINE)
        return int(
            next(number for number, block in zip(fields[1::2], fields[2::2]) if excerpt in block)
        )

    with _as(admin):
        created = await study_library.create_library(name="Mixed scope")
        library_id = created["library_id"]
        attached = await study_library.attach_library_source(library_id, material_id=deck.id)
        deck_row = attached["binding"]["link_id"]
        await study_library.attach_library_source(library_id, material_id=pdf.id)

        async def two_claims(_config, prompt, **_kwargs):
            await study_library.detach_library_source(library_id, deck_row)
            return (
                f"{dropped_claim} [[ev:{marker(prompt, 'The array must be sorted')}]] "
                f"{kept_claim} [[ev:{marker(prompt, '16.0')}]]"
            )

        monkeypatch.setattr(capability, "complete_with_config", two_claims)
        _s, turn, events = await _ask(
            _runtime(),
            None,
            "Why must the array be sorted for binary search? 12、16、20 的平均数？",
            study_library_id=library_id,
        )
        result = _result(events)
        assert result["status"] == "ok", result
        assert dropped_claim not in _content(events)
        assert kept_claim in _content(events)
        assert result["dropped_citations"]
        assert all(c["material_id"] == pdf.id for c in result["citations"])
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        blob = json.dumps(saved, ensure_ascii=False)
        assert dropped_claim not in blob and kept_claim in blob


@pytest.mark.asyncio
async def test_forged_marker_does_not_ride_a_valid_one(isolated, model):
    """A claim whose only id was never issued is cut even when the sibling
    claim verifies — the valid marker cannot launder the forged one."""
    from deeptutor.services import study_library
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, deck, _pdf = _seed_qa_course(admin)
    good = "The array must be sorted."
    forged = "Binary search runs in constant time."

    with _as(admin):
        created = await study_library.create_library(name="One source")
        library_id = created["library_id"]
        await study_library.attach_library_source(
            library_id, material_id=deck.id, course_id=course.id
        )
        model["answer"] = f"{good} [[ev:1]] {forged} [[ev:999]]"
        _s, turn, events = await _ask(
            _runtime(), None, "What must be true?", study_library_id=library_id
        )
        result = _result(events)
        assert result["status"] == "ok", result
        assert good in _content(events) and forged not in _content(events)
        assert len(result["citations"]) == 1
        assert result["unresolved_citations"]
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        blob = json.dumps(saved, ensure_ascii=False)
        assert forged not in blob and good in blob


@pytest.mark.asyncio
async def test_followup_uses_prior_topic_with_fresh_evidence(isolated, model):
    """「为什么必须这样？」 carries no terms of its own — the turn takes the
    topic from this session's previous question, re-runs the same bounded
    retrieval, and cites the evidence that search actually produced."""
    admin = _admin()
    course, deck, _pdf = _seed_qa_course(admin)

    with _as(admin):
        runtime = _runtime()
        _s, turn, _e = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        _s2, _t2, events = await _ask(runtime, turn["session_id"], "为什么必须这样？")
        result = _result(events)
        assert result["status"] == "ok", result
        assert result["followup_topic"] == "二分查找的前提？"
        assert any(
            c["material_id"] == deck.id and c.get("version") == deck.version
            for c in result["citations"]
        )


@pytest.mark.asyncio
async def test_followup_after_deselect_stays_in_current_scope(isolated, model):
    """Same follow-up, but the deck is unchecked this turn — the expansion
    searches only the currently permitted sources and reports the gap
    instead of resurrecting the deselected source."""
    admin = _admin()
    course, deck, pdf = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with _as(admin):
        runtime = _runtime()
        _s, turn, _e = await _ask(runtime, None, "二分查找的前提？", study_library_id=library_id)
        _s2, _t2, events = await _ask(
            runtime,
            turn["session_id"],
            "为什么必须这样？",
            config={"select": [f"course_material:{pdf.id}"]},
        )
        result = _result(events)
        assert result["status"] == "no_evidence", result
        deck_key = f"course_material:{deck.id}"
        assert any(row.get("key") == deck_key for row in result["scope"]["excluded"])


@pytest.mark.asyncio
async def test_unrelated_question_does_not_inherit_topic(isolated, model):
    """A plainly new question with no anaphoric marker searches on its own
    text only — the prior topic must not pull it back onto old evidence."""
    admin = _admin()
    course, _deck, _pdf = _seed_qa_course(admin)

    with _as(admin):
        runtime = _runtime()
        _s, turn, _e = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        _s2, _t2, events = await _ask(runtime, turn["session_id"], "怎么计算圆的面积？")
        result = _result(events)
        assert result["status"] == "no_evidence", result
        assert "followup_topic" not in result


@pytest.mark.asyncio
async def test_followup_web_search_sends_only_the_visible_question(isolated, model, monkeypatch):
    """The web supplement never sees session history — even when the
    follow-up expands for the library search, the provider receives the
    user's visible question verbatim."""
    admin = _admin()
    course, _deck, _pdf = _seed_qa_course(admin)

    queries: list[str] = []

    def fake_search(query: str, **_kwargs):
        queries.append(query)
        return {
            "provider": "stub",
            "search_results": [
                {
                    "title": "Binary search explained",
                    "url": "https://example.org/bs",
                    "snippet": "The array must be sorted",
                    "source": "stub",
                }
            ],
        }

    monkeypatch.setattr("deeptutor.services.search.web_search", fake_search)

    with _as(admin):
        runtime = _runtime()
        _s, turn, _e = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        _s2, _t2, events = await _ask(
            runtime,
            turn["session_id"],
            "为什么必须这样？",
            config={"web": True},
        )
        result = _result(events)
        assert result["status"] == "ok", result
        assert queries == ["为什么必须这样？"]
        assert result["web"]["status"] == "ok"
        assert result["web"]["query"] == "为什么必须这样？"


@pytest.mark.asyncio
@pytest.mark.parametrize("place", ["first", "middle"])
async def test_unmarked_paragraph_never_borrows_a_citation(isolated, model, place):
    """A marker only vouches for its own paragraph — an unmarked paragraph
    before or between cited ones is cut rather than published under a
    neighbour's verified id."""
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, _deck, _pdf = _seed_qa_course(admin)
    valid_start = "The candidates are compared in a sorted array [[ev:1]]."
    invalid = "The course requires exactly 73 sample observations."
    valid_end = "The array must be sorted before binary search [[ev:1]]."
    paragraphs = [invalid, valid_end] if place == "first" else [valid_start, invalid, valid_end]
    model["answer"] = "\n\n".join(paragraphs)

    with _as(admin):
        _s, turn, events = await _ask(
            _runtime(),
            None,
            "What is the condition for searching?",
            study_library_id=f"course:{course.id}",
        )
        result = _result(events)
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        assert invalid not in _content(events)
        assert invalid not in result["response"]
        assert invalid not in json.dumps(saved, ensure_ascii=False)


@pytest.mark.asyncio
async def test_trailing_punctuation_is_not_a_claim(isolated, model):
    """A sentence-ending mark after a verified marker displays unchanged —
    it is not treated as an unbacked claim and triggers no scope notice."""
    admin = _admin()
    course, _deck, _pdf = _seed_qa_course(admin)
    text = "二分查找要求数组先排序 [[ev:1]]。"
    model["answer"] = text

    with _as(admin):
        _s, _t, events = await _ask(
            _runtime(),
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        result = _result(events)
        assert result["status"] == "ok"
        assert result.get("removed_segments", 0) == 0
        assert result["response"] == text


@pytest.mark.asyncio
async def test_bare_topic_noun_is_a_new_question_not_a_followup(isolated, model):
    """「光合作用？」is short but names its own topic — it is a new
    question that searches on its own text, not an anaphoric follow-up."""
    admin = _admin()
    course, deck, _pdf = _seed_qa_course(admin)
    model["cite"] = "The array must be sorted"

    with _as(admin):
        runtime = _runtime()
        _s, turn, events = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        assert _result(events)["citations"][0]["material_id"] == deck.id
        _s2, _t2, events = await _ask(runtime, turn["session_id"], "光合作用？")
        result = _result(events)
        assert result["status"] == "no_evidence"
        assert not result["citations"]
        assert "followup_topic" not in result


@pytest.mark.asyncio
async def test_chained_followups_keep_the_confirmed_topic(isolated, model):
    """Two anaphoric follow-ups in a row still anchor to the last explicit
    question — the previous follow-up itself is never promoted to topic."""
    admin = _admin()
    course, deck, _pdf = _seed_qa_course(admin)
    model["cite"] = "The array must be sorted"

    with _as(admin):
        runtime = _runtime()
        _s, turn, first = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        _s2, _t2, second = await _ask(runtime, turn["session_id"], "为什么必须这样？")
        _s3, _t3, third = await _ask(runtime, turn["session_id"], "那还有呢？")
        results = [_result(e) for e in (first, second, third)]
        assert all(r["citations"][0]["material_id"] == deck.id for r in results[:2])
        assert results[2]["status"] == "ok"
        assert results[2]["followup_topic"] == "二分查找的前提？"
        assert any(c.get("version") == deck.version for c in results[2]["citations"])


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["unordered", "ordered"])
async def test_uncited_list_item_never_borrows_the_next_items_marker(isolated, model, style):
    """Each Markdown list item is its own claim — an uncited item is cut
    while the cited sibling keeps both its marker and its list syntax."""
    from deeptutor.services.session import get_session_store

    admin = _admin()
    course, _deck, _pdf = _seed_qa_course(admin)
    unsupported = "This class requires 73 measured samples for each calculation."
    supported = "Binary search requires a sorted array."
    if style == "unordered":
        answer = f"- {unsupported}\n- {supported} [[ev:1]]"
    else:
        answer = f"1. {unsupported}\n2. {supported} [[ev:1]]"
    model["answer"] = answer

    with _as(admin):
        _s, turn, events = await _ask(
            _runtime(),
            None,
            "Why do we need a sorted array for binary search?",
            study_library_id=f"course:{course.id}",
        )
        result = _result(events)
        saved = await get_session_store().get_session_with_messages(turn["session_id"])
        assert result["status"] == "ok", result
        assert supported in result["response"]
        assert unsupported not in result["response"]
        assert unsupported not in _content(events)
        assert unsupported not in json.dumps(saved, ensure_ascii=False)


@pytest.mark.asyncio
async def test_entity_name_question_is_not_an_anaphora(isolated, model):
    """「巴塞罗那属于哪个国家？」 — the 那 inside an entity name is not a
    referent; the new question searches its own text and shows the gap."""
    admin = _admin()
    course, deck, _pdf = _seed_qa_course(admin)
    model["cite"] = "The array must be sorted"

    with _as(admin):
        runtime = _runtime()
        _s, turn, first = await _ask(
            runtime,
            None,
            "二分查找的前提？",
            study_library_id=f"course:{course.id}",
        )
        assert _result(first)["citations"][0]["material_id"] == deck.id
        _s2, _t2, events = await _ask(runtime, turn["session_id"], "巴塞罗那属于哪个国家？")
        result = _result(events)
        assert result["status"] == "no_evidence"
        assert not result["citations"]
        assert "followup_topic" not in result


@pytest.mark.asyncio
async def test_unrelated_claim_is_withheld_and_mixed_source_and_interpretation_survive_reopening(
    isolated, model
):
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.session import get_session_store

    admin = _admin()
    source = "冰面的摩擦力会影响小车停止的距离。"
    invented = "课文要求上课时必须穿红色外套。"
    explanation = "冰面的摩擦力会改变小车滑行的距离。"
    with _as(admin):
        course = get_course_service().create(name="小车实验")
        material = _import_pdf(admin, course.id, "滑行实验.pdf", source)
        scope = f"course:{course.id}"
        model["answer"] = invented + " [[ev:1]]"
        _, _, events = await _ask(
            _runtime(), None, "小车停止的距离和摩擦力有什么关系？", study_library_id=scope
        )
        unavailable = _result(events)
        assert unavailable["reason_code"] == "unverified_answer"
        assert unavailable["completed"] is False and invented not in _content(events)
        model["answer"] = f"{source} [[ev:1]]\n\n{invented} [[ev:1]]\n\n{explanation} [[ev:1]]"
        sid, _, events = await _ask(
            _runtime(), None, "小车停止的距离和摩擦力有什么关系？", study_library_id=scope
        )
        result = _result(events)
        assert result["status"] == "ok" and result["removed_segments"] == 1
        assert invented not in result["response"] and invented not in _content(events)
        assert [s["basis"] for s in result["answer_segments"]] == [
            "verbatim",
            "model_interpretation",
        ]
        assert result["citations"][0]["version"] == material.version
        stored = await get_session_store().get_session_with_messages(sid["id"])
        assistant = next(m for m in stored["messages"] if m["role"] == "assistant")
        persisted = next(e["metadata"] for e in assistant["events"] if e["type"] == "result")
        assert persisted["answer_segments"] == result["answer_segments"]
        content = next(
            e["metadata"]
            for e in events
            if e["type"] == "content" and e["content"] == result["response"]
        )
        assert content["library_id"] == scope
        assert content["answer_segments"] == persisted["answer_segments"]
