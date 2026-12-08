"""资料库直接导入 — uploading originals straight into a library.

A course library delegates to its course's own pipeline; a standalone
topic keeps the file in its own ``topic_<id>`` materials namespace (the
bare ``TopicLibrary.id`` — it sanitises losslessly, so a restart
reconcile still finds the index) bound by one membership row. The same
dedupe, parse-job, locate and retrieve rules as course materials apply
untouched — the same bytes never mint a second original and never a
second binding.
"""

from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest

from tests.api import test_study_library
from tests.api.test_study_library import _admin, _as, _build_app

isolated = test_study_library.isolated

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "study_library"


def _topic(client, name="自留库") -> str:
    return client.post("/api/study-libraries", json={"name": name}).json()["library_id"]


def _upload(client, library_id: str, filename: str, data: bytes):
    return client.post(
        f"/api/study-libraries/{library_id}/imports",
        files={"file": (filename, data, "application/octet-stream")},
    )


def _wait_ready(user, owner_id: str, material_id: str, timeout: float = 30.0) -> str:
    """Poll the parse until the material settles — the job runs on a real
    thread, exactly as in production."""
    from deeptutor.services.course_materials import get_course_material_service

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _as(user):
            material = get_course_material_service().get_material(owner_id, material_id)
        if material.status not in {"queued", "parsing"}:
            return material.status
        time.sleep(0.2)
    raise AssertionError("parse did not settle")


def _source_rows(client, library_id: str) -> list[dict]:
    return client.get(f"/api/study-libraries/{library_id}").json()["sources"]


@pytest.mark.asyncio
async def test_topic_library_imports_and_dedupes(isolated):
    """Upload into a fresh topic library: the original lands under the
    bare ``topic_<id>`` owner, shows up as an owned source, and a
    byte-identical re-upload returns the same material and binding."""
    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        owner_id = library_id.split(":", 1)[1]
        deck = (_FIXTURES / "deck.pptx").read_bytes()

        first = _upload(client, library_id, "deck.pptx", deck)
        assert first.status_code == 200, first.text
        receipt = first.json()
        assert receipt["created"] is True
        binding = receipt["binding"]
        assert binding["kind"] == "course_material"
        assert binding["course_id"] == owner_id
        material_id = receipt["material"]["id"]
        assert binding["ref_id"] == material_id and binding["link_id"]

        assert _wait_ready(admin, owner_id, material_id) in {"ready", "partial"}
        rows = _source_rows(client, library_id)
        assert len(rows) == 1
        row = rows[0]
        assert row["kind"] == "course_material"
        assert row["membership"] == "owned"
        assert row["qa_ready"] is True
        assert row["ref"]["course_id"] == owner_id
        assert row["detail"]["owner"]["course_id"] == owner_id

        again = _upload(client, library_id, "deck.pptx", deck)
        assert again.status_code == 200
        retry = again.json()
        assert retry["created"] is False
        assert retry["binding"]["link_id"] == binding["link_id"]
        assert retry["material"]["id"] == material_id
        assert len(_source_rows(client, library_id)) == 1


@pytest.mark.asyncio
async def test_topic_imported_material_answers_and_detaches(isolated):
    """The topic's own upload answers through the standard scope: retrieve
    hits its evidence, detach removes the binding while the original stays
    in the topic namespace."""
    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        pdf = (_FIXTURES / "统计学-示例课件.pdf").read_bytes()
        receipt = _upload(client, library_id, "统计学-示例课件.pdf", pdf).json()
        material_id = receipt["material"]["id"]
        assert _wait_ready(admin, library_id.split(":", 1)[1], material_id) in {
            "ready",
            "partial",
        }

        hit = client.post(
            f"/api/study-libraries/{library_id}/retrieve",
            json={"question": "12、16、20 的平均数？"},
        )
        assert hit.status_code == 200, hit.text
        payload = hit.json()
        assert payload["insufficient"] is False
        assert payload["passages"][0]["material_id"] == material_id

        link_id = receipt["binding"]["link_id"]
        gone = client.delete(f"/api/study-libraries/{library_id}/sources/{link_id}")
        assert gone.status_code == 200
        assert _source_rows(client, library_id) == []

        # The original stays in the topic's own materials store — detaching
        # withdraws the binding only.
        from deeptutor.services.course_materials import list_materials_readonly

        with _as(admin):
            kept = list_materials_readonly(library_id.split(":", 1)[1])
        assert [m.id for m in kept] == [material_id]


@pytest.mark.asyncio
async def test_course_library_import_matches_course_upload(isolated):
    """A course library's import is the course's own pipeline: owned
    membership, syllabus alignment, no membership row."""
    admin = _admin()
    with _as(admin):
        from deeptutor.services.courses import get_course_service

        course = get_course_service().create(name="导入课")
    library_id = f"course:{course.id}"
    with TestClient(_build_app(admin)) as client:
        deck = (_FIXTURES / "deck.pptx").read_bytes()
        receipt = _upload(client, library_id, "deck.pptx", deck)
        assert receipt.status_code == 200, receipt.text
        body = receipt.json()
        assert body["binding"]["course_id"] == course.id
        assert "link_id" not in body["binding"]
        material_id = body["material"]["id"]
        assert _wait_ready(admin, course.id, material_id) in {"ready", "partial"}

        rows = _source_rows(client, library_id)
        ours = [row for row in rows if row["ref_id"] == material_id]
        assert len(ours) == 1 and ours[0]["membership"] == "owned"

        # The course's own materials listing sees it — same store, same view.
        from deeptutor.services.course_materials import list_materials_readonly

        with _as(admin):
            listed = list_materials_readonly(course.id)
        assert material_id in {row.id for row in listed}


@pytest.mark.asyncio
async def test_kb_and_notebook_libraries_refuse_imports(isolated):
    """Kinds with their own import surfaces reject the upload instead of
    filing it under a guessed owner."""
    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        deck = (_FIXTURES / "deck.pptx").read_bytes()
        with _as(admin):
            from deeptutor.services.notebook.service import get_notebook_manager

            notebook = get_notebook_manager().create_notebook(name="拒绝本")
        response = _upload(client, f"notebook:{notebook['id']}", "deck.pptx", deck)
        assert response.status_code == 400
        assert client.post(
            "/api/study-libraries/kb:account:kb:none/imports",
            files={"file": ("deck.pptx", deck)},
        ).status_code in {400, 403, 404}


@pytest.mark.asyncio
async def test_restart_recovers_queued_and_retry_continues(isolated, monkeypatch):
    """The reviewer's restart contract: an import left ``queued`` is
    reconciled to ``interrupted`` when a new service instance opens the
    store — the bare ``topic_<id>`` owner round-trips through the
    directory name — and a retry resumes the same material id."""
    admin = _admin()
    from deeptutor.services.course_materials.service import CourseMaterialService

    monkeypatch.setattr(CourseMaterialService, "_spawn", lambda self, *args, **kwargs: None)
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        owner_id = library_id.split(":", 1)[1]
        deck = (_FIXTURES / "deck.pptx").read_bytes()
        receipt = _upload(client, library_id, "deck.pptx", deck).json()
        material_id = receipt["material"]["id"]
        with _as(admin):
            from deeptutor.services.course_materials import (
                get_course_material_service,
            )

            queued = get_course_material_service().get_material(owner_id, material_id)
        assert queued.status == "queued"

        # A real restart: a fresh service over the same store reconciles
        # the in-flight row instead of leaving it queued forever.
        monkeypatch.undo()
        with _as(admin):
            fresh = CourseMaterialService()
            recovered = fresh.get_material(owner_id, material_id)
        assert recovered.status == "interrupted"

        retry = client.post(f"/api/study-libraries/{library_id}/materials/{material_id}/retry")
        assert retry.status_code == 200, retry.text
        assert retry.json()["material"]["id"] == material_id
        assert _wait_ready(admin, owner_id, material_id) in {"ready", "partial"}


@pytest.mark.asyncio
async def test_library_material_endpoints_follow_the_binding(isolated):
    """Progress, original page, versioned download and retry all work
    through the library-scoped routes — no real course required — and a
    material the library does not see stays hidden."""
    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        other_id = _topic(client, "别的库")
        pdf = (_FIXTURES / "统计学-示例课件.pdf").read_bytes()
        receipt = _upload(client, library_id, "统计学-示例课件.pdf", pdf).json()
        material_id = receipt["material"]["id"]
        owner_id = library_id.split(":", 1)[1]
        assert _wait_ready(admin, owner_id, material_id) in {"ready", "partial"}
        version = receipt["material"]["version"]

        detail = client.get(f"/api/study-libraries/{library_id}/materials/{material_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["material"]["id"] == material_id
        assert detail.json()["job"]["state"] in {"ready", "partial"}

        pages = client.get(f"/api/study-libraries/{library_id}/materials/{material_id}/pages")
        assert pages.status_code == 200
        assert pages.json()["pages"], pages.json()

        page = client.get(f"/api/study-libraries/{library_id}/materials/{material_id}/pages/1")
        assert page.status_code == 200
        assert page.json()["page"]["number"] == 1

        original = client.get(
            f"/api/study-libraries/{library_id}/materials/{material_id}/original",
            params={"version": version},
        )
        assert original.status_code == 200
        assert original.content == pdf

        # A sibling library that never bound this file gets a 404 — no
        # cross-library guessing.
        hidden = client.get(f"/api/study-libraries/{other_id}/materials/{material_id}")
        assert hidden.status_code == 404


@pytest.mark.asyncio
async def test_same_id_sources_open_the_selected_owner(isolated, monkeypatch):
    """Two owners holding identical bytes under the same material id:
    ``?source=<source-row key>`` serves exactly the selected binding's
    file, and a bare id reports the candidate keys instead of picking
    the first."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import service as material_service
    from deeptutor.services.courses import get_course_service
    from tests.api.test_study_library import _import

    admin = _admin()
    deck = (_FIXTURES / "deck.pptx").read_bytes()
    with _as(admin):
        registry = get_course_service()
        owner_a = registry.create(name="算法 A")
        owner_b = registry.create(name="算法 B")
        first = _import(admin, owner_a.id, "老师讲义-A.pptx", deck)
        fixed = iter([uuid.UUID(hex=first.id.removeprefix("cm_") + "0" * 20)])
        with monkeypatch.context() as fixture:
            fixture.setattr(
                material_service,
                "uuid",
                SimpleNamespace(uuid4=lambda: next(fixed, uuid.uuid4())),
            )
            second = _import(admin, owner_b.id, "老师讲义-B.pptx", deck)
    assert first.id == second.id and first.version == second.version

    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client, "两门课讲义")
        for material in (first, second):
            attached = client.post(
                f"/api/study-libraries/{library_id}/sources",
                json={"material_id": material.id, "course_id": material.course_id},
            )
            assert attached.status_code == 200
        rows = {row["ref"]["course_id"]: row for row in _source_rows(client, library_id)}
        assert set(rows) == {owner_a.id, owner_b.id}

        ambiguous = client.get(
            f"/api/study-libraries/{library_id}/materials/{first.id}/original",
            params={"version": first.version},
        )
        assert ambiguous.status_code == 409
        assert set(ambiguous.json()["detail"]["candidates"]) == {
            row["key"] for row in rows.values()
        }

        from urllib.parse import unquote

        for material, filename in ((first, "老师讲义-A"), (second, "老师讲义-B")):
            selected = client.get(
                f"/api/study-libraries/{library_id}/materials/{material.id}/original",
                params={
                    "version": material.version,
                    "source": rows[material.course_id]["key"],
                },
            )
            assert selected.status_code == 200
            header = unquote(selected.headers["Content-Disposition"])
            assert filename in header
            assert selected.content == deck


@pytest.mark.asyncio
async def test_library_pages_reject_a_stale_pinned_version(isolated):
    """A citation's held version must still be the current one: after the
    original is swapped the same ``version`` read reports stale instead
    of silently serving newer text; re-reading with the current version
    opens it."""
    import fitz

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.courses import get_course_service
    from tests.api.test_study_library import _import

    def pdf(text: str) -> bytes:
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 96), text)
            return document.tobytes()

    admin = _admin()
    with _as(admin):
        course = get_course_service().create(name="课件版本")
        saved = _import(admin, course.id, "chapter.pdf", pdf("ORIGINAL001"))
    library_id = f"course:{course.id}"

    with TestClient(_build_app(admin)) as client:
        page_url = f"/api/study-libraries/{library_id}/materials/{saved.id}/pages/1"
        held = {"version": saved.version}
        initial = client.get(page_url, params=held)
        assert initial.status_code == 200 and "ORIGINAL001" in initial.text, initial.text

        with _as(admin):
            revised = get_course_material_service().replace_original(
                course.id,
                saved.id,
                filename="chapter.pdf",
                background=False,
                data=pdf("REVISED002"),
            )
        assert revised.version != saved.version

        stale_page = client.get(page_url, params=held)
        assert stale_page.status_code == 409
        assert "REVISED002" not in stale_page.text
        stale_download = client.get(
            f"/api/study-libraries/{library_id}/materials/{saved.id}/original",
            params=held,
        )
        assert stale_download.status_code == 409

        current = client.get(page_url, params={"version": revised.version})
        assert current.status_code == 200
        assert "REVISED002" in current.text


@pytest.mark.asyncio
async def test_detached_source_leaves_library_reads(isolated):
    """Withdrawing the only binding empties the source list — the
    library's material reads and retry follow that state (404) while
    the original bytes stay kept in the store for re-association."""
    from deeptutor.services.course_materials import get_course_material_service

    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        deck = (_FIXTURES / "deck.pptx").read_bytes()
        receipt = _upload(client, library_id, "deck.pptx", deck).json()
        owner_id = receipt["binding"]["course_id"]
        material = receipt["material"]
        assert _wait_ready(admin, owner_id, material["id"]) in {"ready", "partial"}

        base = f"/api/study-libraries/{library_id}/materials/{material['id']}"
        before = client.get(f"{base}/original", params={"version": material["version"]})
        assert before.status_code == 200

        removed = client.delete(
            f"/api/study-libraries/{library_id}/sources/{receipt['binding']['link_id']}"
        )
        assert removed.status_code == 200
        assert _source_rows(client, library_id) == []

        for method, url, params in (
            ("get", base, None),
            ("get", f"{base}/original", {"version": material["version"]}),
        ):
            result = getattr(client, method)(url, params=params)
            assert result.status_code == 404, (url, result.status_code, result.text)
        retry = client.post(f"{base}/retry")
        assert retry.status_code == 404

    with _as(admin):
        _name, kept = get_course_material_service().read_original(
            owner_id, material["id"], version=material["version"]
        )
    assert kept == deck


@pytest.mark.asyncio
async def test_legacy_topic_owner_key_opens_its_original(isolated):
    """Bindings recorded while the business id itself was the storage
    owner (``topic:<id>``) list a ``course_material:topic:<id>:<mat>``
    key; handing that key back as ``?source=`` resolves the same bound
    original — page text and pinned bytes — with no re-import."""
    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.study_membership import get_membership_store

    admin = _admin()
    deck = (_FIXTURES / "deck.pptx").read_bytes()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client, "既有独立资料")
        with _as(admin):
            original = get_course_material_service().import_material(
                library_id, filename="deck.pptx", data=deck, background=False
            )
            get_membership_store().add_link(
                library_id=library_id,
                kind="course_material",
                ref_id=original.id,
                course_id=library_id,
                label=original.filename,
            )
        base = f"/api/study-libraries/{library_id}"
        source = _source_rows(client, library_id)[0]
        assert source["qa_ready"] and source["ref"]["course_id"] == library_id
        assert source["key"].startswith("course_material:topic:")

        params = {"source": source["key"], "version": source["ref"]["version"]}
        page = client.get(f"{base}/materials/{original.id}/pages/1", params=params)
        download = client.get(f"{base}/materials/{original.id}/original", params=params)
        assert page.status_code == 200 and page.json()["page"]["number"] == 1
        assert download.status_code == 200 and download.content == deck


@pytest.mark.asyncio
async def test_library_import_size_boundary_is_exactly_twenty_five_mib(isolated, monkeypatch):
    """The library import enforces the same ceiling as the course upload:
    exactly 26,214,400 bytes is accepted, one more byte is refused with the
    machine-readable rejection — and neither a material nor a binding is
    minted for the refused upload."""
    from deeptutor.services.course_materials.service import (
        MAX_MATERIAL_BYTES,
        CourseMaterialService,
    )

    monkeypatch.setattr(CourseMaterialService, "_spawn", lambda self, *args, **kwargs: None)
    assert MAX_MATERIAL_BYTES == 25 * 1024 * 1024 == 26_214_400

    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        owner_id = library_id.split(":", 1)[1]

        exact = _upload(client, library_id, "boundary.pdf", b"x" * MAX_MATERIAL_BYTES)
        assert exact.status_code == 200, exact.text
        assert exact.json()["material"]["size_bytes"] == MAX_MATERIAL_BYTES

        oversized = _upload(client, library_id, "oversized.pdf", b"y" * (MAX_MATERIAL_BYTES + 1))
        assert oversized.status_code == 400
        detail = oversized.json()["detail"]
        assert detail["code"] == "file_too_large"
        assert detail["max_bytes"] == MAX_MATERIAL_BYTES
        assert "MiB" in detail["message"]

        # The refused upload minted nothing: the library still holds exactly
        # the one accepted boundary file, in the topic's own namespace.
        assert len(_source_rows(client, library_id)) == 1
        from deeptutor.services.course_materials import list_materials_readonly

        with _as(admin):
            kept = list_materials_readonly(owner_id)
        assert [m.filename for m in kept] == ["boundary.pdf"]


@pytest.mark.asyncio
async def test_library_import_never_whole_reads_the_body(isolated, monkeypatch):
    """Every read the endpoint performs asks for at most one bounded chunk
    plus the oversize probe byte — a 25 MiB upload must never become one
    in-memory read on the API boundary."""
    # Starlette's multipart parser instantiates its own UploadFile — that is
    # the class the endpoint's file object actually belongs to.
    from starlette.datastructures import UploadFile

    from deeptutor.services.course_materials.service import (
        MAX_MATERIAL_BYTES,
        CourseMaterialService,
    )

    monkeypatch.setattr(CourseMaterialService, "_spawn", lambda self, *args, **kwargs: None)
    real_read = UploadFile.read
    requested: list[int] = []

    async def spy_read(self, size: int = -1) -> bytes:
        requested.append(size)
        return await real_read(self, size)

    monkeypatch.setattr(UploadFile, "read", spy_read)

    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)
        exact = _upload(client, library_id, "chunked.pdf", b"z" * MAX_MATERIAL_BYTES)
        assert exact.status_code == 200, exact.text
    assert requested, "the upload must be read through the bounded spool"
    assert -1 not in requested, "a whole-file read defeats the spool"
    assert max(requested) <= 1024 * 1024 + 1


@pytest.mark.asyncio
async def test_import_library_source_path_and_data_entries_dedupe(isolated, monkeypatch):
    """The path entry (the production upload route) and the data compatibility
    entry mint one original for the same bytes — dedupe keys on content, not
    on how the bytes arrived — and the entry refuses ambiguous input."""
    from deeptutor.services.course_materials.service import CourseMaterialService
    from deeptutor.services.study_library import import_library_source

    monkeypatch.setattr(CourseMaterialService, "_spawn", lambda self, *args, **kwargs: None)
    admin = _admin()
    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client)

    deck = (_FIXTURES / "deck.pptx").read_bytes()
    spool = isolated / "spooled-upload.pptx"
    spool.write_bytes(deck)

    with _as(admin):
        via_path = await import_library_source(library_id, filename="deck.pptx", source_path=spool)
        assert via_path["created"] is True
        via_data = await import_library_source(library_id, filename="deck.pptx", data=deck)
        assert via_data["created"] is False
        assert via_data["material"]["id"] == via_path["material"]["id"]
        assert via_data["binding"]["link_id"] == via_path["binding"]["link_id"]
        # The spool file is copied, never moved — the caller owns its cleanup.
        assert spool.read_bytes() == deck

        with pytest.raises(ValueError):
            await import_library_source(library_id, filename="deck.pptx")
        with pytest.raises(ValueError):
            await import_library_source(
                library_id, filename="deck.pptx", data=deck, source_path=spool
            )


@pytest.mark.asyncio
async def test_missing_bound_sibling_keeps_bare_handle_ambiguous(isolated, monkeypatch):
    """Two bound owners, same id and bytes: after one original is deleted
    the binding rows still stand — an explicit ``source`` reaches the
    surviving file (or 404s for the missing one) while the bare id keeps
    reporting ambiguity instead of re-binding to whatever resolves."""
    from types import SimpleNamespace
    import uuid

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials import service as material_service
    from deeptutor.services.courses import get_course_service
    from tests.api.test_study_library import _import

    admin = _admin()
    deck = (_FIXTURES / "deck.pptx").read_bytes()
    with _as(admin):
        registry = get_course_service()
        owner_a = registry.create(name="算法 A")
        owner_b = registry.create(name="算法 B")
        retired = _import(admin, owner_a.id, "讲义-A.pptx", deck)
        fixed = iter([uuid.UUID(hex=retired.id.removeprefix("cm_") + "0" * 20)])
        with monkeypatch.context() as fixture:
            fixture.setattr(
                material_service,
                "uuid",
                SimpleNamespace(uuid4=lambda: next(fixed, uuid.uuid4())),
            )
            live = _import(admin, owner_b.id, "讲义-B.pptx", deck)
    assert retired.id == live.id and retired.version == live.version

    with TestClient(_build_app(admin)) as client:
        library_id = _topic(client, "两门课讲义")
        for material in (retired, live):
            assert (
                client.post(
                    f"/api/study-libraries/{library_id}/sources",
                    json={"material_id": material.id, "course_id": material.course_id},
                ).status_code
                == 200
            )
        rows = {row["ref"]["course_id"]: row for row in _source_rows(client, library_id)}

        with _as(admin):
            get_course_material_service().delete_material(owner_a.id, retired.id)

        base = f"/api/study-libraries/{library_id}/materials/{retired.id}/original"
        gone = client.get(
            base,
            params={
                "source": rows[owner_a.id]["key"],
                "version": retired.version,
            },
        )
        opened = client.get(
            base,
            params={"source": rows[owner_b.id]["key"], "version": live.version},
        )
        bare = client.get(base, params={"version": retired.version})
        assert gone.status_code == 404
        assert opened.status_code == 200 and opened.content == deck
        assert bare.status_code == 409
        assert set(bare.json()["detail"]["candidates"]) == {row["key"] for row in rows.values()}


@pytest.mark.asyncio
async def test_pinned_page_rejects_a_mid_read_replacement(isolated, monkeypatch):
    """A replacement landing between the pinned-version check and the
    page read must not serve newer text under the old pin — the version
    actually read is verified against the pin."""
    import fitz

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials.service import CourseMaterialService
    from deeptutor.services.courses import get_course_service
    from tests.api.test_study_library import _import

    def pdf(text: str) -> bytes:
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 96), text)
            return document.tobytes()

    admin = _admin()
    with _as(admin):
        course = get_course_service().create(name="换版竞争")
        saved = _import(admin, course.id, "chapter.pdf", pdf("BEFORE0001"))
    page_before_hook = CourseMaterialService.page_text

    def page_after_replacement(service, owner, material_id, page_number):
        service.replace_original(
            owner,
            material_id,
            filename="chapter.pdf",
            data=pdf("AFTER0002"),
            background=False,
        )
        return page_before_hook(service, owner, material_id, page_number)

    library_id = f"course:{course.id}"
    with TestClient(_build_app(admin)) as client:
        row = _source_rows(client, library_id)[0]
        url = f"/api/study-libraries/{library_id}/materials/{saved.id}/pages/1"
        params = {"source": row["key"], "version": row["ref"]["version"]}
        first = client.get(url, params=params)
        assert first.status_code == 200 and "BEFORE0001" in first.text

        monkeypatch.setattr(CourseMaterialService, "page_text", page_after_replacement)
        raced = client.get(url, params=params)
        assert raced.status_code == 409 and "AFTER0002" not in raced.text
