"""Real content-workspace isolation for practice and native manual notes."""

from uuid import uuid4

import pytest

from deeptutor.api.routers.manual_study import _summary
from deeptutor.services.manual_study.models import AttemptRequest, SourceResolveRequest
from deeptutor.services.manual_study.sources import check_sources, resolve_source
from deeptutor.services.manual_study.store import ManualStudyNotFound, get_manual_study_store
from deeptutor.services.notebook import get_notebook_manager
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.workspace.context import workspace_context


def test_actual_workspace_context_scopes_manual_store_and_native_notes(as_user):
    with as_user("manual-owner", role="admin"):
        workspaces = ContentWorkspaceService()
        a, b = [
            workspaces.create_workspace(name)["workspace_id"] for name in ("Physics", "Languages")
        ]
        with workspace_context(a):
            store_a = get_manual_study_store()
            request = AttemptRequest(
                request_id=uuid4(),
                topic="Physics",
                question="Why?",
                answer="My thought",
                rating="good",
            )
            saved = store_a.submit(request)
            manager = get_notebook_manager()
            notebook = manager.create_notebook("Physics notes")
            note_saved = manager.add_record(
                [notebook["id"]],
                "manual",
                "My physics note",
                "",
                "Human writing.",
                client_request_id=str(uuid4()),
            )
            summary = _summary("America/New_York")
            assert summary["stats"]["attempt_count"] == 1
            assert summary["stats"]["notes_count"] == 1
            assert summary["recent_notes"][0]["notebook_name"] == "Physics notes"
        with workspace_context(b):
            store_b = get_manual_study_store()
            assert store_b.path != store_a.path
            assert store_b.attempts()["total"] == 0
            assert _summary("America/New_York")["stats"]["notes_count"] == 0
            with pytest.raises(ManualStudyNotFound):
                store_b.exercise(saved["exercise"]["id"])
        with workspace_context(a):
            assert get_manual_study_store() is store_a
            assert get_manual_study_store().exercise(saved["exercise"]["id"]) == saved["exercise"]
            assert "output" not in _summary("America/New_York")["recent_notes"][0]
            assert (
                manager.get_record(notebook["id"], note_saved["record"]["id"])["output"]
                == "Human writing."
            )


def test_real_original_catalog_identity_is_not_rebound_across_workspace(as_user):
    from deeptutor.knowledge.selected_source_library import publish_source_library
    from deeptutor.multi_user.knowledge_access import current_kb_manager
    from deeptutor.services.path_service import get_path_service

    with as_user("original-owner", role="admin"):
        workspaces = ContentWorkspaceService()
        a, b = [
            workspaces.create_workspace(name)["workspace_id"] for name in ("Reading A", "Reading B")
        ]
        with workspace_context(a):
            raw_a = get_path_service().get_knowledge_bases_root() / "originals" / "raw"
            raw_a.mkdir(parents=True)
            (raw_a / "same.md").write_text("Original in workspace A", encoding="utf-8")
            publish_source_library(current_kb_manager(), "originals")
            resolved = resolve_source(
                SourceResolveRequest(kb_ref="originals", document_key="same.md")
            )
            assert resolved["source_ref"]["kb_ref"] == f"workspace:{a}:kb:originals"
            assert check_sources([resolved["source_ref"]])["items"][0]["available"]
        with workspace_context(b):
            raw_b = get_path_service().get_knowledge_bases_root() / "originals" / "raw"
            raw_b.mkdir(parents=True)
            (raw_b / "same.md").write_text("Original in workspace A", encoding="utf-8")
            publish_source_library(current_kb_manager(), "originals")
            old = check_sources([resolved["source_ref"]])["items"][0]
            assert not old["available"] and "url" not in old
            # Even identical name and bytes cannot turn A's saved identity into B.
            own = resolve_source(SourceResolveRequest(kb_ref="originals", document_key="same.md"))
            assert own["source_ref"]["kb_ref"] == f"workspace:{b}:kb:originals"
            assert own["source_ref"]["source_digest"] == resolved["source_ref"]["source_digest"]


def test_real_source_account_identity_survives_package_without_cross_account_rebinding(as_user):
    from deeptutor.knowledge.selected_source_library import publish_source_library
    from deeptutor.multi_user.knowledge_access import current_kb_manager
    from deeptutor.services.path_service import get_path_service
    from deeptutor.services.study_backup.service import get_study_backup_service

    def seed_library(name):
        raw = get_path_service().get_knowledge_bases_root() / name / "raw"
        raw.mkdir(parents=True)
        (raw / "same.md").write_text("The exact same original bytes.", encoding="utf-8")
        publish_source_library(current_kb_manager(), name)
        return resolve_source(SourceResolveRequest(kb_ref=name, document_key="same.md"))[
            "source_ref"
        ]

    with as_user("original-account-a"):
        account_ref = seed_library("books")
        assert account_ref["kb_ref"] == "account:kb:books"
        assert len(account_ref["origin_account"]) == 64
        workspaces = ContentWorkspaceService()
        source_workspace = workspaces.create_workspace("Source A")["workspace_id"]
        with workspace_context(source_workspace):
            workspace_ref = seed_library("chapters")
            saved = get_manual_study_store().submit(
                AttemptRequest(
                    request_id=uuid4(),
                    question="My linked question",
                    answer="Human answer",
                    rating="good",
                    sources=[account_ref, workspace_ref],
                )
            )
            assert all(
                row["available"] for row in check_sources([account_ref, workspace_ref])["items"]
            )
            package = get_study_backup_service().export()
        service = get_study_backup_service()
        preview = service.preview(package)
        restored_a = service.restore(
            preview["preview_token"], confirmed=True, workspace_name="Same account copy"
        )
        with workspace_context(restored_a["workspace_id"]):
            stored = get_manual_study_store().exercise(saved["exercise"]["id"])["sources"]
            assert stored == [account_ref, workspace_ref]
            checked = check_sources(stored)["items"]
            assert checked[0]["available"]
            assert not checked[1]["available"] and "url" not in checked[1]

    with as_user("original-account-b"):
        own_b = seed_library("books")
        assert own_b["kb_ref"] == account_ref["kb_ref"]
        assert own_b["source_digest"] == account_ref["source_digest"]
        assert own_b["origin_account"] != account_ref["origin_account"]
        assert check_sources([own_b])["items"][0]["available"]
        service_b = get_study_backup_service()
        preview_b = service_b.preview(package)
        restored_b = service_b.restore(
            preview_b["preview_token"], confirmed=True, workspace_name="Imported A package"
        )
        with workspace_context(restored_b["workspace_id"]):
            stored = get_manual_study_store().exercise(saved["exercise"]["id"])["sources"]
            assert stored == [account_ref, workspace_ref]
            assert all(
                not row["available"] and "url" not in row for row in check_sources(stored)["items"]
            )
            # Old origin-less refs are retained, never relabeled as B's own.
            legacy = {key: value for key, value in account_ref.items() if key != "origin_account"}
            old = check_sources([legacy])["items"][0]
            assert (
                not old["available"]
                and "url" not in old
                and "origin_account" not in old["source_ref"]
            )
