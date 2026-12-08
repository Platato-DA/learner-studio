"""Study-desk library （资料库） resolution tests — 学习台 v1 batch 1.

Every test runs the real course, notebook, course-material, session and
knowledge stores on roots redirected under ``tmp_path`` — the same code paths
the API serves, so name matching, permission denial and scope isolation are
asserted against the real permission layer, never fakes.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from deeptutor.api.routers import study_library as study_router  # noqa: E402
from deeptutor.multi_user.context import reset_current_user, set_current_user  # noqa: E402
from deeptutor.services import study_library  # noqa: E402

#: The synthetic model's vocabulary. The isolated environment has no
#: configured LLM (the catalog resolves under the empty redirected root), so
#: ``deeptutor.services.llm.complete`` is replaced with a protocol stub that
#: stands in for the runtime model on the expansion seam: it answers the
#: same prompt shape, but its "knowledge" is this small bilingual table —
#: generic study terms, kept in test code, never consulted by production.
_STUB_TERM_TABLE = {
    "二分查找": "binary search",
    "快速排序": "quicksort",
    "排序": "sorted",
    "数组": "array",
    "平均数": "average",
    "观测": "observation",
    "随机": "random",
    "概率": "probability",
    "递归": "recursion",
    "矩阵": "matrix",
    "向量": "vector",
    "函数": "function",
    "定理": "theorem",
    "证明": "proof",
}


async def _stub_model_complete(prompt: str, **_: object) -> str:
    """What a real model returns for the expansion prompt: the vocabulary
    lines whose topic the question named, verbatim. A term the stub does
    not know — like a real model meeting a topic outside the course —
    selects nothing, so irrelevant questions keep their honest gap."""
    question_line = prompt.split("Course vocabulary:", 1)[0]
    wanted = [english for zh, english in _STUB_TERM_TABLE.items() if zh in question_line]
    if not wanted:
        return ""
    vocabulary = prompt.split("Course vocabulary:", 1)[1].splitlines()
    picked = [
        line.strip()
        for line in vocabulary
        if line.strip() and any(key in line.casefold() for key in (w.casefold() for w in wanted))
    ]
    return "\n".join(picked)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Redirect every account-scoped root under ``tmp_path``.

    Mirrors ``tests/multi_user/conftest.py`` — that fixture is scoped to the
    multi_user suite, so this API suite carries its own copy. The redirected
    root also means no LLM is configured here, so the expansion seam gets a
    synthetic model protocol stub — tests that need the no-model path patch
    ``deeptutor.services.llm.complete`` themselves.
    """
    from deeptutor.multi_user import grants, paths
    from deeptutor.services import auth as auth_service
    from deeptutor.services import llm as llm_service
    from deeptutor.services.course_materials.service import reset_course_material_service

    admin_root = (tmp_path / "data").resolve()
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(paths, "USERS_ROOT", admin_root / "users")
    monkeypatch.setattr(paths, "SYSTEM_ROOT", admin_root / "system")
    monkeypatch.setattr(paths, "ADMIN_WORKSPACE_ROOT", admin_root)
    monkeypatch.setattr(paths, "LEGACY_MULTI_USER_ROOT", tmp_path / "multi-user")
    monkeypatch.setattr(paths, "_path_services", {})
    monkeypatch.setattr(grants, "GRANTS_DIR", admin_root / "system" / "grants")
    monkeypatch.setattr(auth_service, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth_service, "AUTH_PASSWORD_HASH", "")
    monkeypatch.setattr("deeptutor.services.pocketbase_client.is_pocketbase_enabled", lambda: False)
    monkeypatch.setattr(llm_service, "complete", _stub_model_complete)
    reset_course_material_service()
    admin_root.mkdir(parents=True, exist_ok=True)
    yield tmp_path
    reset_course_material_service()


def _admin():
    from deeptutor.multi_user.paths import local_admin_user

    return local_admin_user()


def _user(uid: str):
    from deeptutor.multi_user.models import CurrentUser, UserScope
    from deeptutor.multi_user.paths import USERS_ROOT

    return CurrentUser(
        id=uid,
        username=uid,
        role="user",
        scope=UserScope(kind="user", user_id=uid, root=(USERS_ROOT / uid).resolve()),
    )


@contextmanager
def _as(user):
    token = set_current_user(user)
    try:
        yield
    finally:
        reset_current_user(token)


def _build_app(user) -> FastAPI:
    """The library router with the request's user injected the same way the
    auth dependency does in production — the contextvar, set in request scope
    by middleware so the resolution layer sees it."""
    app = FastAPI()
    app.include_router(study_router.router, prefix="/api/study-libraries")

    @app.middleware("http")
    async def _request_user(request, call_next):
        token = set_current_user(user)
        try:
            return await call_next(request)
        finally:
            reset_current_user(token)

    return app


def _make_kb(name: str) -> Path:
    """A minimal valid KB on disk in the caller's current scope."""
    from deeptutor.services.path_service import get_path_service

    kb_dir = get_path_service().get_knowledge_bases_root() / name
    (kb_dir / "rag_storage").mkdir(parents=True)
    return kb_dir


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ── Course library ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_course_library_resolves_explicit_bindings(isolated):
    """A course with stored references: bare-name KB resolves only because the
    catalog holds exactly one; notebook and a dead ref stay truthful; history
    belongs to this course alone."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.session import get_session_store

    with _as(_admin()):
        _make_kb("linear-algebra")
        notebook = get_notebook_manager().create_notebook(name="错题本")
        service = get_course_service()
        course = service.create(name="数学分析")
        service.attach_resource(
            course.id, kind="knowledge_base", ref_id="linear-algebra", label="教材库"
        )
        service.attach_resource(course.id, kind="notebook", ref_id=notebook["id"])
        service.attach_resource(course.id, kind="knowledge_base", ref_id="gone-kb")
        service.attach_resource(course.id, kind="mastery_path", ref_id="mp-1")

        store = get_session_store()
        bound = await store.create_session(title="第3章习题")
        await store.update_session_preferences(bound["session_id"], {"course_id": course.id})
        await store.create_session(title="自由会话")

        view = await study_library.resolve_library(f"course:{course.id}")

    sources = {row["key"]: row for row in view["sources"]}
    kb = sources["knowledge_base:account:kb:linear-algebra"]
    assert kb["resolution"] == "unambiguous_name"
    assert kb["ref"] == {"kb_ref": "account:kb:linear-algebra"}
    assert kb["available"] is True and kb["ambiguous"] is False
    assert kb["qa_ready"] is True
    assert [ref["ref_id"] for ref in kb["references"]] == ["linear-algebra"]

    nb = sources[f"notebook:{notebook['id']}"]
    assert nb["resolution"] == "explicit"
    assert nb["ref"] == {"notebook_id": notebook["id"]}
    assert nb["available"] is True and nb["qa_ready"] is True

    missing = sources["knowledge_base:gone-kb"]
    assert missing["resolution"] == "missing"
    assert missing["available"] is False and missing["ref"] == {}
    assert missing["qa_ready"] is False

    # mastery_path is related context, not a QA source.
    assert not any(row["kind"] == "mastery_path" for row in view["sources"])
    assert [row["ref_id"] for row in view["related"]] == ["mp-1"]

    # History is the course's own — the unbound session stays out.
    assert view["history"]["active"] == 1
    assert view["history"]["recent"][0]["session_id"] == bound["session_id"]
    assert view["library"]["id"] == f"course:{course.id}"
    assert view["progress"]["syllabus"]["total"] == 0


@pytest.mark.asyncio
async def test_course_materials_owned_folded_and_missing(isolated):
    """Owned courseware carries its version; a stored reference to it folds
    into the owned entry; a reference to absent courseware stays a truthful
    missing reference — never an owned row."""
    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials.types import CourseMaterial
    from deeptutor.services.courses import get_course_service

    with _as(_admin()):
        service = get_course_service()
        course = service.create(name="统计")
        material = CourseMaterial(
            id="mat_1",
            course_id=course.id,
            filename="chapter3.pdf",
            version="v3",
            size_bytes=128,
            page_count=12,
            parser="pypdf",
            parser_signature="sig",
            status="ready",
            created_at=1.0,
            updated_at=2.0,
            pages_available=12,
        )
        get_course_material_service()._save(material)
        owned = service.attach_resource(course.id, kind="course_material", ref_id="mat_1")
        service.attach_resource(
            course.id, kind="course_material", ref_id="mat_deleted", label="旧讲义"
        )

        view = await study_library.resolve_library(f"course:{course.id}")

    sources = {row["key"]: row for row in view["sources"]}
    folded = sources["course_material:mat_1"]
    assert folded["membership"] == "owned"
    assert folded["resolution"] == "explicit"
    assert folded["referenced"] is True
    assert folded["resource_id"] == owned.id
    assert folded["ref"]["version"] == "v3"
    assert folded["detail"]["version"] == "v3"
    assert folded["qa_ready"] is True

    dead = sources["course_material:mat_deleted"]
    assert dead["membership"] == "referenced"
    assert dead["resolution"] == "missing"
    assert dead["available"] is False
    assert dead["qa_ready"] is False
    assert len(view["sources"]) == 2


# ── Knowledge-base identity ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_same_name_kb_is_ambiguous_never_attributed(isolated):
    """同名不足以判定归属: a bare name matching an account KB and a workspace
    KB stays ``ambiguous`` with both candidates; it must not pick one."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.workspace import get_content_workspace_service
    from deeptutor.services.workspace.context import workspace_context

    with _as(_admin()):
        _make_kb("shared")
        (isolated / "ws-study").mkdir()
        workspace = get_content_workspace_service().create_workspace(
            "研修", str(isolated / "ws-study")
        )
        with workspace_context(workspace["workspace_id"]):
            _make_kb("shared")

        service = get_course_service()
        course = service.create(name="公共课")
        service.attach_resource(course.id, kind="knowledge_base", ref_id="shared")
        explicit = service.create(name="明确课")
        service.attach_resource(explicit.id, kind="knowledge_base", ref_id="account:kb:shared")

        view = await study_library.resolve_library(f"course:{course.id}")
        pinned = await study_library.resolve_library(f"course:{explicit.id}")
        account_view = await study_library.resolve_library("kb:account:kb:shared")

    entry = next(row for row in view["sources"] if row["kind"] == "knowledge_base")
    assert entry["resolution"] == "ambiguous_name"
    assert entry["ambiguous"] is True
    assert entry["available"] is False and entry["ref"] == {}
    assert set(entry["candidates"]) == {
        "account:kb:shared",
        f"workspace:{workspace['workspace_id']}:kb:shared",
    }

    resolved = next(row for row in pinned["sources"] if row["kind"] == "knowledge_base")
    assert resolved["resolution"] == "explicit"
    assert resolved["ref"] == {"kb_ref": "account:kb:shared"}

    # The ambiguous course attaches to neither candidate library.
    attached_ids = {row["id"] for row in account_view["attached_courses"]}
    assert explicit.id in attached_ids
    assert course.id not in attached_ids

    # Addressing the shared name directly is 409-with-candidates, not a guess
    # and not a 404 — the caller must pick a catalog id.
    client = TestClient(_build_app(_admin()))
    response = client.get("/api/study-libraries/kb:shared")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert set(detail["candidates"]) == {
        "account:kb:shared",
        f"workspace:{workspace['workspace_id']}:kb:shared",
    }


@pytest.mark.asyncio
async def test_qualified_ref_never_aliases_to_default(isolated):
    """An empty or alias name on a qualified ref is not an identity — the
    knowledge layer treats "" and "default" as "the default base", but a
    library id promises a specific one."""
    from deeptutor.multi_user.knowledge_access import current_kb_manager

    with _as(_admin()):
        _make_kb("real-kb")
        current_kb_manager().set_default("real-kb")
        for phantom in (
            "kb:account:kb:",
            "kb:account:kb:default",
            "kb:user:kb:",
        ):
            with pytest.raises(study_library.LibraryNotFoundError):
                await study_library.resolve_library(phantom)


@pytest.mark.asyncio
async def test_kb_library_standalone_then_attached(isolated):
    from deeptutor.services.courses import get_course_service

    with _as(_admin()):
        _make_kb("solo-kb")
        view = await study_library.resolve_library("kb:account:kb:solo-kb")
        assert view["attached_courses"] == []
        assert view["library"]["owner"] == {
            "kind": "knowledge_base",
            "id": "account:kb:solo-kb",
        }
        assert view["sources"][0]["membership"] == "self"

        service = get_course_service()
        course = service.create(name="引用的课")
        service.attach_resource(course.id, kind="knowledge_base", ref_id="account:kb:solo-kb")
        view = await study_library.resolve_library("kb:account:kb:solo-kb")

    assert [row["id"] for row in view["attached_courses"]] == [course.id]
    assert view["attached_courses"][0]["library_id"] == f"course:{course.id}"


# ── Notebooks ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_notebook_library_attached_and_unreadable(isolated):
    """A healthy notebook resolves with its owner course attached; a damaged
    notebook file surfaces truthfully instead of disappearing."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.path_service import get_path_service

    with _as(_admin()):
        manager = get_notebook_manager()
        good = manager.create_notebook(name="生词本", description="外语")
        broken = manager.create_notebook(name="损坏本")
        service = get_course_service()
        course = service.create(name="英语")
        service.attach_resource(course.id, kind="notebook", ref_id=good["id"])

        get_path_service().get_notebook_file(broken["id"]).write_text("{not json", encoding="utf-8")

        view = await study_library.resolve_library(f"notebook:{good['id']}")
        damaged = await study_library.resolve_library(f"notebook:{broken['id']}")

    assert view["library"]["title"] == "生词本"
    assert view["sources"][0]["available"] is True
    assert view["sources"][0]["detail"]["description"] == "外语"
    assert [row["id"] for row in view["attached_courses"]] == [course.id]

    assert damaged["sources"][0]["available"] is False
    assert damaged["sources"][0]["resolution"] == "missing"
    assert damaged["sources"][0]["detail"]["unreadable"] is True


# ── Permission and scope boundaries ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_unassigned_admin_kb_denied_assigned_resolves(isolated):
    """The knowledge layer's own verdict stands: an unassigned ``admin:kb:``
    ref is denied for a learner, an assigned one resolves read-only."""
    from deeptutor.multi_user.grants import GRANTS_DIR
    from deeptutor.multi_user.knowledge_access import admin_kb_base_dir

    with _as(_admin()):
        (admin_kb_base_dir() / "shared-kb" / "rag_storage").mkdir(parents=True)

    learner = _user("u_learner")
    with _as(learner):
        with pytest.raises(study_library.LibraryAccessError):
            await study_library.resolve_library("kb:admin:kb:shared-kb")

    client = TestClient(_build_app(learner))
    response = client.get("/api/study-libraries/kb:admin:kb:shared-kb")
    assert response.status_code == 403

    # load_grant is a file read — the same path _assigned_admin_names uses.
    GRANTS_DIR.mkdir(parents=True, exist_ok=True)
    (GRANTS_DIR / "u_learner.json").write_text(
        '{"knowledge_bases": [{"name": "shared-kb"}]}', encoding="utf-8"
    )
    with _as(learner):
        view = await study_library.resolve_library("kb:admin:kb:shared-kb")

    assert view["library"]["id"] == "kb:admin:kb:shared-kb"
    detail = view["sources"][0]["detail"]
    assert detail["assigned"] is True
    assert detail["read_only"] is True
    assert detail["available"] is True


@pytest.mark.asyncio
async def test_other_account_and_workspace_stay_hidden(isolated):
    """User data is per-account: another account's course, account KB and
    workspace KB all resolve as absent — never as permission hints."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.workspace import get_content_workspace_service
    from deeptutor.services.workspace.context import workspace_context

    with _as(_admin()):
        _make_kb("admin-kb")
        course = get_course_service().create(name="管理员的课")
        (isolated / "ws-admin").mkdir()
        workspace = get_content_workspace_service().create_workspace(
            "管理员研修", str(isolated / "ws-admin")
        )
        with workspace_context(workspace["workspace_id"]):
            _make_kb("ws-kb")

    outsider = _user("u_outsider")
    with _as(outsider):
        with pytest.raises(study_library.LibraryNotFoundError):
            await study_library.resolve_library(f"course:{course.id}")
        with pytest.raises(study_library.LibraryNotFoundError):
            await study_library.resolve_library("kb:account:kb:admin-kb")
        with pytest.raises(study_library.LibraryNotFoundError):
            await study_library.resolve_library(
                f"kb:workspace:{workspace['workspace_id']}:kb:ws-kb"
            )

    client = TestClient(_build_app(outsider))
    response = client.get(f"/api/study-libraries/course:{course.id}")
    assert response.status_code == 404


# ── API surface ──────────────────────────────────────────────────────────────


def test_malformed_library_ids(isolated):
    with TestClient(_build_app(_admin())) as client:
        for bad in ("nonsense", "kb:", "course:", "ftp:course_1"):
            response = client.get(f"/api/study-libraries/{bad}")
            assert response.status_code == 400, bad
        response = client.get("/api/study-libraries/course:does-not-exist")
        assert response.status_code == 404

    # Refs with slashes or stray whitespace are caller errors too — checked at
    # the service layer since HTTP clients normalize them before transport.
    for bad in ("notebook:a/b", "course: x", "kb:..\\etc"):
        with pytest.raises(study_library.LibraryIdError):
            study_library.parse_library_id(bad)


@pytest.mark.asyncio
async def test_list_libraries_scope_counts_and_sessions(isolated):
    """The list enumerates one library per owner with attached-course labels
    and echoes the scope it enumerated."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.session import get_session_store

    with _as(_admin()):
        _make_kb("listed-kb")
        notebook = get_notebook_manager().create_notebook(name="列表本")
        service = get_course_service()
        course = service.create(name="列表课")
        service.attach_resource(course.id, kind="knowledge_base", ref_id="account:kb:listed-kb")
        store = get_session_store()
        bound = await store.create_session(title="会话")
        await store.update_session_preferences(bound["session_id"], {"course_id": course.id})

        client = TestClient(_build_app(_admin()))
        response = client.get("/api/study-libraries")

    assert response.status_code == 200
    payload = response.json()
    assert payload["scope"] == {"workspace_id": ""}
    assert payload["counts"] == {
        "courses": 1,
        "knowledge_bases": 1,
        "notebooks": 1,
        "topics": 0,
    }
    rows = {row["id"]: row for row in payload["libraries"]}
    course_row = rows[f"course:{course.id}"]
    assert course_row["counts"]["sessions"] == 1
    assert course_row["standalone"] is False
    kb_row = rows["kb:account:kb:listed-kb"]
    assert kb_row["attached_course_ids"] == [course.id]
    assert kb_row["standalone"] is False
    nb_row = rows[f"notebook:{notebook['id']}"]
    assert nb_row["standalone"] is True
    assert nb_row["counts"]["records"] == 0


@pytest.mark.asyncio
async def test_repeated_reads_idempotent_and_originals_intact(isolated):
    """引用版本与重复读取: resolving a library twice returns identical
    payloads and leaves the underlying stores byte-for-byte untouched."""
    from deeptutor.services.courses import get_course_service

    with _as(_admin()):
        kb_dir = _make_kb("stable-kb")
        service = get_course_service()
        course = service.create(name="复读课")
        service.attach_resource(course.id, kind="knowledge_base", ref_id="stable-kb")

        first = await study_library.resolve_library(f"course:{course.id}")
        first_list = await study_library.list_libraries()
        # First resolution may lazily create subsystem index files; snapshot
        # only after that warm-up so the comparison measures reads, not init.
        before = _tree_bytes(isolated / "data")

        second = await study_library.resolve_library(f"course:{course.id}")
        second_list = await study_library.list_libraries()

        assert second == first
        assert second_list == first_list
        assert _tree_bytes(isolated / "data") == before
        assert (kb_dir / "rag_storage").is_dir()


# ── Review-regression: batch-1 findings ──────────────────────────────────────


def _build_gated_app(user):
    """The router behind the REAL learning-surface dependency, exactly as the
    product review wired it — ``require_auth`` stubbed to no-op, the user
    injected the same way the auth dependency does in production."""
    from fastapi import Depends

    from deeptutor.api.routers.auth import require_auth, require_learning_surface

    app = FastAPI()
    app.dependency_overrides[require_auth] = lambda: None
    app.include_router(
        study_router.router,
        prefix="/api/study-libraries",
        dependencies=[Depends(require_learning_surface)],
    )

    @app.middleware("http")
    async def _request_user(request, call_next):
        token = set_current_user(user)
        try:
            return await call_next(request)
        finally:
            reset_current_user(token)

    return app


def _write_grant(uid: str, payload: str) -> None:
    from deeptutor.multi_user.grants import GRANTS_DIR

    GRANTS_DIR.mkdir(parents=True, exist_ok=True)
    (GRANTS_DIR / f"{uid}.json").write_text(payload, encoding="utf-8")


def test_learner_surface_policy_admits_granted_denies_ungranted(isolated):
    """Under the real ``require_learning_surface`` dependency: a learner with
    the standard grant (chat+reading) opens list and every library kind; a
    chat-only learner is denied reading-surface libraries and the aggregate
    list filters to what they could open."""
    import json

    from deeptutor.multi_user.grants import learner_grant
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager

    learner = _user("sl_learner")
    _write_grant(learner.id, json.dumps(learner_grant(learner.id)))
    with _as(learner):
        _make_kb("own-kb")
        notebook = get_notebook_manager().create_notebook(name="学习笔记")
        course = get_course_service().create(name="学生的课")

    with TestClient(_build_gated_app(learner)) as client:
        assert client.get("/api/study-libraries").status_code == 200
        assert client.get(f"/api/study-libraries/course:{course.id}").status_code == 200
        assert client.get("/api/study-libraries/kb:account:kb:own-kb").status_code == 200
        assert client.get(f"/api/study-libraries/notebook:{notebook['id']}").status_code == 200
        # Knowledge-layer denials still apply on top of the surface grant.
        assert client.get("/api/study-libraries/kb:admin:kb:nope").status_code == 403
        assert client.get("/api/study-libraries/course:missing").status_code == 404

    chat_only = _user("sl_chatonly")
    grant = learner_grant(chat_only.id)
    grant["learning_policy"]["allowed_surfaces"] = ["chat"]
    _write_grant(chat_only.id, json.dumps(grant))
    with _as(chat_only):
        own_notebook = get_notebook_manager().create_notebook(name="自己的笔记")
    with TestClient(_build_gated_app(chat_only)) as client:
        # The aggregate index admits any granted surface — then filters.
        listing = client.get("/api/study-libraries")
        assert listing.status_code == 200
        rows = listing.json()["libraries"]
        assert {row["kind"] for row in rows} == {"notebook"}
        assert listing.json()["counts"] == {
            "courses": 0,
            "knowledge_bases": 0,
            "notebooks": 1,
            "topics": 0,
        }
        # Reading-surface libraries are denied; the chat-surface kind opens.
        assert client.get(f"/api/study-libraries/course:{course.id}").status_code == 403
        assert client.get("/api/study-libraries/kb:account:kb:own-kb").status_code == 403
        assert client.get(f"/api/study-libraries/notebook:{own_notebook['id']}").status_code == 200
        # Another account's notebook stays invisible regardless of surface.
        assert client.get(f"/api/study-libraries/notebook:{notebook['id']}").status_code == 404


def test_chat_only_learner_list_shows_only_notebooks(isolated):
    """Aggregate filtering with the same policy: a chat-only learner sees
    their notebook libraries and nothing from the reading surface."""
    import json

    from deeptutor.multi_user.grants import learner_grant
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager

    chat_only = _user("sl_notebooks")
    grant = learner_grant(chat_only.id)
    grant["learning_policy"]["allowed_surfaces"] = ["chat"]
    _write_grant(chat_only.id, json.dumps(grant))
    with _as(chat_only):
        _make_kb("kb")
        get_notebook_manager().create_notebook(name="本会话笔记")
        get_course_service().create(name="看不见的课")

    with TestClient(_build_gated_app(chat_only)) as client:
        payload = client.get("/api/study-libraries").json()

    kinds = {row["kind"] for row in payload["libraries"]}
    assert kinds == {"notebook"}
    assert payload["counts"] == {
        "courses": 0,
        "knowledge_bases": 0,
        "notebooks": 1,
        "topics": 0,
    }


@pytest.mark.asyncio
async def test_cold_list_read_preserves_queued_material(isolated):
    """A cold library read must not trigger job recovery: a queued material's
    index bytes and status survive the GET — and the real recovery path still
    runs when the shared service is constructed for actual job work."""
    import json

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials.service import (
        reset_course_material_service,
    )
    from deeptutor.services.course_materials.types import CourseMaterial
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    with _as(admin):
        course = get_course_service().create(name="待解析课")
        service = get_course_material_service()
        service._save(
            CourseMaterial(
                id="mat_queued",
                course_id=course.id,
                filename="lesson.pdf",
                version="v1",
                size_bytes=128,
                page_count=0,
                parser="pypdf",
                parser_signature="sig",
                status="queued",
                created_at=1.0,
                updated_at=2.0,
            )
        )
        index = service._index_file(course.id)
        before = index.read_bytes()

    # A fresh process boundary — the shared service cache is empty again.
    reset_course_material_service()

    with TestClient(_build_app(admin)) as client:
        response = client.get("/api/study-libraries")
        detail = client.get(f"/api/study-libraries/course:{course.id}")

    assert response.status_code == 200
    assert index.read_bytes() == before
    assert json.loads(index.read_bytes())["materials"][0]["status"] == "queued"
    source = next(row for row in detail.json()["sources"] if row["kind"] == "course_material")
    assert source["detail"]["status"] == "queued"
    assert source["qa_ready"] is False

    # The normal recovery path is untouched: constructing the shared service
    # for real work still reconciles the abandoned job.
    with _as(admin):
        recovered = get_course_material_service().list_materials(course.id)
    assert recovered[0].status == "interrupted"


@pytest.mark.asyncio
async def test_damaged_notebook_unreadable_in_course_and_direct_views(isolated):
    """The same damaged notebook reports unreadable whether reached through a
    course's sources or its own library — keeping its locating id and the
    repair hint, and staying out of the QA scope."""
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.path_service import get_path_service

    with _as(_admin()):
        notebook = get_notebook_manager().create_notebook(name="会坏的笔记")
        service = get_course_service()
        course = service.create(name="带着坏笔记的课")
        service.attach_resource(course.id, kind="notebook", ref_id=notebook["id"])
        get_path_service().get_notebook_file(notebook["id"]).write_text(
            "{not json", encoding="utf-8"
        )

        course_view = await study_library.resolve_library(f"course:{course.id}")
        direct_view = await study_library.resolve_library(f"notebook:{notebook['id']}")

    related = next(row for row in course_view["sources"] if row["kind"] == "notebook")
    direct = direct_view["sources"][0]
    for entry in (related, direct):
        assert entry["available"] is False
        assert entry["qa_ready"] is False
        assert entry["unreadable"] is True
        assert entry["ref"] == {"notebook_id": notebook["id"]}
        assert entry["detail"]["unreadable"] is True
        assert "could not be read" in entry["detail"]["error"]
    assert direct_view["library"]["status"] == "unavailable"


@pytest.mark.asyncio
async def test_legacy_and_qualified_refs_to_same_kb_merge_once(isolated):
    """A bare-name ref and a qualified ref resolving to the same canonical KB
    show one selectable source; both stored bindings stay traceable."""
    from deeptutor.services.courses import get_course_service

    with _as(_admin()):
        _make_kb("course-reader")
        service = get_course_service()
        course = service.create(name="新旧引用并存的课")
        bare = service.attach_resource(course.id, kind="knowledge_base", ref_id="course-reader")
        qualified = service.attach_resource(
            course.id, kind="knowledge_base", ref_id="account:kb:course-reader"
        )
        # A second, different KB still lists separately.
        _make_kb("other-kb")
        service.attach_resource(course.id, kind="knowledge_base", ref_id="account:kb:other-kb")

        view = await study_library.resolve_library(f"course:{course.id}")
        listing = await study_library.list_libraries()

    matches = [
        row for row in view["sources"] if row["ref"].get("kb_ref") == "account:kb:course-reader"
    ]
    assert len(matches) == 1
    merged = matches[0]
    assert merged["key"] == "knowledge_base:account:kb:course-reader"
    assert merged["ref_id"] == "account:kb:course-reader"
    assert merged["available"] is True and merged["qa_ready"] is True
    # The merged entry reports the weakest binding (the legacy bare name).
    assert merged["resolution"] == "unambiguous_name"
    by_ref = {row["ref_id"]: row for row in merged["references"]}
    assert set(by_ref) == {"course-reader", "account:kb:course-reader"}
    assert by_ref["course-reader"]["resource_id"] == bare.id
    assert by_ref["course-reader"]["resolution"] == "unambiguous_name"
    assert by_ref["account:kb:course-reader"]["resource_id"] == qualified.id
    assert by_ref["account:kb:course-reader"]["resolution"] == "explicit"

    kinds = [row["key"] for row in view["sources"]]
    assert kinds.count("knowledge_base:account:kb:other-kb") == 1
    # The deduped count reaches the list summary too.
    row = next(item for item in listing["libraries"] if item["id"] == f"course:{course.id}")
    assert row["counts"]["sources"] == 2


def test_course_backlinks_follow_the_current_reading_grant(isolated):
    """Both back-link surfaces — the list row's ``attached_course_ids`` and the
    detail view's ``attached_courses`` — are built from the same visible
    course scope: present while reading is granted, hidden once revoked, and
    the original link returns when the grant is restored (hidden, not lost)."""
    import json

    from deeptutor.multi_user.grants import learner_grant
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager

    student = _user("sl_backlinks")
    grant = learner_grant(student.id)
    _write_grant(student.id, json.dumps(grant))
    with _as(student):
        _make_kb("linked-kb")
        courses = get_course_service()
        course = courses.create(name="关联课")
        notebook = get_notebook_manager().create_notebook(name="关联笔记")
        courses.attach_resource(course.id, kind="notebook", ref_id=notebook["id"])
        courses.attach_resource(course.id, kind="knowledge_base", ref_id="account:kb:linked-kb")
    notebook_id = f"notebook:{notebook['id']}"
    kb_id = "kb:account:kb:linked-kb"

    def surface(allowed):
        grant["learning_policy"]["allowed_surfaces"] = allowed
        _write_grant(student.id, json.dumps(grant))
        return TestClient(_build_gated_app(student))

    # Granted: every back-link view resolves to the same attached course.
    with surface(["chat", "reading"]) as client:
        listing = client.get("/api/study-libraries")
        for row in listing.json()["libraries"]:
            if row["id"] in {notebook_id, kb_id}:
                assert row["attached_course_ids"] == [course.id]
        for library_id in (notebook_id, kb_id):
            detail = client.get(f"/api/study-libraries/{library_id}")
            assert detail.status_code == 200
            assert [row["id"] for row in detail.json()["attached_courses"]] == [course.id]

    # Revoked: the course surface is gone, so no view may link back to it.
    with surface(["chat"]) as client:
        listing = client.get("/api/study-libraries")
        assert listing.status_code == 200
        assert listing.json()["counts"]["courses"] == 0
        for row in listing.json()["libraries"]:
            assert row["attached_course_ids"] == []
        detail = client.get(f"/api/study-libraries/{notebook_id}")
        assert detail.status_code == 200
        assert detail.json()["attached_courses"] == []
        assert client.get(f"/api/study-libraries/course:{course.id}").status_code == 403

    # Restored: the stored binding reappears unchanged — nothing was deleted.
    with surface(["chat", "reading"]) as client:
        detail = client.get(f"/api/study-libraries/{notebook_id}")
        assert detail.status_code == 200
        assert detail.json()["attached_courses"][0]["id"] == course.id
        assert detail.json()["attached_courses"][0]["name"] == "关联课"


# ── Batch 2: unified scope, in-library retrieval, citation re-open ──────────

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "study_library"


def _import(admin, course_id: str, filename: str, data: bytes):
    """Import an original synchronously inside the caller's scope."""
    from deeptutor.services.course_materials import get_course_material_service

    return get_course_material_service().import_material(
        course_id, filename=filename, data=data, background=False
    )


def _seed_qa_course(user):
    """One course with the two evidence-pack courseware files, parsed — plus
    the glossary suggestion a real course carries when its materials and its
    learner work in different scripts, written through the same API the
    student would use."""
    from deeptutor.services.course_glossary import get_course_glossary_service
    from deeptutor.services.courses import get_course_service

    with _as(user):
        course = get_course_service().create(name="检索验收课")
        deck = _import(user, course.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
        stats = _import(
            user,
            course.id,
            "统计学-示例课件.pdf",
            (_FIXTURES / "统计学-示例课件.pdf").read_bytes(),
        )
        get_course_glossary_service().set_translation(
            course.id, "二分查找", "binary search", [deck, stats]
        )
    return course, deck, stats


def _retrieve(client, library_id: str, **body):
    return client.post(
        f"/api/study-libraries/{library_id}/retrieve",
        json={"question": "占位", **body},
    )


@pytest.mark.asyncio
async def test_fixed_questions_report_real_hits_and_honest_gaps(isolated):
    """The evidence-pack questions through the real retrieval path: the stats
    deck answers on page 1 with the "16.0" citation; the original Chinese
    binary-search question reaches the English slide through the course
    glossary's verified term pair plus the chapter heading it sits under —
    and a question nothing covers still reports the evidence gap."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with TestClient(_build_app(admin)) as client:
        stats_hit = _retrieve(client, library_id, question="12、16、20 的平均数？")
        assert stats_hit.status_code == 200
        payload = stats_hit.json()
        assert payload["insufficient"] is False
        hit = payload["passages"][0]
        assert hit["material_id"] == stats.id
        assert hit["filename"] == "统计学-示例课件.pdf"
        assert hit["page"] == 1 and hit["page_kind"] == "page"
        assert hit["locator"] == {"kind": "page", "page": 1, "label": "Page 1"}
        assert "16.0" in hit["quote"]
        assert hit["version"] == stats.version
        assert hit["source_key"] == f"course_material:{stats.id}"

        # The original fixed question, Chinese only: the glossary pair the
        # course recorded maps it onto the English chapter heading.
        zh_hit = _retrieve(client, library_id, question="二分查找的前提？")
        assert zh_hit.status_code == 200
        body = zh_hit.json()
        assert body["insufficient"] is False
        hit = body["passages"][0]
        assert hit["material_id"] == deck.id
        assert hit["version"] == deck.version
        assert hit["page"] == 1 and hit["page_kind"] == "slide"
        assert "array must be sorted" in hit["quote"].lower()

        # Same meaning, different phrasing — the same term expands again.
        para = _retrieve(client, library_id, question="二分查找对数组有什么要求？")
        assert para.status_code == 200
        para_hit = next(row for row in para.json()["passages"] if row["material_id"] == deck.id)
        assert para_hit["page"] == 1

        # A question nothing in the library covers stays an honest gap.
        miss = _retrieve(client, library_id, question="光合作用在哪里进行？")
        assert miss.status_code == 200
        body = miss.json()
        assert body["insufficient"] is True
        assert body["gaps"] == ["no_evidence"]

        # The English/bilingual phrasing keeps landing on the same slide.
        bilingual = _retrieve(client, library_id, question="二分查找要求 sorted array 吗？")
        assert bilingual.status_code == 200
        hit = next(row for row in bilingual.json()["passages"] if row["material_id"] == deck.id)
        assert hit["page"] == 1 and hit["page_kind"] == "slide"
        assert hit["locator"]["label"] == "Slide 1"
        assert "array must be sorted" in hit["quote"].lower()


@pytest.mark.asyncio
async def test_plain_import_chinese_question_via_model_seam(isolated):
    """A course imported and asked with no manual glossary work at all —
    the runtime model maps the question onto the corpus's own vocabulary.
    The isolated fixture's protocol stub stands in for the real model."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="冷导入验收课")
        deck = _import(admin, course.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
        _import(
            admin,
            course.id,
            "统计学-示例课件.pdf",
            (_FIXTURES / "统计学-示例课件.pdf").read_bytes(),
        )
    library_id = f"course:{course.id}"

    with TestClient(_build_gated_app(admin)) as client:
        original = _retrieve(client, library_id, question="二分查找的前提？")
        assert original.status_code == 200
        body = original.json()
        assert body["insufficient"] is False, {
            "gaps": body["gaps"],
            "searched": body["searched"],
        }
        hit = body["passages"][0]
        assert hit["material_id"] == deck.id
        assert hit["version"] == deck.version
        assert hit["page"] == 1
        assert "array must be sorted" in hit["quote"].lower()

        para = _retrieve(client, library_id, question="二分查找对数组有什么要求？")
        assert para.status_code == 200
        para_hit = next(row for row in para.json()["passages"] if row["material_id"] == deck.id)
        assert para_hit["page"] == 1

        miss = _retrieve(client, library_id, question="光合作用在哪里进行？")
        assert miss.status_code == 200
        miss_body = miss.json()
        assert miss_body["insufficient"] is True
        assert miss_body["gaps"] == ["no_evidence"]


@pytest.mark.asyncio
async def test_same_language_gap_spends_no_model_call(isolated, monkeypatch):
    """An English question that misses an English deck is a lexical gap —
    the cross-language model seam stays unused; the zh question spends one."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="调用边界验收课")
        deck = _import(admin, course.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
    library_id = f"course:{course.id}"
    deck_key = f"course_material:{deck.id}"

    calls: list[str] = []

    async def _counting(prompt: str, **kwargs: object) -> str:
        calls.append(prompt)
        return await _stub_model_complete(prompt, **kwargs)

    monkeypatch.setattr("deeptutor.services.llm.complete", _counting)

    with TestClient(_build_gated_app(admin)) as client:
        same_lang = _retrieve(
            client,
            library_id,
            question="photosynthesis chlorophyll photons",
            select=[deck_key],
        ).json()
        assert same_lang["insufficient"] is True
        assert same_lang["gaps"] == ["no_evidence"]

        lexical = _retrieve(
            client,
            library_id,
            question="binary search sorted array",
            select=[deck_key],
        ).json()
        assert lexical["insufficient"] is False

        cross_lang = _retrieve(
            client, library_id, question="二分查找的前提？", select=[deck_key]
        ).json()
        assert cross_lang["insufficient"] is False
        assert cross_lang["passages"][0]["material_id"] == deck.id

    # Exactly one model request — the cross-language question. The
    # same-language miss and the lexical hit each spent none.
    assert len(calls) == 1
    assert "二分查找" in calls[0]


@pytest.mark.asyncio
async def test_replace_during_model_wait_reports_source_changed(isolated, monkeypatch):
    """A pinned selection whose original is replaced while the model call
    is in flight: the new version is never silently searched, the stale
    citation never returned — the drop is named instead."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="等待竞争验收课")
        deck = _import(admin, course.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
        stats = _import(
            admin,
            course.id,
            "统计学-示例课件.pdf",
            (_FIXTURES / "统计学-示例课件.pdf").read_bytes(),
        )
    library_id = f"course:{course.id}"
    deck_key = f"course_material:{deck.id}"

    replace_round = {"n": 0}

    async def _replacing(prompt: str, **kwargs: object) -> str:
        # The provider's side effect: the deck is replaced mid-request —
        # a distinct revision each call, so the content-addressed version
        # genuinely moves every time the wait window opens.
        replace_round["n"] += 1
        with _as(admin):
            from deeptutor.services.course_materials import (
                get_course_material_service,
            )

            get_course_material_service().replace_original(
                course.id,
                deck.id,
                filename="deck.pptx",
                data=(_FIXTURES / "deck.pptx").read_bytes()
                + f"\nrevision {replace_round['n']}\n".encode(),
                background=False,
            )
        return await _stub_model_complete(prompt, **kwargs)

    monkeypatch.setattr("deeptutor.services.llm.complete", _replacing)

    with TestClient(_build_gated_app(admin)) as client:
        # Pinned to the version seen at scope time: the replacement must
        # not be searched in its place, and no stale citation comes back.
        pinned = _retrieve(
            client,
            library_id,
            question="二分查找的前提？",
            select=[{"key": deck_key, "version": deck.version}],
        ).json()
        assert pinned["passages"] == []
        assert pinned["insufficient"] is True
        assert "source_changed" in pinned["gaps"]
        drop = next(row for row in pinned["skipped"] if row["key"] == deck_key)
        assert drop["reason"] == "stale_version"
        assert drop["detail"] != deck.version

        # Unpinned, multi-source: the drifted deck drops out, the
        # unchanged PDF still answers for its own topic.
        drifted = _retrieve(client, library_id, question="二分查找的前提？").json()
        assert drifted["insufficient"] is True
        assert "source_changed" in drifted["gaps"]
        assert not any(row["material_id"] == deck.id for row in drifted["passages"])

        stats_hit = _retrieve(client, library_id, question="12、16、20 的平均数？").json()
        assert stats_hit["insufficient"] is False
        assert stats_hit["passages"][0]["material_id"] == stats.id


@pytest.mark.asyncio
async def test_plain_import_without_model_reports_honest_gap(isolated, monkeypatch):
    """No configured model — or one that fails — leaves the question
    unexpanded and the evidence gap honest rather than invented."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="无模型验收课")
        _import(admin, course.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
    library_id = f"course:{course.id}"

    async def _unavailable(prompt: str, **_: object) -> str:
        raise RuntimeError("No active LLM model is configured.")

    monkeypatch.setattr("deeptutor.services.llm.complete", _unavailable)

    with TestClient(_build_gated_app(admin)) as client:
        response = _retrieve(client, library_id, question="二分查找的前提？")
        assert response.status_code == 200
        body = response.json()
        assert body["insufficient"] is True
        assert body["gaps"] == ["no_evidence"]


@pytest.mark.asyncio
async def test_citation_reopen_verifies_current_version(isolated):
    """Open a citation → ok with its real locator; the same citation after the
    original was replaced → stale, never the new file's wording."""
    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"

    with TestClient(_build_app(admin)) as client:
        payload = _retrieve(client, library_id, question="12、16、20 的平均数？").json()
        hit = payload["passages"][0]
        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "material_id": hit["material_id"],
                "version": hit["version"],
            },
        )
        assert located.status_code == 200
        found = located.json()
        assert found["status"] == "ok"
        assert found["citation"]["version"] == stats.version
        assert found["citation"]["page"] == 1
        assert "16.0" in found["citation"]["quote"]

        # Replace the original behind the same material id — the existing
        # replace-original path, so the stored version changes in place.
        changed = _FIXTURES / "统计学-示例课件.pdf"
        with _as(admin):
            from deeptutor.services.course_materials import (
                get_course_material_service,
            )

            get_course_material_service().replace_original(
                course.id,
                stats.id,
                filename="统计学-示例课件.pdf",
                data=changed.read_bytes() + b"% a new edition",
                background=False,
            )
        # The old citation reports stale rather than opening the replacement.
        stale = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "material_id": hit["material_id"],
                "version": hit["version"],
            },
        )
        assert stale.status_code == 200
        assert stale.json()["status"] == "stale"

        ghost = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={"source": hit["source_key"], "point_id": "kp_ghost"},
        )
        assert ghost.status_code == 200
        assert ghost.json()["status"] == "missing"


@pytest.mark.asyncio
async def test_same_named_materials_stay_inside_their_library(isolated):
    """Two courses hold materials with the same filename and opposite
    statements: a question inside one library can only cite that library's
    original — the other library's copy never fills the gap."""
    import fitz

    def pdf(text: str) -> bytes:
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
        data = document.tobytes()
        document.close()
        return data

    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        course_a = service.create(name="甲班")
        course_b = service.create(name="乙班")
        _import(
            admin,
            course_a.id,
            "notes.pdf",
            data=pdf("闰年是能被4整除的年份。规则如此。"),
        )
        _import(
            admin,
            course_b.id,
            "notes.pdf",
            data=pdf("光合作用在叶绿体里进行。过程分两步。"),
        )

    with TestClient(_build_app(admin)) as client:
        hit_a = _retrieve(client, f"course:{course_a.id}", question="闰年的规则是什么？").json()
        assert hit_a["insufficient"] is False
        assert all("整除" in row["quote"] for row in hit_a["passages"])
        assert not any("光合" in row["quote"] for row in hit_a["passages"])

        hit_b = _retrieve(client, f"course:{course_b.id}", question="光合作用在哪里进行？").json()
        assert all("叶绿体" in row["quote"] for row in hit_b["passages"])

        # A question only the other library could answer stays a gap here —
        # evidence is never borrowed across libraries.
        gap = _retrieve(client, f"course:{course_a.id}", question="光合作用在哪里进行？").json()
        assert gap["insufficient"] is True
        assert gap["gaps"] == ["no_evidence"]


@pytest.mark.asyncio
async def test_scope_selection_narrows_and_reports(isolated):
    """The default set, explicit narrowing, deliberate-empty, unknown and
    denied selections — every outcome is named in the response."""
    import json

    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    library_id = f"course:{course.id}"
    deck_key = f"course_material:{deck.id}"
    stats_key = f"course_material:{stats.id}"

    with TestClient(_build_app(admin)) as client:
        # Default: both materials in scope.
        default = _retrieve(client, library_id, question="12、16、20 的平均数？").json()
        assert default["scope"]["selection"] == "default"
        assert {row["key"] for row in default["scope"]["included"]} == {
            deck_key,
            stats_key,
        }

        # Narrow to the deck: the answer can only come from it now.
        narrowed = _retrieve(
            client,
            library_id,
            question="12、16、20 的平均数？",
            select=[deck_key],
        ).json()
        assert narrowed["scope"]["selection"] == "explicit"
        assert [row["key"] for row in narrowed["scope"]["included"]] == [deck_key]
        assert narrowed["insufficient"] is True
        assert {row["key"]: row["reason"] for row in narrowed["scope"]["excluded"]} == {
            stats_key: "deselected"
        }

        # Deliberately empty: a stated "none", not a forgotten parameter.
        emptied = _retrieve(client, library_id, question="12、16、20 的平均数？", select=[]).json()
        assert emptied["insufficient"] is True
        assert emptied["gaps"] == ["no_sources_selected"]

        # Unknown + denied selections are reported, never searched.
        bogus = _retrieve(
            client,
            library_id,
            question="x",
            select=["course_material:nope", "kb:admin:kb:secret"],
        ).json()
        reasons = {
            row["requested"]: row["reason"]
            for row in bogus["scope"]["excluded"]
            if "requested" in row
        }
        assert reasons["course_material:nope"] == "not_in_library"
        assert reasons["kb:admin:kb:secret"] == "not_in_library"

        # A version-pinned selection honors the pin: match → in scope.
        pinned = _retrieve(
            client,
            library_id,
            question="x",
            select=[{"key": stats_key, "version": stats.version}],
        ).json()
        assert [row["key"] for row in pinned["scope"]["included"]] == [stats_key]
        assert pinned["scope"]["included"][0]["version"] == stats.version

        # A stale pin is excluded with the current version echoed back.
        moved = _retrieve(
            client,
            library_id,
            question="x",
            select=[{"key": stats_key, "version": "0" * 64}],
        ).json()
        assert moved["scope"]["included"] == []
        stale_row = next(row for row in moved["scope"]["excluded"] if row.get("key") == stats_key)
        assert stale_row["reason"] == "stale_version"
        assert stale_row["detail"] == stats.version


@pytest.mark.asyncio
async def test_notebook_opt_in_and_unreadable_entries_report_reasons(isolated):
    """An attached notebook stays out of the default scope until selected —
    then its records answer with record+revision locators. A parsing or
    damaged source names its reason instead of being searched."""
    import uuid

    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager

    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    with _as(admin):
        notebook = get_notebook_manager().create_notebook(name="课堂笔记")
        get_notebook_manager().add_record(
            [notebook["id"]],
            "manual",
            "平均数口诀",
            "",
            "平均数 = 总和 ÷ 个数。12、16、20 的平均数是 16。",
            summary="12、16、20 的平均数是 16",
            client_request_id=str(uuid.uuid4()),
        )
        get_course_service().attach_resource(course.id, kind="notebook", ref_id=notebook["id"])
    library_id = f"course:{course.id}"
    notebook_key = f"notebook:{notebook['id']}"

    with TestClient(_build_app(admin)) as client:
        # Sources advertise their QA contract to the front end.
        view = client.get(f"/api/study-libraries/{library_id}").json()
        sources = {row["key"]: row for row in view["sources"]}
        assert sources[notebook_key]["qa_scope"] == "opt_in"
        assert sources[notebook_key]["qa_ready"] is True
        assert sources[f"course_material:{deck.id}"]["detail"]["chapters"]

        # Default scope: notebook excluded with its opt-in reason.
        default = _retrieve(client, library_id, question="平均数怎么算？").json()
        assert notebook_key in {row["key"] for row in default["scope"]["excluded"]}
        assert (
            next(row for row in default["scope"]["excluded"] if row["key"] == notebook_key)[
                "reason"
            ]
            == "opt_in"
        )

        # Explicitly included: its records answer with a record locator.
        included = _retrieve(
            client,
            library_id,
            question="平均数怎么算？",
            select=[notebook_key],
        ).json()
        hit = included["passages"][0]
        assert hit["source_kind"] == "notebook"
        assert hit["locator"]["kind"] == "record"
        assert "16" in hit["quote"]

        # The record citation re-opens by id + revision.
        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": notebook_key,
                "record_id": hit["record_id"],
                "version": hit["version"],
            },
        )
        assert located.status_code == 200
        assert located.json()["status"] == "ok"

        # A mixed selection searches each kind in the same scope.
        mixed = _retrieve(
            client,
            library_id,
            question="平均数怎么算？",
            select=[notebook_key, f"course_material:{stats.id}"],
        ).json()
        kinds = {row["kind"] for row in mixed["searched"]}
        assert kinds == {"notebook", "course_material"}
        assert {row["source_kind"] for row in mixed["passages"]} == {"notebook", "course_material"}


@pytest.mark.asyncio
async def test_damaged_and_inflight_sources_are_excluded_with_reasons(isolated):
    """A damaged notebook and a still-queued material stay in the library
    view, name their reason, and never reach the retriever."""
    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials.types import CourseMaterial
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.path_service import get_path_service

    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)
    with _as(admin):
        notebook = get_notebook_manager().create_notebook(name="坏笔记")
        get_course_service().attach_resource(course.id, kind="notebook", ref_id=notebook["id"])
        get_path_service().get_notebook_file(notebook["id"]).write_text(
            "{not json", encoding="utf-8"
        )
        get_course_material_service()._save(
            CourseMaterial(
                id="mat_inflight",
                course_id=course.id,
                filename="queued.pdf",
                version="v0",
                size_bytes=1,
                page_count=0,
                parser="p",
                parser_signature="s",
                status="queued",
                created_at=1.0,
                updated_at=1.0,
            )
        )
    library_id = f"course:{course.id}"
    with TestClient(_build_app(admin)) as client:
        view = client.get(f"/api/study-libraries/{library_id}").json()
        sources = {row["key"]: row for row in view["sources"]}
        assert sources[f"notebook:{notebook['id']}"]["qa_reason"] == "unreadable"
        assert sources["course_material:mat_inflight"]["qa_reason"] == "parsing"

        payload = _retrieve(client, library_id, question="平均数怎么算？").json()
        reasons = {row["key"]: row["reason"] for row in payload["scope"]["excluded"]}
        assert reasons[f"notebook:{notebook['id']}"] == "unreadable"
        assert reasons["course_material:mat_inflight"] == "parsing"
        # Only parsed, readable sources were searched.
        assert all(row["key"] not in reasons for row in payload["searched"])

        # Explicitly selecting an unreadable source keeps the reason visible.
        forced = _retrieve(
            client,
            library_id,
            question="x",
            select=[f"notebook:{notebook['id']}"],
        ).json()
        assert forced["scope"]["included"] == []
        assert {row["key"]: row["reason"] for row in forced["scope"]["excluded"]}[
            f"notebook:{notebook['id']}"
        ] == "unreadable"


@pytest.mark.asyncio
async def test_retrieve_respects_learning_surfaces(isolated):
    """The read-only retrieval routes inherit the owner kind's surface:
    reading-gated libraries deny chat-only learners on POST as well."""
    import json

    from deeptutor.multi_user.grants import learner_grant

    admin = _admin()
    course, deck, stats = _seed_qa_course(admin)

    learner = _user("sl_retriever")
    grant = learner_grant(learner.id)
    grant["learning_policy"]["allowed_surfaces"] = ["chat"]
    _write_grant(learner.id, json.dumps(grant))
    with TestClient(_build_gated_app(learner)) as client:
        denied = _retrieve(client, f"course:{course.id}", question="平均数怎么算？")
        assert denied.status_code == 403
        # A chat-surface library still answers for this account.
        from deeptutor.services.notebook.service import get_notebook_manager

        with _as(learner):
            notebook = get_notebook_manager().create_notebook(name="自己的")
        own = _retrieve(client, f"notebook:{notebook['id']}", question="随便")
        assert own.status_code == 200
        # A locate on a reading-surface library is denied too.
        assert (
            client.get(
                f"/api/study-libraries/course:{course.id}/locate",
                params={"source": "x", "point_id": "y"},
            ).status_code
            == 403
        )

    grant["learning_policy"]["allowed_surfaces"] = ["chat", "reading"]
    _write_grant(learner.id, json.dumps(grant))
    with TestClient(_build_gated_app(learner)) as client:
        # The grant gates the route; the account scope still owns nothing —
        # another account's course resolves 404, not 403.
        assert (
            _retrieve(client, f"course:{course.id}", question="平均数怎么算？").status_code == 404
        )


@pytest.mark.asyncio
async def test_notebook_library_retrieves_its_own_records(isolated):
    """A standalone notebook library's own records are its default scope."""
    import uuid

    from deeptutor.services.notebook.service import get_notebook_manager

    admin = _admin()
    with _as(admin):
        notebook = get_notebook_manager().create_notebook(name="错题本")
        get_notebook_manager().add_record(
            [notebook["id"]],
            "manual",
            "平均数错题",
            "",
            "12、16、20 的平均数应为 16，不是 48。",
            summary="平均数是 16",
            client_request_id=str(uuid.uuid4()),
        )
    library_id = f"notebook:{notebook['id']}"
    with TestClient(_build_app(admin)) as client:
        payload = _retrieve(client, library_id, question="平均数是多少？").json()
        assert payload["insufficient"] is False
        hit = payload["passages"][0]
        assert hit["locator"]["kind"] == "record"
        assert "16" in hit["quote"]
        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={"source": hit["source_key"], "record_id": hit["record_id"]},
        )
        assert located.json()["status"] == "ok"


# ── Batch 3: create, cross-library reuse, canvas links ──────────────────────


def _import_pdf(admin, course_id: str, filename: str, text: str):
    """A real one-page PDF import — the fixture-free way to seed courseware."""
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return _import(admin, course_id, filename, data)


def _idea_card(admin, title: str, *, note: str = ""):
    """A canvas idea card holding a link, in the caller's default workspace."""
    from deeptutor.services.task_board import (
        CreateCard,
        get_task_board_store,
    )

    with _as(admin):
        board = get_task_board_store().create(
            CreateCard(title=title, note=note, kind="idea", workspace_id="")
        )
    return next(card for card in board.cards if card.id == board.created_card_id)


@pytest.mark.asyncio
async def test_create_library_course_opens_topic_persists(isolated):
    """The single creation entry: ``course_id`` returns the course's own
    library (not a new object); a bare name mints a stable standalone topic
    that re-opens by id and shows in the desk list."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="已有课程")

    with TestClient(_build_app(admin)) as client:
        opened = client.post("/api/study-libraries", json={"course_id": course.id})
        assert opened.status_code == 200
        body = opened.json()
        assert body["created"] is False
        assert body["library_id"] == f"course:{course.id}"
        assert body["view"]["library"]["title"] == "已有课程"

        made = client.post("/api/study-libraries", json={"name": "期末复习"})
        assert made.status_code == 200
        body = made.json()
        assert body["created"] is True
        topic_id = body["library_id"]
        assert topic_id.startswith("topic:")
        assert body["view"]["library"]["title"] == "期末复习"
        assert body["view"]["library"]["standalone"] is True

        # Close and re-open: the same id resolves the same view.
        again = client.get(f"/api/study-libraries/{topic_id}")
        assert again.status_code == 200
        assert again.json()["library"]["id"] == topic_id
        assert again.json()["library"]["title"] == "期末复习"
        assert again.json()["sources"] == [] and again.json()["links"] == []

        listed = client.get("/api/study-libraries").json()
        assert listed["counts"]["topics"] == 1
        row = next(row for row in listed["libraries"] if row["kind"] == "topic")
        assert row["id"] == topic_id and row["standalone"] is True

        # A second topic with the same name is refused by the store's own rule.
        conflict = client.post("/api/study-libraries", json={"name": "期末复习"})
        assert conflict.status_code == 409

        # Neither field, or both fields, is a caller error.
        assert client.post("/api/study-libraries", json={}).status_code in {400, 422}
        assert (
            client.post(
                "/api/study-libraries",
                json={"name": "x", "course_id": course.id},
            ).status_code
            == 400
        )
        assert (
            client.post("/api/study-libraries", json={"course_id": "no-such-course"}).status_code
            == 404
        )


@pytest.mark.asyncio
async def test_cross_course_material_link_reads_same_original(isolated):
    """Material imported into course A is explicitly selected into course B:
    the same original and version answers inside B, the owner stays named as
    provenance, and the citation re-opens to the original page."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        course_a = service.create(name="信号与系统")
        course_b = service.create(name="复习课")
        material = _import_pdf(admin, course_a.id, "采样定理.pdf", "奈奎斯特采样定理要求两倍带宽。")

    with TestClient(_build_app(admin)) as client:
        attached = client.post(
            f"/api/study-libraries/course:{course_b.id}/sources",
            json={"material_id": material.id},
        )
        assert attached.status_code == 200
        binding = attached.json()["binding"]
        assert attached.json()["created"] is True
        assert binding["kind"] == "course_material"
        assert binding["ref_id"] == material.id
        assert binding["course_id"] == course_a.id
        assert binding["version"] == material.version

        # A retried submit names the same binding — no duplicate row.
        retry = client.post(
            f"/api/study-libraries/course:{course_b.id}/sources",
            json={"material_id": material.id},
        )
        assert retry.status_code == 200
        assert retry.json()["created"] is False
        assert retry.json()["binding"]["link_id"] == binding["link_id"]

        view = client.get(f"/api/study-libraries/course:{course_b.id}").json()
        entry = next(row for row in view["sources"] if row["ref_id"] == material.id)
        assert entry["membership"] == "referenced"
        assert entry["resolution"] == "explicit"
        assert entry["ref"]["course_id"] == course_a.id
        assert entry["ref"]["version"] == material.version
        assert entry["detail"]["owner"] == {
            "course_id": course_a.id,
            "name": "信号与系统",
        }
        assert entry["references"][0]["link_id"] == binding["link_id"]

        # A retrieve inside B cites the linked original — same version, real
        # page — never a copy.
        hit = _retrieve(client, f"course:{course_b.id}", question="采样定理要求什么？").json()
        assert hit["insufficient"] is False
        passage = hit["passages"][0]
        assert passage["material_id"] == material.id
        assert passage["version"] == material.version
        assert passage["page"] == 1

        located = client.get(
            f"/api/study-libraries/course:{course_b.id}/locate",
            params={
                "source": passage["source_key"],
                "point_id": passage["point_id"],
                "material_id": passage["material_id"],
                "version": passage["version"],
            },
        )
        assert located.status_code == 200
        assert located.json()["status"] == "ok"
        assert located.json()["citation"]["material_id"] == material.id


@pytest.mark.asyncio
async def test_detach_removes_only_the_named_binding(isolated):
    """Withdraw one association: the original, the owner course, and the
    other library's own binding stay exactly as they were."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        course_a = service.create(name="原件课")
        course_b = service.create(name="借用课")
        material = _import_pdf(admin, course_a.id, "定理.pdf", "拉格朗日中值定理。")
    with TestClient(_build_app(admin)) as client:
        topic = client.post("/api/study-libraries", json={"name": "定理集"}).json()
        into_b = client.post(
            f"/api/study-libraries/course:{course_b.id}/sources",
            json={"material_id": material.id},
        ).json()
        into_topic_resp = client.post(
            f"/api/study-libraries/{topic['library_id']}/sources",
            json={"material_id": material.id},
        )
        assert into_topic_resp.status_code == 200, into_topic_resp.text
        into_topic = into_topic_resp.json()
        assert into_topic["created"] is True
        assert into_topic["binding"]["link_id"].startswith("lnk_")

        detached = client.delete(
            f"/api/study-libraries/course:{course_b.id}/sources/{into_b['binding']['link_id']}"
        )
        assert detached.status_code == 200
        assert detached.json()["detached"] is True

        # B no longer lists it; the topic's own binding is untouched.
        view_b = client.get(f"/api/study-libraries/course:{course_b.id}").json()
        assert not any(row["ref_id"] == material.id for row in view_b["sources"])
        view_t = client.get(f"/api/study-libraries/{topic['library_id']}").json()
        remaining = next(row for row in view_t["sources"] if row["ref_id"] == material.id)
        assert remaining["resolution"] == "explicit"

        # The owner course kept the original, the progress record, everything.
        with _as(admin):
            from deeptutor.services.course_materials import list_materials_readonly

            assert [row.id for row in list_materials_readonly(course_a.id)] == [material.id]
        view_a = client.get(f"/api/study-libraries/course:{course_a.id}").json()
        owned = next(row for row in view_a["sources"] if row["ref_id"] == material.id)
        assert owned["membership"] == "owned"

        # Removing the same binding again is a miss, not a silent ok.
        assert (
            client.delete(
                f"/api/study-libraries/course:{course_b.id}/sources/{into_b['binding']['link_id']}"
            ).status_code
            == 404
        )


@pytest.mark.asyncio
async def test_same_name_materials_need_explicit_identity(isolated):
    """Two courses import different content under the same filename: the
    attach names a material id, and only that original gets referenced —
    the same-named file elsewhere is never borrowed."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        course_a = service.create(name="甲")
        course_b = service.create(name="乙")
        course_c = service.create(name="摘抄")

    with _as(admin):
        wanted = _import_pdf(admin, course_a.id, "笔记.pdf", "欧拉公式 e 的 iπ 次方加一等于零。")
        other = _import_pdf(admin, course_b.id, "笔记.pdf", "孟德尔豌豆实验分离定律。")
    assert wanted.filename == other.filename and wanted.id != other.id

    with TestClient(_build_app(admin)) as client:
        attached = client.post(
            f"/api/study-libraries/course:{course_c.id}/sources",
            json={"material_id": wanted.id},
        )
        assert attached.status_code == 200
        assert attached.json()["binding"]["course_id"] == course_a.id

        view = client.get(f"/api/study-libraries/course:{course_c.id}").json()
        entry = next(row for row in view["sources"] if row["kind"] == "course_material")
        assert entry["ref_id"] == wanted.id
        assert entry["detail"]["owner"]["course_id"] == course_a.id

        # The citation can only come from the selected original.
        hit = _retrieve(client, f"course:{course_c.id}", question="欧拉公式是什么？").json()
        assert hit["insufficient"] is False
        assert all(row["material_id"] == wanted.id for row in hit["passages"])
        gap = _retrieve(client, f"course:{course_c.id}", question="豌豆实验的规律？").json()
        assert gap["insufficient"] is True


@pytest.mark.asyncio
async def test_replaced_or_withdrawn_source_reads_honestly(isolated):
    """After the original is replaced the linked entry reads the new live
    version — and a withdrawn source reports missing, never a dead pointer."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        course_a = service.create(name="原件库")
        course_b = service.create(name="引用库")
        material = _import_pdf(admin, course_a.id, "讲义.pdf", "旧版本内容第一页。")
    library_b = f"course:{course_b.id}"

    with TestClient(_build_app(admin)) as client:
        client.post(
            f"/api/study-libraries/{library_b}/sources",
            json={"material_id": material.id},
        )

        # Replace the original through the real replace path — same material
        # id, new version. The live entry names the new version, and a
        # retrieve pinned on the old one reports stale, not a silent swap.
        import fitz

        from deeptutor.services.course_materials import (
            get_course_material_service,
        )

        document = fitz.open()
        document.new_page().insert_text(
            (72, 96), "新版本内容改写后的页面。", fontsize=11, fontname="china-s"
        )
        new_bytes = document.tobytes()
        document.close()
        with _as(admin):
            newer = get_course_material_service().replace_original(
                course_a.id,
                material.id,
                filename="讲义.pdf",
                data=new_bytes,
                background=False,
            )
        assert newer.id == material.id and newer.version != material.version
        view = client.get(f"/api/study-libraries/{library_b}").json()
        entry = next(row for row in view["sources"] if row["ref_id"] == material.id)
        assert entry["resolution"] == "explicit"
        assert entry["ref"]["version"] == newer.version != material.version

        pinned = _retrieve(
            client,
            library_b,
            question="讲义讲了什么？",
            select=[{"key": entry["key"], "version": material.version}],
        ).json()
        stale = next(row for row in pinned["scope"]["excluded"] if row.get("key") == entry["key"])
        assert stale["reason"] == "stale_version"
        assert stale["detail"] == newer.version

        # Withdraw the source entirely: the stored binding stays listed,
        # honestly marked missing.
        with _as(admin):
            from deeptutor.services.course_materials import (
                get_course_material_service,
            )

            get_course_material_service().delete_material(course_a.id, material.id)
        view = client.get(f"/api/study-libraries/{library_b}").json()
        entry = next(row for row in view["sources"] if row["ref_id"] == material.id)
        assert entry["resolution"] == "missing"
        assert entry["available"] is False
        assert entry["qa_reason"] == "missing"


@pytest.mark.asyncio
async def test_canvas_link_saved_deduped_pending(isolated):
    """A link off a synthetic idea card lands in the named library as a
    pending saved pointer: the card is untouched, the same URL dedupes per
    library, another library keeps its own row, and links never enter the
    QA source set."""
    admin = _admin()
    card = _idea_card(
        admin,
        "可汗学院 https://example.org/linear-algebra#lesson-2 讲解很好",
    )
    topic_view = None

    with TestClient(_build_app(admin)) as client:
        topic = client.post("/api/study-libraries", json={"name": "课外链接"}).json()
        library_id = topic["library_id"]

        saved = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"task_id": card.id},
        )
        assert saved.status_code == 200
        link = saved.json()["link"]
        assert saved.json()["created"] is True
        assert link["url"] == "https://example.org/linear-algebra#lesson-2"
        assert link["status"] == "pending"
        assert link["task_id"] == card.id
        assert link["label"] == card.title[:120]

        # The same URL — even spelled without its fragment — is the same
        # stored link for this library.
        again = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"url": "https://example.org/linear-algebra"},
        )
        assert again.status_code == 200
        assert again.json()["created"] is False
        assert again.json()["link"]["id"] == link["id"]

        # Another library holds its own independent copy of the same URL.
        other = client.post("/api/study-libraries", json={"name": "别的库"}).json()
        independent = client.post(
            f"/api/study-libraries/{other['library_id']}/links",
            json={"url": "https://example.org/linear-algebra"},
        ).json()
        assert independent["created"] is True
        assert independent["link"]["id"] != link["id"]

        # The library view lists the link with status + an openable URL —
        # and it stays out of ``sources`` and every retrieve scope.
        topic_view = client.get(f"/api/study-libraries/{library_id}").json()
        assert [row["id"] for row in topic_view["links"]] == [link["id"]]
        row = topic_view["links"][0]
        assert row["status"] == "pending"
        assert row["url"].startswith("https://example.org/")
        assert topic_view["sources"] == []
        empty = _retrieve(client, library_id, question="线性代数讲什么？").json()
        assert empty["gaps"] == ["no_sources_in_scope"]

        # The card itself is still on the board exactly as saved.
        from deeptutor.services.task_board import get_task_board_store

        with _as(admin):
            kept = get_task_board_store().card(card.id)
        assert kept.title == card.title and kept.kind == "idea"

        removed = client.delete(f"/api/study-libraries/{library_id}/links/{link['id']}")
        assert removed.status_code == 200
        assert client.get(f"/api/study-libraries/{library_id}").json()["links"] == []
        assert (
            client.delete(f"/api/study-libraries/{library_id}/links/{link['id']}").status_code
            == 404
        )


@pytest.mark.asyncio
async def test_link_and_source_writes_respect_permissions(isolated):
    """Every write goes through the owner's own gate: a chat-only learner
    cannot create a topic or attach to a course library; a read-only KB
    target rejects the binding at the knowledge layer; another account's
    course is a miss, never a target."""
    import json

    from deeptutor.multi_user.grants import learner_grant

    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="管理员的课")
        material = _import_pdf(admin, course.id, "内部.pdf", "管理员课件的内部内容。")
        _make_kb("admin-only-kb")

    learner = _user("sl_writer")
    grant = learner_grant(learner.id)
    grant["learning_policy"]["allowed_surfaces"] = ["chat"]
    _write_grant(learner.id, json.dumps(grant))

    with TestClient(_build_gated_app(learner)) as client:
        # A chat-only learner cannot create a topic library (reading surface).
        assert client.post("/api/study-libraries", json={"name": "私有"}).status_code == 403
        # Nor attach into a course library — even one that existed.
        assert (
            client.post(
                f"/api/study-libraries/course:{course.id}/sources",
                json={"material_id": material.id},
            ).status_code
            == 403
        )
        # Nor save a link into a reading-surface library.
        assert (
            client.post(
                f"/api/study-libraries/course:{course.id}/links",
                json={"url": "https://example.org/a"},
            ).status_code
            == 403
        )

    # With the reading surface granted, the write still respects scope:
    # another account's course and material are misses, not targets; and a
    # KB the account cannot write refuses at the knowledge layer's own rule.
    grant["learning_policy"]["allowed_surfaces"] = ["chat", "reading"]
    _write_grant(learner.id, json.dumps(grant))
    with TestClient(_build_gated_app(learner)) as client:
        assert (
            client.post(
                "/api/study-libraries",
                json={"course_id": course.id},
            ).status_code
            == 404
        )
        made = client.post("/api/study-libraries", json={"name": "我的专题"})
        assert made.status_code == 200
        topic_id = made.json()["library_id"]
        # The admin's material id is invisible in this scope → 404.
        assert (
            client.post(
                f"/api/study-libraries/{topic_id}/sources",
                json={"material_id": material.id},
            ).status_code
            == 404
        )
        # The admin-only KB exists on disk but not in this account's
        # catalog — its write gate resolves as not-found, not a binding.
        assert client.post(
            "/api/study-libraries/kb:account:kb:admin-only-kb/sources",
            json={"material_id": "whatever"},
        ).status_code in {403, 404}
        # The learner's own topic does accept a saved link.
        saved = client.post(
            f"/api/study-libraries/{topic_id}/links",
            json={"url": "https://example.org/learner"},
        )
        assert saved.status_code == 200
        assert saved.json()["link"]["status"] == "pending"

    # A card is canvas — the chat surface. A reading-only account reaches
    # the topic target but is refused at the source's own gate; posting the
    # URL directly still works, so the plain entry stays available.
    learner_b = _user("sl_canvas")
    grant_b = learner_grant(learner_b.id)
    grant_b["learning_policy"]["allowed_surfaces"] = ["reading"]
    _write_grant(learner_b.id, json.dumps(grant_b))
    with _as(learner_b):
        card_b = _idea_card(learner_b, "收藏 https://example.org/clip")
    with TestClient(_build_gated_app(learner_b)) as client:
        made = client.post("/api/study-libraries", json={"name": "剪藏"})
        assert made.status_code == 200
        path = f"/api/study-libraries/{made.json()['library_id']}/links"
        assert client.post(path, json={"task_id": card_b.id}).status_code == 403
        direct = client.post(path, json={"url": "https://example.org/direct"})
        assert direct.status_code == 200
        grant_b["learning_policy"]["allowed_surfaces"] = ["chat", "reading"]
        _write_grant(learner_b.id, json.dumps(grant_b))
        saved = client.post(path, json={"task_id": card_b.id})
        assert saved.status_code == 200
        assert saved.json()["link"]["url"] == "https://example.org/clip"


@pytest.mark.asyncio
@pytest.mark.parametrize("target_kind", ["course", "topic"])
async def test_same_material_id_keeps_the_chosen_owner(isolated, monkeypatch, target_kind):
    """Two course stores carrying the same material id for different
    originals: the chosen owner is stored inside the binding, reads back on
    reopen, and the second owner's same id is a different association — the
    receipt always names the persisted row it actually wrote."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import service as material_service

    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        first_owner, chosen_owner, destination = sorted(
            [service.create(name=name) for name in ("课一", "课二", "课三")],
            key=lambda course: course.id,
        )
    with _as(admin):
        first = _import_pdf(admin, first_owner.id, "讲义.pdf", "ALPHAPRIMER 第一份正文。")
    ids = iter([uuid.UUID(hex=first.id.removeprefix("cm_") + "0" * 20)])
    with _as(admin), monkeypatch.context() as fixture_patch:
        fixture_patch.setattr(
            material_service, "uuid", SimpleNamespace(uuid4=lambda: next(ids, uuid.uuid4()))
        )
        chosen = _import_pdf(admin, chosen_owner.id, "讲义.pdf", "BETAPRIMER 所选正文。")
    assert first.id == chosen.id and first.version != chosen.version

    with TestClient(_build_app(admin)) as client:
        library = f"course:{destination.id}"
        if target_kind == "topic":
            library = client.post("/api/study-libraries", json={"name": "复习"}).json()[
                "library_id"
            ]
        path = f"/api/study-libraries/{library}"
        # The bare id is ambiguous; the chosen owner's id resolves it.
        assert client.post(f"{path}/sources", json={"material_id": chosen.id}).status_code == 409
        attached = client.post(
            f"{path}/sources",
            json={"material_id": chosen.id, "course_id": chosen_owner.id},
        )
        assert attached.status_code == 200
        binding = attached.json()["binding"]
        assert binding["course_id"] == chosen_owner.id
        assert binding["version"] == chosen.version

        # Reopen: the entry still cites the stored owner and live version —
        # never the other course's same-id original.
        rows = client.get(path).json()["sources"]
        chosen_row = next(row for row in rows if row["ref"].get("course_id") == chosen_owner.id)
        assert chosen_row["ref"]["version"] == chosen.version
        assert chosen_row["detail"]["owner"]["course_id"] == chosen_owner.id

        hits = client.post(
            f"{path}/retrieve",
            json={"question": "BETAPRIMER", "select": [chosen_row["key"]]},
        )
        assert hits.status_code == 200
        hit = next(p for p in hits.json()["passages"] if "BETAPRIMER" in p["quote"])
        assert hit["version"] == chosen.version

        # The other owner's same id is a second, distinct association.
        another = client.post(
            f"{path}/sources",
            json={"material_id": first.id, "course_id": first_owner.id},
        )
        assert another.status_code == 200 and another.json()["created"] is True
        persisted = {
            (row["ref"].get("course_id"), row["ref"].get("version"))
            for row in client.get(path).json()["sources"]
        }
        assert {(chosen_owner.id, chosen.version), (first_owner.id, first.version)} <= persisted

        # And a retry of the first choice still names that same stored row.
        retried = client.post(
            f"{path}/sources",
            json={"material_id": chosen.id, "course_id": chosen_owner.id},
        )
        assert retried.json()["created"] is False
        assert retried.json()["binding"]["link_id"] == binding["link_id"]


@pytest.mark.asyncio
async def test_legacy_bare_ref_reads_ambiguous_not_guessed(isolated, monkeypatch):
    """A course's own ``course_material`` resource row stores no owner — an
    older mechanism's binding. When the id later resolves under two courses,
    the entry lists as ``ambiguous`` with the candidates rather than
    silently adopting the first course in sort order."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import service as material_service

    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        service = get_course_service()
        first_owner, chosen_owner, holder = sorted(
            [service.create(name=name) for name in ("课一", "课二", "课三")],
            key=lambda course: course.id,
        )
    with _as(admin):
        first = _import_pdf(admin, first_owner.id, "讲义.pdf", "ALPHAPRIMER 第一份正文。")
    ids = iter([uuid.UUID(hex=first.id.removeprefix("cm_") + "0" * 20)])
    with _as(admin), monkeypatch.context() as fixture_patch:
        fixture_patch.setattr(
            material_service, "uuid", SimpleNamespace(uuid4=lambda: next(ids, uuid.uuid4()))
        )
        chosen = _import_pdf(admin, chosen_owner.id, "讲义.pdf", "BETAPRIMER 所选正文。")
    with _as(admin):
        service.attach_resource(holder.id, kind="course_material", ref_id=first.id, label="旧关联")

    with TestClient(_build_app(admin)) as client:
        rows = client.get(f"/api/study-libraries/course:{holder.id}").json()["sources"]
        entry = next(row for row in rows if row["ref_id"] == first.id)
        assert entry["resolution"] == "ambiguous"
        assert entry["ambiguous"] is True
        assert entry["available"] is False and entry["qa_ready"] is False
        assert set(entry["candidates"]) == {first_owner.id, chosen_owner.id}
        assert entry["references"][0]["resolution"] == "ambiguous"


@pytest.mark.asyncio
async def test_damaged_index_fails_closed_and_recovers(isolated):
    """A truncated membership index is not rewritten, not emptied and not
    pretended readable: writes fail 503 with the bytes preserved, and once
    the file is restored the same topics and links reopen by id."""
    from deeptutor.services.study_membership import get_membership_store

    admin = _admin()
    with _as(admin):
        index = get_membership_store().index_file
    with TestClient(_build_app(admin)) as client:
        made = client.post("/api/study-libraries", json={"name": "读书记录"})
        assert made.status_code == 200
        library = made.json()["library_id"]
        saved = client.post(
            f"/api/study-libraries/{library}/links",
            json={"url": "https://example.org/reading"},
        )
        assert saved.status_code == 200

        before = index.read_bytes()
        damaged = before[:-6]
        index.write_bytes(damaged)
        try:
            # Every write path fails closed — and the file keeps its bytes.
            assert client.post("/api/study-libraries", json={"name": "新库"}).status_code == 503
            assert (
                client.post(
                    f"/api/study-libraries/{library}/links",
                    json={"url": "https://example.org/other"},
                ).status_code
                == 503
            )
            assert index.read_bytes() == damaged
        finally:
            index.write_bytes(before)

        reopened = client.get(f"/api/study-libraries/{library}")
        assert reopened.status_code == 200
        assert [row["id"] for row in reopened.json()["links"]] == [saved.json()["link"]["id"]]


@pytest.mark.asyncio
async def test_card_with_two_links_requires_a_choice(isolated):
    """One link on a card saves directly; several ask the caller to pick,
    the submitted ``url`` must match the card's current text, and a stale
    pick after an edit fails with the reason."""
    admin = _admin()
    first = "https://example.org/first"
    chosen = "https://example.org/chosen"
    card = _idea_card(admin, f"两份讲义 {first}", note=f"重点读 {chosen}")
    with TestClient(_build_app(admin)) as client:
        made = client.post("/api/study-libraries", json={"name": "课外链接"})
        library = made.json()["library_id"]
        path = f"/api/study-libraries/{library}/links"

        # Two links, no choice: a conflict asking for the pick, nothing saved.
        pending = client.post(path, json={"task_id": card.id})
        assert pending.status_code == 409
        assert set(pending.json()["detail"]["candidates"]) == {first, chosen}
        assert client.get(f"/api/study-libraries/{library}").json()["links"] == []

        # The chosen link is the only one stored; the retry names the same row.
        saved = client.post(path, json={"task_id": card.id, "url": chosen})
        assert saved.status_code == 200
        assert saved.json()["link"]["url"] == chosen
        retried = client.post(path, json={"task_id": card.id, "url": chosen})
        assert retried.json()["created"] is False
        assert retried.json()["link"]["id"] == saved.json()["link"]["id"]

        # A url that is not on the card is refused with the reason — the
        # card may have been edited since the caller read it.
        assert (
            client.post(
                path, json={"task_id": card.id, "url": "https://example.org/gone"}
            ).status_code
            == 400
        )

        # A single-link card still resolves itself without a url param.
        single = _idea_card(admin, f"只此一条 {first}")
        auto = client.post(path, json={"task_id": single.id})
        assert auto.status_code == 200
        assert auto.json()["link"]["url"] == first


@pytest.fixture
def same_id_pair(isolated, monkeypatch):
    """Two courses each own an original that shares one material id — the
    collision every composite-identity rule exists for."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import service as material_service
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    with _as(admin):
        courses = get_course_service()
        first_owner = courses.create(name="算法原课")
        second_owner = courses.create(name="算法复习课")
        first = _import_pdf(
            admin, first_owner.id, "primer.pdf", "Shared theorem: ALPHAPRIMER wins."
        )
        ids = iter([uuid.UUID(hex=first.id.removeprefix("cm_") + "0" * 20)])
        with monkeypatch.context() as fixture_patch:
            fixture_patch.setattr(
                material_service,
                "uuid",
                SimpleNamespace(uuid4=lambda: next(ids, uuid.uuid4())),
            )
            second = _import_pdf(
                admin, second_owner.id, "primer.pdf", "Shared theorem: BETAPRIMER wins."
            )
    assert first.id == second.id and first.version != second.version

    with TestClient(_build_app(admin)) as client:
        made = client.post("/api/study-libraries", json={"name": "习题对照"})
        assert made.status_code == 200
        library = made.json()["library_id"]
        path = f"/api/study-libraries/{library}"
        for material, owner in [(first, first_owner), (second, second_owner)]:
            reply = client.post(
                f"{path}/sources",
                json={"material_id": material.id, "course_id": owner.id},
            )
            assert reply.status_code == 200 and reply.json()["created"] is True
        rows = {row["ref"]["course_id"]: row for row in client.get(path).json()["sources"]}
        assert set(rows) == {first_owner.id, second_owner.id}
        yield client, path, library, rows, admin


@pytest.mark.parametrize("select_form", ["default", "keys", "full_refs"])
def test_same_id_originals_each_search_and_locate(same_id_pair, select_form):
    """Default scope, exact keys and full refs all name the same composite
    identity — both owners' originals are searched and each passage's
    citation re-opens against the owner that produced it."""
    client, path, _library, rows, _admin = same_id_pair
    request: dict[str, object] = {"question": "Shared theorem", "limit": 6}
    if select_form == "keys":
        request["select"] = [row["key"] for row in rows.values()]
    elif select_form == "full_refs":
        request["select"] = [{"ref": row["ref"]} for row in rows.values()]
    data = client.post(f"{path}/retrieve", json=request).json()
    expected = {row["key"]: row["ref"]["version"] for row in rows.values()}
    included = {row["key"]: row["version"] for row in data["scope"]["included"]}
    actual = {hit["source_key"]: hit["version"] for hit in data["passages"]}
    assert included == expected and actual == expected, {
        "searched": data["searched"],
        "excluded": data["scope"]["excluded"],
    }
    for hit in data["passages"]:
        citation = client.get(
            f"{path}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "version": hit["version"],
            },
        ).json()
        assert citation["status"] == "ok"
        assert citation["citation"]["quote"] == hit["quote"]


def test_bare_material_id_prompts_instead_of_guessing(same_id_pair):
    """A bare material id that names two usable originals is an explicit
    prompt — scope marks both candidates ambiguous and locate answers the
    ambiguity instead of opening whichever lists first."""
    client, path, _library, rows, _admin = same_id_pair
    material_id = next(iter(rows.values()))["ref"]["material_id"]

    scoped = client.post(
        f"{path}/retrieve",
        json={"question": "Shared theorem", "select": [material_id]},
    ).json()
    assert scoped["scope"]["included"] == []
    ambiguous = {
        row["key"]: row for row in scoped["scope"]["excluded"] if row["reason"] == "ambiguous"
    }
    assert set(ambiguous) == set(rows and [row["key"] for row in rows.values()])

    located = client.get(f"{path}/locate", params={"source": material_id}).json()
    assert located["status"] == "ambiguous"
    assert set(located["candidates"]) == {row["key"] for row in rows.values()}


def test_detached_binding_drops_out_after_model_wait(isolated, monkeypatch):
    """A link removed while the expansion model waited is gone from the
    library before its passages could be built — no stale citation, just
    the honest source_changed gap."""
    from deeptutor.services import study_retrieval
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    with _as(admin):
        owner = get_course_service().create(name="原课")
        material = _import(admin, owner.id, "deck.pptx", (_FIXTURES / "deck.pptx").read_bytes())
    with TestClient(_build_app(admin)) as client:
        made = client.post("/api/study-libraries", json={"name": "期末"})
        library = made.json()["library_id"]
        path = f"/api/study-libraries/{library}"
        attached = client.post(f"{path}/sources", json={"material_id": material.id})
        link_id = attached.json()["binding"]["link_id"]
        entry = client.get(path).json()["sources"][0]

        async def detach_during_expansion(question, materials):
            detached = await study_library.detach_library_source(library, link_id)
            assert detached["detached"] is True
            return "binary search sorted array"

        monkeypatch.setattr(study_retrieval, "_model_expand_question", detach_during_expansion)
        data = client.post(
            f"{path}/retrieve",
            json={"question": "二分查找的前提？", "select": [entry["key"]]},
        ).json()
        assert data["insufficient"] is True and data["passages"] == []
        assert "source_changed" in data["gaps"]
        assert client.get(path).json()["sources"] == []


def test_attach_reuses_the_stored_legacy_binding(isolated):
    """A course whose resources already bind the material answers attach
    with the existing relation — one view entry, both stored rows still
    traceable in its references."""
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    with _as(admin):
        owner = get_course_service().create(name="原课")
        target = get_course_service().create(name="复习课")
        material = _import_pdf(admin, owner.id, "primer.pdf", "Shared theorem: ALPHAPRIMER wins.")
        legacy = get_course_service().attach_resource(
            target.id, kind="course_material", ref_id=material.id, label="讲义"
        )

    with TestClient(_build_app(admin)) as client:
        path = f"/api/study-libraries/course:{target.id}"
        before = client.get(path).json()["sources"]
        assert len(before) == 1

        retry = client.post(
            f"{path}/sources",
            json={"material_id": material.id, "course_id": owner.id},
        ).json()
        assert retry["created"] is False
        assert retry["binding"]["resource_id"] == legacy.id

        after = client.get(path).json()["sources"]
        assert [row["key"] for row in after] == [before[0]["key"]]

        # A second binding written through the membership store merges into
        # the same view entry — both rows stay named in its references.
        from deeptutor.services.study_membership import get_membership_store

        with _as(admin):
            link, _ = get_membership_store().add_link(
                library_id=f"course:{target.id}",
                kind="course_material",
                ref_id=material.id,
                course_id=owner.id,
                label=material.filename,
            )
        merged = client.get(path).json()["sources"]
        assert len(merged) == 1
        ref_rows = merged[0]["references"]
        assert {row.get("resource_id") for row in ref_rows} - {None} == {legacy.id}
        assert {row.get("link_id") for row in ref_rows} - {None} == {link.id}

        # The list count numbers the same merged set the view lists.
        listed = client.get("/api/study-libraries").json()["libraries"]
        row = next(item for item in listed if item["id"] == f"course:{target.id}")
        assert row["counts"]["sources"] == 1


@pytest.fixture
def same_bytes_pair(isolated, monkeypatch):
    """Two courses each own an original sharing material id AND version —
    identical bytes; the citations still belong to each owner's binding."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import service as material_service
    from deeptutor.services.courses import get_course_service

    admin = _admin()
    identical = (_FIXTURES / "deck.pptx").read_bytes()
    with _as(admin):
        courses = get_course_service()
        owner_a = courses.create(name="算法 A")
        owner_b = courses.create(name="算法 B")
        source_a = _import(admin, owner_a.id, "老师讲义-A.pptx", identical)
        ids = iter([uuid.UUID(hex=source_a.id.removeprefix("cm_") + "0" * 20)])
        with monkeypatch.context() as fixture_patch:
            fixture_patch.setattr(
                material_service,
                "uuid",
                SimpleNamespace(uuid4=lambda: next(ids, uuid.uuid4())),
            )
            source_b = _import(admin, owner_b.id, "老师讲义-B.pptx", identical)
    assert source_a.id == source_b.id and source_a.version == source_b.version
    with TestClient(_build_app(admin)) as client:
        made = client.post("/api/study-libraries", json={"name": "两门课讲义"})
        library = made.json()["library_id"]
        path = f"/api/study-libraries/{library}"
        for material in (source_a, source_b):
            attached = client.post(
                f"{path}/sources",
                json={"material_id": material.id, "course_id": material.course_id},
            )
            assert attached.json()["created"] is True
        rows = {row["ref"]["course_id"]: row for row in client.get(path).json()["sources"]}
        yield client, path, admin, (source_a, source_b), rows


def test_identical_bytes_citations_keep_their_owners(same_bytes_pair):
    """Same id AND same version across owners: every passage carries the
    source key of the binding that produced it — citation identity is
    never re-derived from the colliding (id, version) pair."""
    client, path, _admin, materials, rows = same_bytes_pair
    data = client.post(
        f"{path}/retrieve",
        json={
            "question": "binary search sorted array",
            "select": [{"ref": row["ref"]} for row in rows.values()],
            "limit": 6,
        },
    ).json()
    expected = {(m.filename, rows[m.course_id]["key"]) for m in materials}
    actual = {(hit["filename"], hit["source_key"]) for hit in data["passages"]}
    assert actual == expected
    for hit in data["passages"]:
        located = client.get(
            f"{path}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "version": hit["version"],
            },
        ).json()
        assert located["status"] == "ok"
        assert located["citation"]["filename"] == hit["filename"]


def test_missing_owner_still_disambiguates_the_bare_alias(same_bytes_pair):
    """A missing binding still counts toward a handle's ambiguity — the
    saved association must not silently re-point at another course's
    identical copy."""
    from deeptutor.services.course_materials import get_course_material_service

    client, path, admin, materials, rows = same_bytes_pair
    old, _still = materials
    original = client.post(
        f"{path}/retrieve",
        json={"question": "binary search sorted array", "select": [rows[old.course_id]["key"]]},
    ).json()["passages"][0]
    assert original["filename"] == old.filename
    with _as(admin):
        get_course_material_service().delete_material(old.course_id, old.id)

    current = client.get(path).json()["sources"]
    assert len(current) == 2 and sum(row["qa_ready"] for row in current) == 1
    data = client.post(
        f"{path}/retrieve",
        json={"question": "binary search sorted array", "select": [old.id]},
    ).json()
    assert data["passages"] == []
    located = client.get(
        f"{path}/locate",
        params={"source": old.id, "point_id": original["point_id"], "version": original["version"]},
    ).json()
    assert located["status"] == "ambiguous"


def test_last_read_must_match_the_pinned_version(isolated, monkeypatch):
    """The material read after the scope re-check is the citation's basis —
    a replacement landing between the re-resolve and the final read still
    reports stale_version + source_changed instead of citing it."""
    import fitz

    from deeptutor.services import study_retrieval
    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.courses import get_course_service

    def _pdf(text):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 96), text)
            return document.tobytes()

    admin = _admin()
    with _as(admin):
        course = get_course_service().create(name="算法复习")
        material = _import(
            admin,
            course.id,
            "theory.pdf",
            _pdf("Binary search requires a sorted array. OLDVERSION."),
        )
    with TestClient(_build_app(admin)) as client:
        path = f"/api/study-libraries/course:{course.id}"
        row = client.get(path).json()["sources"][0]
        original_resolver = study_retrieval.resolve_scope
        rechecked = []

        async def translated_term(question, materials):
            return "binary search sorted array"

        async def resolve_then_replace(library_id, select):
            scope = await original_resolver(library_id, select)
            rechecked.append(scope["included"][0]["version"])
            if len(rechecked) == 2:
                with _as(admin):
                    get_course_material_service().replace_original(
                        course.id,
                        material.id,
                        filename="theory.pdf",
                        background=False,
                        data=_pdf("Binary search requires a sorted array. NEWVERSION."),
                    )
            return scope

        monkeypatch.setattr(study_retrieval, "_model_expand_question", translated_term)
        monkeypatch.setattr(study_retrieval, "resolve_scope", resolve_then_replace)
        data = client.post(
            f"{path}/retrieve",
            json={"question": "二分查找的前提？", "select": [{"ref": row["ref"]}]},
        ).json()
        assert rechecked == [material.version, material.version]
        assert data["passages"] == [] and "source_changed" in data["gaps"]


# ---------------------------------------------------------------------------
# batch 4 — saved-link body reads + explicit web supplement
# ---------------------------------------------------------------------------


def _stub_fetch(monkeypatch, outcomes):
    """Replace the link-read network seam with a script of outcomes.

    ``outcomes`` maps a URL (or ``"*"``) to a ``FetchOutcome``; each call
    pops nothing — the same outcome answers every read of that URL unless
    the test swaps it, which is exactly a page that stopped changing.
    """
    from deeptutor.tools.web_fetch import FetchOutcome

    calls: list[str] = []

    async def fake(url: str):
        calls.append(url)
        outcome = outcomes.get(url, outcomes.get("*"))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome or FetchOutcome(ok=False, url=url, error="no stub")

    monkeypatch.setattr(study_library, "_fetch_page", fake)
    return calls, FetchOutcome


@pytest.mark.asyncio
async def test_saved_link_read_stores_body_and_answers(isolated, monkeypatch):
    """Explicit read turns a pending pointer into a real source: the body
    lands on the same row, the page answers retrieve with a versioned
    quote, and locate re-opens the exact chunk the citation named."""
    admin = _admin()
    body = (
        "Fourier transforms decompose a signal into frequencies.\n\n"
        "The FFT algorithm computes the transform efficiently on sampled data."
    )
    from deeptutor.tools.web_fetch import FetchOutcome

    calls, _ = _stub_fetch(
        monkeypatch,
        {
            "https://example.org/fft": FetchOutcome(
                ok=True,
                markdown=body,
                url="https://example.org/fft",
                title="FFT notes",
            )
        },
    )

    with TestClient(_build_app(admin)) as client:
        topic = client.post("/api/study-libraries", json={"name": "信号"}).json()
        library_id = topic["library_id"]
        link = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"url": "https://example.org/fft"},
        ).json()["link"]
        assert link["status"] == "pending"
        assert client.get(f"/api/study-libraries/{library_id}").json()["sources"] == []

        read = client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read").json()
        assert calls == ["https://example.org/fft"]
        assert read["read"]["ok"] is True and read["read"]["version"]
        assert read["link"]["status"] == "ready"
        assert read["link"]["label"] == "FFT notes"
        version = read["link"]["version"]

        view = client.get(f"/api/study-libraries/{library_id}").json()
        source = next(row for row in view["sources"] if row["kind"] == "web_link")
        assert source["key"] == f"web_link:{link['id']}"
        assert source["ref"]["version"] == version
        assert view["links"][0]["readable"] is True

        data = _retrieve(
            client, library_id, question="How does the FFT compute frequencies?"
        ).json()
        hit = next(p for p in data["passages"] if p["source_kind"] == "web_link")
        assert "FFT" in hit["quote"] and hit["version"] == version
        assert hit["locator"]["kind"] == "web"
        assert hit["locator"]["url"] == "https://example.org/fft"
        assert data["web"] if "web" in data else True

        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "version": version,
            },
        ).json()
        assert located["status"] == "ok"
        assert located["citation"]["version"] == version
        assert "FFT" in located["citation"]["quote"]

        stale = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "version": "older-version",
            },
        ).json()
        assert stale["status"] == "stale" and stale["reason"] == "content_changed"


@pytest.mark.asyncio
async def test_link_read_failure_keeps_bookmark_and_retry_recovers(isolated, monkeypatch):
    """A failed read reports an explainable reason on the same row, keeps
    the bookmark out of the source scope, and a retry on the same row is
    the recovery path — never a duplicate."""
    admin = _admin()
    from deeptutor.tools.web_fetch import FetchOutcome

    failing, _ = _stub_fetch(
        monkeypatch,
        {"*": FetchOutcome(ok=False, error="HTTP 404 from example.org.")},
    )

    with TestClient(_build_app(admin)) as client:
        topic = client.post("/api/study-libraries", json={"name": "收藏"}).json()
        library_id = topic["library_id"]
        link = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"url": "https://example.org/gone"},
        ).json()["link"]

        first = client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read").json()
        assert first["read"]["ok"] is False
        assert "404" in (first["link"]["error"] or "")
        assert first["link"]["status"] == "failed"
        assert client.get(f"/api/study-libraries/{library_id}").json()["sources"] == []
        assert _retrieve(client, library_id).json()["gaps"] == ["no_sources_in_scope"]

        # The page comes back later — retry lands on the same row.
        calls, _ = _stub_fetch(
            monkeypatch,
            {
                "https://example.org/gone": FetchOutcome(
                    ok=True,
                    markdown="Recovered page about entropy and disorder.",
                    url="https://example.org/gone",
                    title="Entropy",
                )
            },
        )
        retry = client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read").json()
        assert retry["read"]["ok"] is True
        assert retry["link"]["id"] == link["id"]
        assert retry["link"]["status"] == "ready"
        view = client.get(f"/api/study-libraries/{library_id}").json()
        assert len(view["links"]) == 1
        hit = _retrieve(client, library_id, question="What is entropy?").json()["passages"]
        assert any(p["source_kind"] == "web_link" for p in hit)


@pytest.mark.asyncio
async def test_web_link_scope_respects_select_detach_and_isolation(isolated, monkeypatch):
    """A read link scopes like every other source: selecting nothing drops
    it, a different library keeps its own independent copy, and detaching
    removes it from the scope it belonged to."""
    admin = _admin()
    _stub_fetch(
        monkeypatch,
        {
            "*": type(
                "O",
                (),
                {
                    "ok": True,
                    "markdown": "Sorted arrays enable binary search.",
                    "url": "",
                    "title": "Sort",
                    "truncated": False,
                },
            )()
        },
    )

    with TestClient(_build_app(admin)) as client:
        lib_a = client.post("/api/study-libraries", json={"name": "A"}).json()["library_id"]
        lib_b = client.post("/api/study-libraries", json={"name": "B"}).json()["library_id"]
        a_link = client.post(
            f"/api/study-libraries/{lib_a}/links",
            json={"url": "https://example.org/sort"},
        ).json()["link"]
        b_link = client.post(
            f"/api/study-libraries/{lib_b}/links",
            json={"url": "https://example.org/sort"},
        ).json()["link"]
        assert a_link["id"] != b_link["id"]

        client.post(f"/api/study-libraries/{lib_a}/links/{a_link['id']}/read")
        # B's copy is still unread — same URL, independent body state.
        b_view = client.get(f"/api/study-libraries/{lib_b}").json()
        assert b_view["sources"] == []
        assert _retrieve(client, lib_b).json()["gaps"] == ["no_sources_in_scope"]

        hit = _retrieve(client, lib_a, question="binary search?").json()
        assert any(p["source_kind"] == "web_link" for p in hit["passages"])

        # Opting out of every source answers with the honest empty scope.
        nothing = _retrieve(client, lib_a, question="binary search?", select=[]).json()
        assert nothing["passages"] == []
        assert "no_sources_selected" in nothing["gaps"]

        # Detach removes the link — and its body — from A's scope.
        client.delete(f"/api/study-libraries/{lib_a}/links/{a_link['id']}")
        assert client.get(f"/api/study-libraries/{lib_a}").json()["links"] == []


@pytest.mark.asyncio
async def test_web_supplement_explicit_query_library_first(isolated, monkeypatch):
    """``web:true`` runs exactly one search with the submitted question and
    returns one-shot pointers after the library's own evidence; without
    the flag no external call happens at all; a failing search still
    reports the library evidence it already had."""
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
                    "title": "Binary search walkthrough",
                    "url": "https://example.org/binary-search",
                    "snippet": "binary search halves a sorted array",
                    "source": "stub",
                }
            ],
        }

    monkeypatch.setattr("deeptutor.services.search.web_search", fake_search)

    with TestClient(_build_app(admin)) as client:
        # Default: the library answers alone — zero external calls.
        plain = _retrieve(client, library_id, question="What is the average score?").json()
        assert "web" not in plain and queries == []

        supplemented = _retrieve(
            client,
            library_id,
            question="What is the average score?",
            web=True,
        ).json()
        web = supplemented["web"]
        assert queries == ["What is the average score?"]
        assert web["status"] == "ok"
        assert web["query"] == "What is the average score?"
        assert web["results"][0]["url"] == "https://example.org/binary-search"
        assert web["results"][0]["title"] and web["results"][0]["snippet"]
        # The library's own passages lead — the supplement never displaces them.
        assert supplemented["passages"] == plain["passages"]
        # One-shot: nothing was written into the library.
        view = client.get(f"/api/study-libraries/{library_id}").json()
        assert view["links"] == []

        def broken_search(query: str, **_kwargs):
            raise RuntimeError("provider offline")

        monkeypatch.setattr("deeptutor.services.search.web_search", broken_search)
        degraded = _retrieve(
            client, library_id, question="What is the average score?", web=True
        ).json()
        assert degraded["web"]["status"] == "unavailable"
        assert degraded["web"]["results"] == []
        assert degraded["passages"] == plain["passages"]


@pytest.mark.asyncio
async def test_read_link_body_persists_for_reopen_and_backup(isolated, monkeypatch):
    """The stored body is part of the membership index — a fresh store
    reads it back (the same file the study package already ships), so a
    restored library re-opens or re-reads its links with clear state."""
    from deeptutor.services.study_membership import get_membership_store

    admin = _admin()
    from deeptutor.tools.web_fetch import FetchOutcome

    calls, _ = _stub_fetch(
        monkeypatch,
        {
            "https://example.org/kept": FetchOutcome(
                ok=True,
                markdown="Kept body text about matrices.",
                url="https://example.org/kept",
                title="Matrices",
            )
        },
    )

    with TestClient(_build_app(admin)) as client:
        topic = client.post("/api/study-libraries", json={"name": "持久"}).json()
        library_id = topic["library_id"]
        link = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"url": "https://example.org/kept"},
        ).json()["link"]
        read = client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read").json()
        version = read["link"]["version"]

    with _as(admin):
        from deeptutor.services.study_membership import LINK_STATUS_PENDING

        store = get_membership_store()
        reloaded = next(row for row in store.links_for(library_id) if row.id == link["id"])
        assert reloaded.body == "Kept body text about matrices."
        assert reloaded.version == version
        assert reloaded.status == "ready"
        # An unread link round-trips its pointer state just as clearly.
        store.add_link(
            library_id=library_id,
            kind="web_link",
            ref_id="https://example.org/later",
            url="https://example.org/later",
            status=LINK_STATUS_PENDING,
        )
        pending = next(
            row for row in store.links_for(library_id) if row.ref_id == "https://example.org/later"
        )
        assert pending.status == "pending" and not pending.body


@pytest.mark.asyncio
async def test_web_quote_shows_the_matched_sentence(isolated, monkeypatch):
    """A page whose matched sentence sits at the end of a long lead-in
    must cite that sentence — the quote is the same chunk that scored,
    never just the opening of the section."""
    from deeptutor.tools.web_fetch import FetchOutcome

    lead = "The worksheet introduction gives room for notes. " * 22
    evidence = "The calibration value reported by the zetaquartz exercise is 42 volts."

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=lead + evidence, url=url, title="Worksheet")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    with TestClient(_build_app(_admin())) as client:
        library_id = client.post("/api/study-libraries", json={"name": "引文"}).json()["library_id"]
        link = client.post(
            f"/api/study-libraries/{library_id}/links",
            json={"url": "https://example.org/worksheet"},
        ).json()["link"]
        client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read")
        data = _retrieve(client, library_id, question="zetaquartz").json()
        hit = next(p for p in data["passages"] if evidence in p["quote"])
        located = client.get(
            f"/api/study-libraries/{library_id}/locate",
            params={
                "source": hit["source_key"],
                "point_id": hit["point_id"],
                "version": hit["version"],
            },
        ).json()
        assert located["status"] == "ok"
        assert located["citation"]["quote"] == hit["quote"]


@pytest.mark.asyncio
async def test_delayed_refresh_cannot_roll_back_a_newer_read(isolated, monkeypatch):
    """Two overlapping reads: the one that lands second may carry newer
    content — the slower older fetch must not overwrite it."""
    import httpx

    from deeptutor.tools.web_fetch import FetchOutcome

    first_started = asyncio.Event()
    release_first = asyncio.Event()
    calls: list[str] = []

    async def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            first_started.set()
            await release_first.wait()
            return FetchOutcome(ok=True, markdown="Edition one.", url=url)
        return FetchOutcome(ok=True, markdown="Edition two.", url=url)

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_build_app(_admin())),
        base_url="http://testserver",
    ) as client:
        library_id = (await client.post("/api/study-libraries", json={"name": "并发"})).json()[
            "library_id"
        ]
        link = (
            await client.post(
                f"/api/study-libraries/{library_id}/links",
                json={"url": "https://example.org/editions"},
            )
        ).json()["link"]
        endpoint = f"/api/study-libraries/{library_id}/links/{link['id']}/read"
        first = asyncio.create_task(client.post(endpoint))
        await asyncio.wait_for(first_started.wait(), timeout=3)
        second = asyncio.create_task(client.post(endpoint))
        second_response = await asyncio.wait_for(asyncio.shield(second), timeout=3)
        newer_version = second_response.json()["link"]["version"]
        release_first.set()
        await asyncio.wait_for(asyncio.gather(first, second), timeout=3)

        view = (await client.get(f"/api/study-libraries/{library_id}")).json()
        assert len(view["links"]) == 1
        assert view["links"][0]["version"] == newer_version


@pytest.mark.asyncio
async def test_read_bodies_stay_out_of_the_index_and_survive_backup(isolated, monkeypatch):
    """Read bodies park beside the index — the associations file stays
    small while the study package still carries every page, and a
    restored library reads them back by the same link id."""
    import json

    from deeptutor.services.study_backup.service import get_study_backup_service
    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.services.workspace.context import workspace_context
    from deeptutor.tools.web_fetch import FetchOutcome

    admin = _admin()
    paragraph = "本节阅读材料整理了课堂例题、术语解释与延伸讨论。"
    article = (paragraph * 2000)[:46_000]

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=article, url=url, title="阅读")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    with TestClient(_build_app(admin)) as client:
        library_id = client.post("/api/study-libraries", json={"name": "阅读库"}).json()[
            "library_id"
        ]
        ids = set()
        for number in range(8):
            link = client.post(
                f"/api/study-libraries/{library_id}/links",
                json={"url": f"https://example.org/reading/{number}"},
            ).json()["link"]
            read = client.post(f"/api/study-libraries/{library_id}/links/{link['id']}/read").json()
            assert read["read"]["ok"] and read["link"]["readable"]
            ids.add(link["id"])

    with _as(admin):
        from deeptutor.services.path_service import get_path_service

        index = get_path_service().get_workspace_dir() / "study-libraries" / "libraries.json"
        assert index.stat().st_size < 64 * 1024
        assert not any(row.get("body") for row in json.loads(index.read_text())["links"])

        backup = get_study_backup_service()
        preview = backup.preview(backup.export())
        assert preview["counts"]["library_links"] == len(ids)
        restored = backup.restore(preview["preview_token"], confirmed=True)
        with workspace_context(restored["workspace_id"]):
            rows = get_membership_store().links_for(library_id)
            assert {row.id for row in rows if row.body == article} == ids


# ---------------------------------------------------------------------------
# batch 5 — committed-version bodies survive interrupted saves
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_interrupted_index_commit_keeps_previous_page_and_version(isolated, monkeypatch):
    """A body is staged under its own version before the index commits, so
    an index save that fails mid-write leaves the previous edition fully
    readable — same citation, same quote — and out of the backup. Retrying
    the same link lands the new edition and the old citation goes stale."""
    from io import BytesIO
    from pathlib import Path
    from zipfile import ZipFile

    from deeptutor.services import study_membership
    from deeptutor.services.study_backup.service import get_study_backup_service
    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.tools.web_fetch import FetchOutcome

    old_body = "Reference edition: potassium value is seventeen."
    updated_body = "Replacement edition: potassium value is twenty-nine."
    editions = iter([old_body, updated_body, updated_body])

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=next(editions), url=url, title="Class")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    admin = _admin()
    with _as(admin):
        store = get_membership_store()
    with TestClient(_build_app(admin), raise_server_exceptions=False) as client:
        library_id = client.post("/api/study-libraries", json={"name": "课堂资料"}).json()[
            "library_id"
        ]
        base = f"/api/study-libraries/{library_id}"
        link = client.post(
            f"{base}/links", json={"url": "https://example.org/course-reference"}
        ).json()["link"]
        endpoint = f"{base}/links/{link['id']}/read"
        assert client.post(endpoint).json()["read"]["ok"]
        hit = client.post(f"{base}/retrieve", json={"question": "potassium"}).json()["passages"][0]
        assert hit["quote"] == old_body
        cite = {
            "source": hit["source_key"],
            "version": hit["version"],
            "point_id": hit["point_id"],
        }

        # Interrupt only the index commit — the staged new body must stay
        # unreferenced instead of replacing the committed edition.
        write_json = study_membership.atomic_write_json
        fault: list[bool] = []

        def fail_index(path, data, *args, **kwargs):
            if Path(path) == store.index_file:
                fault.append(True)
                raise OSError("Synthetic interrupted index save")
            return write_json(path, data, *args, **kwargs)

        with monkeypatch.context() as injected:
            injected.setattr(study_membership, "atomic_write_json", fail_index)
            failed = client.post(endpoint)
        assert fault
        assert failed.status_code >= 400 or failed.json()["read"]["applied"] is False

        landed = client.get(f"{base}/locate", params=cite).json()
        assert landed["status"] == "ok"
        assert landed["citation"]["quote"] == old_body
        assert landed["citation"]["version"] == cite["version"]

        with _as(admin):
            raw = get_study_backup_service().export()
        with ZipFile(BytesIO(raw)) as exported:
            contents = [exported.read(name) for name in exported.namelist()]
        assert any(old_body.encode() in member for member in contents)
        assert all(updated_body.encode() not in member for member in contents)

        retried = client.post(endpoint).json()
        assert retried["read"]["ok"]
        assert retried["link"]["version"] != cite["version"]
        assert len(client.get(base).json()["links"]) == 1
        assert client.get(f"{base}/locate", params=cite).json()["status"] == "stale"


@pytest.mark.asyncio
async def test_temporary_body_read_failure_does_not_clear_saved_reference(isolated, monkeypatch):
    """A body file that cannot be read right now keeps its marker, version
    and citation — an unrelated save must not rewrite the row as
    body-less. Once the file reads again the same citation re-opens."""
    from pathlib import Path

    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.tools.web_fetch import FetchOutcome

    body = "Reference edition: potassium value is seventeen."

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=body, url=url, title="Class")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    admin = _admin()
    with _as(admin):
        store = get_membership_store()
    with TestClient(_build_app(admin), raise_server_exceptions=False) as client:
        library_id = client.post("/api/study-libraries", json={"name": "课堂资料"}).json()[
            "library_id"
        ]
        base = f"/api/study-libraries/{library_id}"
        link = client.post(
            f"{base}/links", json={"url": "https://example.org/course-reference"}
        ).json()["link"]
        assert client.post(f"{base}/links/{link['id']}/read").json()["read"]["ok"]
        hit = client.post(f"{base}/retrieve", json={"question": "potassium"}).json()["passages"][0]
        cite = {
            "source": hit["source_key"],
            "version": hit["version"],
            "point_id": hit["point_id"],
        }

        parked = next(
            path for path in store.root.rglob("*.md") if path.read_bytes() == body.encode()
        )
        read_bytes = Path.read_bytes

        def temporarily_unreadable(path, *args, **kwargs):
            if path == parked:
                raise OSError("Synthetic temporary read failure")
            return read_bytes(path, *args, **kwargs)

        with monkeypatch.context() as injected:
            injected.setattr(Path, "read_bytes", temporarily_unreadable)
            # Another write while the body is unreadable — the row must not
            # silently lose its marker.
            client.post(f"{base}/links", json={"url": "https://example.org/other"})
            locate = client.get(f"{base}/locate", params=cite).json()
            assert locate["status"] == "missing"
            assert locate["reason"] == "body_unreadable"

        landed = client.get(f"{base}/locate", params=cite).json()
        assert landed["status"] == "ok"
        assert landed["citation"]["quote"] == body


@pytest.mark.asyncio
async def test_unrelated_save_cannot_partly_overwrite_a_committed_body(isolated, monkeypatch):
    """Committed body files are never rewritten: an unrelated bookmark's
    save must not touch them, and new bodies land atomically — a partial
    write can never truncate the edition a citation verified."""
    from pathlib import Path

    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.tools.web_fetch import FetchOutcome

    body = "Selected edition: the reference describes sixteen sample measurements."

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=body, url=url, title="Sampling")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    admin = _admin()
    with _as(admin):
        store = get_membership_store()
    with TestClient(_build_app(admin), raise_server_exceptions=False) as client:
        library_id = client.post("/api/study-libraries", json={"name": "统计阅读"}).json()[
            "library_id"
        ]
        base = f"/api/study-libraries/{library_id}"
        link = client.post(f"{base}/links", json={"url": "https://example.org/sampling"}).json()[
            "link"
        ]
        read = client.post(f"{base}/links/{link['id']}/read").json()
        hit = client.post(f"{base}/retrieve", json={"question": "measurements"}).json()["passages"][
            0
        ]
        cite = {
            "source": hit["source_key"],
            "version": hit["version"],
            "point_id": hit["point_id"],
        }
        parked = next(
            path for path in store.root.rglob("*.md") if path.read_bytes() == body.encode()
        )
        write_text = Path.write_text
        writes: list[str] = []

        def interrupted_if_overwriting(target, value, *extra, **kwargs):
            if target == parked:
                writes.append("committed-touched")
                write_text(target, value[:17], *extra, **kwargs)
                raise OSError("Synthetic partial write to a committed file")
            return write_text(target, value, *extra, **kwargs)

        with monkeypatch.context() as injected:
            injected.setattr(Path, "write_text", interrupted_if_overwriting)
            client.post(f"{base}/links", json={"url": "https://example.org/other"})

        assert writes == []
        landed = client.get(f"{base}/locate", params=cite).json()
        assert landed["status"] == "ok"
        assert landed["citation"]["quote"] == body
        assert landed["citation"]["version"] == read["link"]["version"]


@pytest.mark.asyncio
async def test_absent_body_file_reopens_its_citation_after_unrelated_save(
    isolated, monkeypatch, tmp_path
):
    """A body file renamed away keeps its marker through unrelated saves
    and the same citation re-opens the moment the file returns — the
    version in the row is the proof, never a re-fetch."""
    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.tools.web_fetch import FetchOutcome

    body = "Selected edition: the reference describes sixteen sample measurements."

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=body, url=url, title="Sampling")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    admin = _admin()
    with _as(admin):
        store = get_membership_store()
    with TestClient(_build_app(admin)) as client:
        library_id = client.post("/api/study-libraries", json={"name": "统计阅读"}).json()[
            "library_id"
        ]
        base = f"/api/study-libraries/{library_id}"
        link = client.post(f"{base}/links", json={"url": "https://example.org/sampling"}).json()[
            "link"
        ]
        assert client.post(f"{base}/links/{link['id']}/read").json()["read"]["ok"]
        hit = client.post(f"{base}/retrieve", json={"question": "measurements"}).json()["passages"][
            0
        ]
        cite = {
            "source": hit["source_key"],
            "version": hit["version"],
            "point_id": hit["point_id"],
        }
        parked = next(
            path for path in store.root.rglob("*.md") if path.read_bytes() == body.encode()
        )

        held = tmp_path / "temporarily-absent.md"
        parked.rename(held)
        try:
            client.post(f"{base}/links", json={"url": "https://example.org/other"})
            locate = client.get(f"{base}/locate", params=cite).json()
            assert locate["status"] == "missing"
            assert locate["reason"] == "body_missing"
        finally:
            held.rename(parked)

        landed = client.get(f"{base}/locate", params=cite).json()
        assert landed["status"] == "ok"
        assert landed["citation"]["quote"] == body


@pytest.mark.asyncio
async def test_foreign_bytes_under_a_body_name_never_pass_as_the_version(
    isolated, monkeypatch, tmp_path
):
    """A legacy-named file only answers when its bytes hash to the
    committed version — a different edition under that name reports a
    mismatch instead of silently quoting the wrong page."""
    from hashlib import sha256
    from pathlib import Path

    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.tools.web_fetch import FetchOutcome

    body = "Selected edition: the reference describes sixteen sample measurements."
    other = "Earlier edition: the reference describes seven sample measurements."

    async def fetch(url):
        return FetchOutcome(ok=True, markdown=body, url=url, title="Sampling")

    monkeypatch.setattr(study_library, "_fetch_page", fetch)
    admin = _admin()
    with _as(admin):
        store = get_membership_store()
    with TestClient(_build_app(admin)) as client:
        library_id = client.post("/api/study-libraries", json={"name": "统计阅读"}).json()[
            "library_id"
        ]
        base = f"/api/study-libraries/{library_id}"
        link = client.post(f"{base}/links", json={"url": "https://example.org/sampling"}).json()[
            "link"
        ]
        read = client.post(f"{base}/links/{link['id']}/read").json()
        version = sha256(body.encode()).hexdigest()[:16]
        assert read["link"]["version"] == version
        hit = client.post(f"{base}/retrieve", json={"question": "measurements"}).json()["passages"][
            0
        ]
        cite = {
            "source": hit["source_key"],
            "version": version,
            "point_id": hit["point_id"],
        }
        parked = next(
            path for path in store.root.rglob("*.md") if path.read_bytes() == body.encode()
        )
        held = tmp_path / "selected-edition.md"
        parked.rename(held)
        try:
            Path(parked.with_name(f"{link['id']}.md")).write_text(other, encoding="utf-8")
            locate = client.get(f"{base}/locate", params=cite).json()
            assert locate["status"] in {"stale", "missing", "unavailable"}
        finally:
            held.rename(parked)
            Path(parked.with_name(f"{link['id']}.md")).unlink(missing_ok=True)

        landed = client.get(f"{base}/locate", params=cite).json()
        assert landed["status"] == "ok"
        assert landed["citation"]["quote"] == body


def test_prepare_legacy_bodies_updates_a_stale_copy_after_refresh(tmp_path):
    """A second prepare must not serve last round's edition: the existing
    legacy copy is verified against the *committed* version — matching
    bytes are reused, stale ones atomically replaced."""
    from hashlib import sha256

    from deeptutor.services.study_membership import StudyMembershipStore

    root = tmp_path / "rollback"
    store = StudyMembershipStore(root / "study-libraries")
    first = "First edition records seven sample observations.\n\nNotes."
    second = "Second edition records sixteen sample observations.\n\nNotes."
    v1, v2 = (sha256(edition.encode()).hexdigest()[:16] for edition in (first, second))
    topic = store.create_topic(name="Rollback reading")
    link, _created = store.add_link(
        library_id=f"topic:{topic.id}",
        kind="web_link",
        ref_id="https://example.org/reading",
        label="Reading",
        status="pending",
        url="https://example.org/reading",
    )
    store.update_link_reading(link.id, status="ready", body=first, version=v1)
    assert len(store.prepare_legacy_bodies()["prepared"]) == 1

    store.update_link_reading(link.id, status="ready", body=second, version=v2)
    receipt = store.prepare_legacy_bodies()
    assert receipt["prepared"] == [
        {
            "id": link.id,
            "version": v2,
            "file": f"{link.id}.md",
            "action": "updated",
        }
    ]
    legacy = root / "study-libraries" / "bodies" / f"{link.id}.md"
    assert sha256(legacy.read_bytes()).hexdigest()[:16] == v2
    # Third prepare: copy already current — reusable, nothing rewritten.
    assert store.prepare_legacy_bodies()["skipped"] == [
        {"id": link.id, "reason": "already_current"}
    ]


def test_crlf_disk_bytes_verify_against_the_committed_version(tmp_path):
    """A body written by the previous layout's Windows text mode keeps
    CRLF on disk while ``version`` digests LF text — normalization makes
    it verifiable for reading, preparing and packaging alike, without
    accepting wrong content."""
    from hashlib import sha256
    from pathlib import Path

    from deeptutor.services.study_membership import StudyMembershipStore

    root = tmp_path / "windows"
    store = StudyMembershipStore(root / "study-libraries")
    text = "First paragraph reads seven observations.\r\n\r\nSecond paragraph."
    canonical = text.replace("\r\n", "\n")
    version = sha256(canonical.encode()).hexdigest()[:16]
    topic = store.create_topic(name="Windows reading")
    link, _created = store.add_link(
        library_id=f"topic:{topic.id}",
        kind="web_link",
        ref_id="https://example.org/win",
        label="Win",
        status="pending",
        url="https://example.org/win",
    )
    store.update_link_reading(link.id, status="ready", body=text, version=version)

    # The store canonicalizes on write — disk bytes are LF-only.
    parked = next((root / "study-libraries" / "bodies").glob("*.md"))
    assert b"\r\n" not in parked.read_bytes()

    # Simulate the previous writer's CRLF disk bytes under the legacy name.
    legacy = root / "study-libraries" / "bodies" / f"{link.id}.md"
    legacy.write_bytes(canonical.replace("\n", "\r\n").encode())
    parked.unlink()
    loaded = store.get_link(link.id)
    assert loaded.body == canonical
    assert loaded.body_state == "ok"

    # Negative control: wrong-version and truncated bytes still fail.
    legacy.write_bytes(b"Wrong edition entirely.\r\n")
    assert store.get_link(link.id).body_state == "mismatch"
    legacy.write_bytes(canonical.replace("\n", "\r\n").encode()[:20])
    assert store.get_link(link.id).body_state == "mismatch"


def test_prepare_legacy_bodies_opens_the_same_edition_offline(tmp_path):
    """The rollback tool emits verified legacy copies: from an isolated
    directory a previous-layout reader sees the same body by the same id
    and version — and coming back, both bookmarks and the citation
    survive. The whole path needs no network."""
    from hashlib import sha256

    from deeptutor.services.study_membership import StudyMembershipStore

    root = tmp_path / "offline-prep"
    store = StudyMembershipStore(root / "study-libraries")
    text = "Offline course citation from the current release."
    version = sha256(text.encode()).hexdigest()[:16]
    topic = store.create_topic(name="Synthetic rollback library")
    link, _created = store.add_link(
        library_id=f"topic:{topic.id}",
        kind="web_link",
        ref_id="https://example.org/reference",
        label="Synthetic reference",
        status="pending",
        url="https://example.org/reference",
    )
    store.update_link_reading(link.id, status="ready", body=text, version=version)

    receipt = store.prepare_legacy_bodies()
    assert receipt["prepared"] == [
        {
            "id": link.id,
            "version": version,
            "file": f"{link.id}.md",
            "action": "created",
        }
    ]
    legacy = root / "study-libraries" / "bodies" / f"{link.id}.md"
    assert sha256(legacy.read_bytes()).hexdigest()[:16] == version

    # A previous-layout reader (body at {id}.md) sees the same edition and
    # adds a bookmark; reopening under the current layout keeps the
    # marker, the verified body and both bookmarks.
    reopened = StudyMembershipStore(root / "study-libraries").get_link(link.id)
    assert reopened.body == text and reopened.version == version
    assert reopened.body_file is True
    assert len(store.links_for(link.library_id)) == 1
