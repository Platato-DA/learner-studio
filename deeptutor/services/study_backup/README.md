# Study package contract v4

This service snapshots the current authenticated account and installed content-workspace scope. It does not read another runtime home or the old Open Notebook project. It does not import model, embedding, OCR or generation services.

The API router is registered at `/api/study-backup` with the learning surface dependency. Authenticated hosted accounts can export their own current workspace. Auth-disabled exports still require the actual peer IP to be loopback. Preview and restore require a local, auth-disabled recovery instance. A hosted loopback proxy does not enable import. The preview handler parses the uploaded multipart body after the local access check.

| Request | Result |
|---|---|
| `POST /export` | `application/zip`, fixed download name `deeptutor-study-backup.zip` |
| `POST /preview`, multipart field `file` | `{preview_token, package_sha256, schema_version, source, counts, warnings, coverage, expires_at}` |
| `POST /restore`, JSON `{preview_token, workspace_name?, confirmed:true}` | `{workspace_id, display_name, counts, coverage, warnings, replayed, source_unchanged:true, source_context_unchanged:true}` |

`source` has only `workspace_id`, `display_name`, `exported_at`. It records provenance and cannot select a target. `counts` contains `exercises`, `attempts`, `notebooks`, `records`, `manual_notes`, `request_intents`, `relations`, `courses`, `tasks`, `artifact_versions`, `task_sources`, and `learner_doubts`. Relations count saved array entries in metadata (`related_notes`, `related_attempts`, `related_exercises`, `sources`) and exclude tags. Source counts describe saved references and say nothing about current file availability.

Coverage is fixed and checked on import:

```json
{
  "manual_practice": "included",
  "native_notebooks": "included",
  "request_intents": "included",
  "relations": "included_as_saved_references",
  "source_originals": "reference_only",
  "browser_drafts": "separate_export",
  "credentials": "excluded",
  "settings": "excluded",
  "personal_courses": "included",
  "learner_tasks": "included",
  "artifact_versions": "included",
  "task_sources": "included_as_saved_references",
  "conversation_links": "excluded",
  "pending_suggestions": "excluded",
  "institution_access_and_usage": "excluded",
  "learner_doubts": "included",
  "study_pages": "excluded",
  "study_methods": "separate_export"
}
```

The package includes the manual-study SQLite database, native notebook JSON/index, original manual UUID intent files, personal learning spaces, explicitly assigned tasks, and saved questions from the selected workspace. Version 3 retains the space type, subject family, goal details and confirmed syllabus provenance. Version 4 adds saved questions with their original learning space, status and revision. Tasks are read in one transaction and exported as validated JSON, with artifact versions and source references. SQLite uses its backup API under the shared workspace lock, followed by integrity, schema and relational checks. Import retains the original notebook, record, exercise, attempt, space and saved question IDs. It assigns each restored task a stable new ID in the new workspace and retains its course ID and artifact history. Versions 1 through 3 remain restorable with their original coverage. Earlier course rows load as courses with a general subject family.

Study pages depend on workspace-specific original sources, conversations and action receipts. They stay with those records in the original workspace. Account-level study methods can be exported separately from Study Methods as `SKILL.md` or Markdown.

The ZIP includes a versioned manifest and SHA-256/byte count for every payload file. Limits: 50 MiB compressed upload/output, 64 MiB uncompressed, 32 MiB per SQLite file, 4 MiB per JSON file, 2000 ZIP members. Duplicate members, links, traversal/absolute paths, unsupported files/schema, malformed UTF-8, count/hash mismatch and unusable manual database structures fail before a restore workspace is created.

Preview tokens expire after 15 minutes and bind to owner ID, account root and the currently installed workspace ID/directory. They live in account-owned `.runtime/study-backup` state, outside the exported package. Missing, mismatched and expired tokens return 404, 403 and 410 respectively; invalid packages return 422 and oversized HTTP uploads 413.

Confirmed restore creates or resumes a task-owned new folder registered through native `ContentWorkspaceService`. It does not activate the target or overwrite the source workspace. The durable idempotency key includes owner, account root and the exact package SHA-256; completed replay returns the same target without replacing later target edits. An interrupted restore resumes the same reserved target only while existing restored files remain identical; later edits are preserved and produce 409 rather than being overwritten. Browser drafts have their own frontend export/import path.

Source references keep their original identity and version. Reattach a source explicitly when its original is unavailable in the restored workspace. Use the separate authorized workspace migration flow for supported original-file stores and conversation associations. Workspace migration transfers scoped task records, personal courses and related conversations together. It preserves reference provenance and does not change a source identity based on its filename.

## Shared writer/snapshot lock

```python
from deeptutor.services.study_backup.locking import study_data_lock

with study_data_lock(workspace_dir, timeout=30.0):
    # Only then acquire a notebook lock or begin an SQLite write transaction.
    ...
```

`workspace_mutation_lock` is the same function alias. A per-canonical-workspace `RLock` and one outer file lock serialize threads/processes; nested calls in the same thread do not reacquire the file lock. Child processes reset inherited state and close inherited descriptors without unlocking the parent. Related native/manual writer wiring is maintained in their owning modules. Cross-workspace operations must acquire workspace locks in sorted path order. The boundary covers cooperating application writers, not external editors bypassing the protocol.
