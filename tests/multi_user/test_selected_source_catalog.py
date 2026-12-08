"""The real discovery projection carries the FILE-only selection contract."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from deeptutor.api.routers.dashboard import get_source_library
from deeptutor.api.routers.knowledge import list_kb_raw_files
from deeptutor.knowledge.selected_source_library import publish_source_library
from deeptutor.multi_user.knowledge_access import current_kb_manager
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.workspace.context import workspace_context
from deeptutor.services.workspace.knowledge import knowledge_catalog, qualified_kb_id


def _original_library(name: str):
    manager = current_kb_manager()
    raw = manager.base_dir / name / "raw"
    raw.mkdir(parents=True)
    (raw / "chapter.md").write_text("Synthetic selected original.\nSecond line.")
    publish_source_library(manager, name)
    # This extra synthetic field must never reach the discovery API.
    manager.config["knowledge_bases"][name]["api_key"] = "SYNTHETIC-NEVER-EXPOSE"
    manager._save_config()


@pytest.mark.asyncio
async def test_real_source_library_projection_allows_files_not_whole_library(as_user, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    with as_user("catalog-fixture-user"):
        _original_library("Original course")
        workspace = ContentWorkspaceService().create_workspace("Synthetic workspace")
        with workspace_context(workspace["workspace_id"]):
            _original_library("Workspace original")
        response = await get_source_library("knowledge")
        rows = response["items"]
        assert len(rows) == 2
        expected_ids = {
            qualified_kb_id("Original course"),
            qualified_kb_id("Workspace original", workspace["workspace_id"]),
        }
        assert {row["id"] for row in rows} == expected_ids
        for row in rows:
            assert row["metadata"]["source_reading"] is True
            assert row["metadata"]["source_only"] is True
            assert row["metadata"]["reading_status"] == "stored"
            assert row["metadata"]["index_ready"] is False
            assert row["source_reading"] is True
            assert row["status"] == "source_ready"
            assert row["available"] is True
            assert "api_key" not in row["metadata"]
        assert "SYNTHETIC-NEVER-EXPOSE" not in json.dumps(response)
        files = await list_kb_raw_files(qualified_kb_id("Original course"))
        assert [row["name"] for row in files["files"]] == ["chapter.md"]
        assert files["files"][0]["type"] == "file"
        fixture_path = os.environ.get("DEEPTUTOR_SOURCE_PROJECTION_FIXTURE")
        if fixture_path:
            Path(fixture_path).write_text(
                json.dumps(
                    {
                        "source": "real get_source_library on synthetic isolated storage",
                        "response": response,
                        "children": files,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )


def test_existing_indexed_libraries_are_expand_only_under_the_pilot(as_user, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    with as_user("catalog-fixture-user"):
        manager = current_kb_manager()
        (manager.base_dir / "Existing library" / "raw").mkdir(parents=True)
        manager.config.setdefault("knowledge_bases", {})["Existing library"] = {
            "path": "Existing library",
            "rag_provider": "llamaindex",
            "status": "ready",
        }
        manager._save_config()
        [row] = knowledge_catalog()
        assert row["metadata"]["source_reading"] is True
        assert row["metadata"]["source_only"] is False
        assert row["available"] is True


def test_source_only_contract_persists_without_the_pilot_flag(as_user, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_SELECTED_READING", raising=False)
    with as_user("catalog-fixture-user"):
        _original_library("Original course")
        [row] = knowledge_catalog()
        assert row["metadata"]["source_reading"] is True
        assert row["metadata"]["source_only"] is True
        assert row["status"] == "source_ready"
