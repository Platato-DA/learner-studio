"""Real local HTTP/disk/config coverage of originals-only material libraries."""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.knowledge.manager import KnowledgeBaseManager
from deeptutor.knowledge.selected_source_library import read_versioned_original

module = importlib.import_module("deeptutor.api.routers.knowledge")


def _forbidden(*args, **kwargs):
    raise AssertionError("source-only upload accessed an AI/indexing path")


@pytest.fixture
def local_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    monkeypatch.setattr("deeptutor.services.pocketbase_client.is_pocketbase_enabled", lambda: False)
    manager = KnowledgeBaseManager(base_dir=str(tmp_path / "kbs"))
    monkeypatch.setattr(module, "get_kb_manager", lambda: manager)
    monkeypatch.setattr(module, "_resolve_embedding_form", _forbidden)
    monkeypatch.setattr(module, "_assert_provider_ready", _forbidden)
    monkeypatch.setattr(module, "run_initialization_task", _forbidden)
    monkeypatch.setattr(module, "run_upload_processing_task", _forbidden)
    monkeypatch.setattr(module, "_freeze_append_indexing", _forbidden)
    app = FastAPI()
    app.include_router(module.router, prefix="/api")
    with TestClient(app) as client:
        yield client, manager


def _create(client, name="notes", content="原创课堂内容。\n第二行保留原始位置。".encode()):
    return client.post(
        "/api/knowledge-bases",
        data={"name": name},
        files=[("files", ("chapter.md", content, "text/markdown"))],
    )


def test_upload_policy_explicitly_selects_original_file_mode(local_api):
    client, _ = local_api
    response = client.get("/api/knowledge-bases/supported-file-types")
    assert response.status_code == 200
    policy = response.json()
    assert policy["source_reading"] is True
    assert set(policy["extensions"]) == {".md", ".markdown", ".txt", ".pdf", ".pptx", ".docx"}
    assert policy["max_file_size_bytes"] == 5 * 1024 * 1024
    assert policy["max_files"] == 12


def test_create_append_restart_preserves_originals_without_index_receipts(local_api):
    client, manager = local_api
    content = "原创课堂内容。\n第二行保留原始位置。".encode()
    response = _create(client, content=content)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "source_ready"
    assert response.json()["task_id"] is None
    assert response.json()["index_ready"] is False
    raw = manager.base_dir / "notes" / "raw"
    assert (raw / "chapter.md").read_bytes() == content

    appended = client.post(
        "/api/knowledge-bases/notes/upload",
        files=[("files", ("extra.txt", b"A second complete original.", "text/plain"))],
    )
    assert appended.status_code == 200, appended.text
    assert appended.json()["task_id"] is None
    assert (raw / "extra.txt").read_bytes() == b"A second complete original."

    restarted = KnowledgeBaseManager(base_dir=str(manager.base_dir))
    assert "notes" in restarted.list_knowledge_bases()
    info = restarted.get_info("notes")
    assert info["status"] == "source_ready"
    assert info["metadata"]["source_only"] is True
    assert info["statistics"]["raw_documents"] == 2
    assert info["statistics"]["rag_initialized"] is False
    assert info["statistics"]["index_versions"] == []
    entry = json.loads((manager.base_dir / "kb_config.json").read_text())["knowledge_bases"][
        "notes"
    ]
    assert "embedding_selection" not in entry
    assert "last_indexed_at" not in entry
    assert not (manager.base_dir / "notes" / "metadata.json").exists()
    assert sorted(path.name for path in (manager.base_dir / "notes").iterdir()) == ["raw"]


@pytest.mark.parametrize("filename, payload", [("image.png", b"pixels"), ("empty.txt", b"")])
def test_invalid_source_upload_has_no_registered_library(local_api, filename, payload):
    client, manager = local_api
    response = client.post(
        "/api/knowledge-bases",
        data={"name": "bad"},
        files=[("files", (filename, payload, "application/octet-stream"))],
    )
    assert response.status_code == 400
    assert "bad" not in manager.list_knowledge_bases()
    assert not (manager.base_dir / "bad").exists()


def test_existing_unregistered_folder_is_not_overwritten(local_api):
    client, manager = local_api
    existing = manager.base_dir / "notes"
    existing.mkdir(parents=True)
    (existing / "unrelated.txt").write_text("preserve")
    response = _create(client)
    assert response.status_code == 409
    assert (existing / "unrelated.txt").read_text() == "preserve"
    assert not (existing / "raw").exists()


def test_versioned_download_and_text_preview_refuse_changed_source(local_api):
    client, manager = local_api
    content = "第一行\n第二行引用。\r\n第三行".encode()
    assert _create(client, content=content).status_code == 200
    digest = hashlib.sha256(content).hexdigest()
    query = f"?source_digest={digest}"
    raw_url = "/api/knowledge-bases/notes/files/chapter.md" + query
    text_url = "/api/knowledge-bases/notes/file-preview-text/chapter.md" + query
    response = client.get(raw_url)
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["X-Source-Digest"] == digest
    assert response.headers["Cache-Control"] == "private, no-store"
    preview = client.get(text_url)
    assert preview.content == content
    assert preview.headers["X-Content-Type-Options"] == "nosniff"
    assert preview.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert preview.headers["X-Source-Digest"] == digest
    assert preview.headers["Cache-Control"] == "private, no-store"
    (manager.base_dir / "notes" / "raw" / "chapter.md").write_bytes(b"changed version")
    assert client.get(raw_url).status_code == 409
    assert client.get(text_url).status_code == 409
    assert client.get("/api/knowledge-bases/notes/files/chapter.md").content == b"changed version"


def test_office_upload_and_versioned_preview_stay_local(local_api):
    from docx import Document

    client, manager = local_api
    doc = Document()
    doc.add_paragraph("本地课程正文")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Evidence table"
    buffer = io.BytesIO()
    doc.save(buffer)
    raw = buffer.getvalue()
    response = client.post(
        "/api/knowledge-bases",
        data={"name": "office"},
        files=[("files", ("lecture.docx", raw, "application/octet-stream"))],
    )
    assert response.status_code == 200 and response.json()["task_id"] is None
    digest = hashlib.sha256(raw).hexdigest()
    text_url = f"/api/knowledge-bases/office/file-preview-text/lecture.docx?source_digest={digest}"
    preview = client.get(text_url)
    assert preview.status_code == 200 and preview.text == "本地课程正文\nEvidence table"
    assert preview.headers["cache-control"] == "private, no-store"
    (manager.base_dir / "office/raw/lecture.docx").write_bytes(b"new source")
    assert client.get(text_url).status_code == 409


def test_pinned_pdf_preview_returns_the_requested_physical_page(local_api):
    import pymupdf

    client, manager = local_api
    with pymupdf.open() as document:
        for text in ("FIRST PAGE", "SECOND PAGE"):
            document.new_page().insert_text((60, 80), text)
        original = document.tobytes()
    created = client.post(
        "/api/knowledge-bases",
        data={"name": "pages"},
        files=[("files", ("chapter.pdf", original, "application/pdf"))],
    )
    assert created.status_code == 200
    path = "/api/knowledge-bases/pages/file-preview-text/chapter.pdf"
    digest = hashlib.sha256(original).hexdigest()
    response = client.get(path, params={"source_digest": digest, "page": 2})
    assert response.text.strip() == "SECOND PAGE"
    assert response.headers["X-Source-Digest"] == digest
    assert client.get(path, params={"page": 2}).status_code == 422
    (manager.base_dir / "pages/raw/chapter.pdf").write_bytes(b"new source")
    assert client.get(path, params={"source_digest": digest, "page": 2}).status_code == 409


def test_source_library_reindex_is_rejected_before_configuration(local_api):
    client, manager = local_api
    assert _create(client).status_code == 200
    response = client.post("/api/knowledge-bases/notes/reindex")
    assert response.status_code == 409
    assert "向量索引" in response.json()["detail"]
    assert not (manager.base_dir / "notes" / "progress.json").exists()


def test_versioned_reader_rejects_symlink_and_fifo_without_waiting(tmp_path):
    original = tmp_path / "original.txt"
    original.write_bytes(b"snapshot")
    digest = hashlib.sha256(b"snapshot").hexdigest()
    symlink = tmp_path / "link.txt"
    symlink.symlink_to(original)
    with pytest.raises(OSError):
        read_versioned_original(symlink, digest)
    fifo = tmp_path / "pipe.txt"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="safe preview limit"):
        read_versioned_original(fifo, digest)


def test_versioned_reader_returns_the_verified_snapshot(tmp_path):
    original = tmp_path / "original.txt"
    original.write_bytes(b"old original")
    digest = hashlib.sha256(b"old original").hexdigest()
    snapshot = read_versioned_original(original, digest)
    original.write_bytes(b"new original")
    assert snapshot == b"old original"
    with pytest.raises(ValueError, match="changed"):
        read_versioned_original(original, digest)
