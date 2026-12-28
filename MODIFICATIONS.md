# Modifications relative to upstream DeepTutor v1.6.15

Learner Studio is a modified distribution of DeepTutor v1.6.15. This index lists every file that remains modified relative to that upstream tag and where its prominent modification notice lives. Notices for binary and generated public web assets are kept with the source in `docs/legal/web-public/`.

## Run Your Reasoning and conversation recovery

This revision adds three offline Study Pack examples, a verified preview service and an opt-in course tool. Chat displays the observed turn activity and keeps an experiment or source open alongside the conversation. Exact course links now open the authorized Study Desk conversation, preserve its draft and wait for the server to confirm cancellation. The source checkout includes the pack checks and cold acceptance suite.

| File | Notice location | Format reason |
|---|---|---|
| `.dockerignore` | inline source comment | hash comment |
| `.gitattributes` | inline source comment | hash comment |
| `.github/ISSUE_TEMPLATE/bug_report.yml` | inline source comment | hash comment |
| `.github/ISSUE_TEMPLATE/docs.yml` | inline source comment | hash comment |
| `.github/ISSUE_TEMPLATE/feature_request.yml` | inline source comment | hash comment |
| `.github/ISSUE_TEMPLATE/question.yml` | inline source comment | hash comment |
| `.github/pull_request_template.md` | inline source comment | markdown/html comment |
| `.github/workflows/repository-hygiene.yml` | inline source comment | hash comment |
| `.github/workflows/tests.yml` | inline source comment | hash comment |
| `.gitignore` | inline source comment | hash comment |
| `.importlinter` | inline source comment | hash comment |
| `.secrets.baseline` | `.secrets.baseline.modification.md` | format cannot safely carry a source comment |
| `AGENTS.md` | inline source comment | markdown/html comment |
| `CITATION.cff` | inline source comment | hash comment |
| `CODE_OF_CONDUCT.md` | inline source comment | markdown/html comment |
| `CONTRIBUTING.md` | inline source comment | markdown/html comment |
| `LICENSE` | `LICENSE.modification.md` | unknown or unsafe format |
| `MANIFEST.in` | inline source comment | hash comment |
| `README.md` | inline source comment | markdown/html comment |
| `THIRD_PARTY_NOTICES.md` | inline source comment | markdown/html comment |
| `deeptutor/__version__.py` | inline source comment | hash comment |
| `deeptutor/agents/_shared/tool_composition.py` | inline source comment | hash comment |
| `deeptutor/agents/chat/prompts/en/agentic_chat.yaml` | inline source comment | hash comment |
| `deeptutor/agents/chat/prompts/en/chat_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/chat/prompts/zh/agentic_chat.yaml` | inline source comment | hash comment |
| `deeptutor/agents/chat/prompts/zh/chat_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/loop/agent_loop.py` | inline source comment | hash comment |
| `deeptutor/agents/loop/context_budget.py` | inline source comment | hash comment |
| `deeptutor/agents/loop/pipeline.py` | inline source comment | hash comment |
| `deeptutor/agents/loop/prompt_blocks.py` | inline source comment | hash comment |
| `deeptutor/agents/math_animator/capability.py` | inline source comment | hash comment |
| `deeptutor/agents/notebook/prompts/en/analysis_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/notebook/prompts/en/summarize_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/notebook/prompts/zh/summarize_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/question/capability.py` | inline source comment | hash comment |
| `deeptutor/agents/question/mimic_source.py` | inline source comment | hash comment |
| `deeptutor/agents/question/prompts/en/deep_question.yaml` | inline source comment | hash comment |
| `deeptutor/agents/question/prompts/zh/deep_question.yaml` | inline source comment | hash comment |
| `deeptutor/agents/question/request_config.py` | inline source comment | hash comment |
| `deeptutor/agents/visualize/capability.py` | inline source comment | hash comment |
| `deeptutor/agents/visualize/prompts/en/code_generator_agent.yaml` | inline source comment | hash comment |
| `deeptutor/agents/visualize/prompts/zh/code_generator_agent.yaml` | inline source comment | hash comment |
| `deeptutor/api/main.py` | inline source comment | hash comment |
| `deeptutor/api/routers/attachments.py` | inline source comment | hash comment |
| `deeptutor/api/routers/auth.py` | inline source comment | hash comment |
| `deeptutor/api/routers/capabilities.py` | inline source comment | hash comment |
| `deeptutor/api/routers/courses.py` | inline source comment | hash comment |
| `deeptutor/api/routers/dashboard.py` | inline source comment | hash comment |
| `deeptutor/api/routers/file_library.py` | inline source comment | hash comment |
| `deeptutor/api/routers/file_preview.py` | inline source comment | hash comment |
| `deeptutor/api/routers/knowledge.py` | inline source comment | hash comment |
| `deeptutor/api/routers/multi_user.py` | inline source comment | hash comment |
| `deeptutor/api/routers/notebook.py` | inline source comment | hash comment |
| `deeptutor/api/routers/outputs.py` | inline source comment | hash comment |
| `deeptutor/api/routers/reading.py` | inline source comment | hash comment |
| `deeptutor/api/routers/sessions.py` | inline source comment | hash comment |
| `deeptutor/api/routers/settings.py` | inline source comment | hash comment |
| `deeptutor/api/routers/system.py` | inline source comment | hash comment |
| `deeptutor/api/routers/task_board.py` | inline source comment | hash comment |
| `deeptutor/api/routers/tools.py` | inline source comment | hash comment |
| `deeptutor/api/routers/unified_ws.py` | inline source comment | hash comment |
| `deeptutor/api/routers/workspace.py` | inline source comment | hash comment |
| `deeptutor/api/run_server.py` | inline source comment | hash comment |
| `deeptutor/api/security_guard.py` | inline source comment | hash comment |
| `deeptutor/api/utils/http_headers.py` | inline source comment | hash comment |
| `deeptutor/app/container.py` | inline source comment | hash comment |
| `deeptutor/book/__init__.py` | inline source comment | hash comment |
| `deeptutor/book/context.py` | inline source comment | hash comment |
| `deeptutor/book/storage.py` | inline source comment | hash comment |
| `deeptutor/capabilities/explore_context/explorer.py` | inline source comment | hash comment |
| `deeptutor/capabilities/marginnote4/store.py` | inline source comment | hash comment |
| `deeptutor/capabilities/mastery/loop.py` | inline source comment | hash comment |
| `deeptutor/capabilities/mastery/pipeline.py` | inline source comment | hash comment |
| `deeptutor/capabilities/mastery/prompts/zh/mastery_loop.yaml` | inline source comment | hash comment |
| `deeptutor/capabilities/mastery/tools.py` | inline source comment | hash comment |
| `deeptutor/capabilities/prompts/en/turn_status.yaml` | inline source comment | hash comment |
| `deeptutor/capabilities/prompts/zh/turn_status.yaml` | inline source comment | hash comment |
| `deeptutor/core/turn_request.py` | inline source comment | hash comment |
| `deeptutor/knowledge/manager.py` | inline source comment | hash comment |
| `deeptutor/learning/lesson_evidence.py` | inline source comment | hash comment |
| `deeptutor/learning/semantic_assessment.py` | inline source comment | hash comment |
| `deeptutor/learning/service.py` | inline source comment | hash comment |
| `deeptutor/learning/storage.py` | inline source comment | hash comment |
| `deeptutor/learning/topic_materials.py` | inline source comment | hash comment |
| `deeptutor/multi_user/book_access.py` | inline source comment | hash comment |
| `deeptutor/multi_user/identity.py` | inline source comment | hash comment |
| `deeptutor/multi_user/learner_profile.py` | inline source comment | hash comment |
| `deeptutor/multi_user/session_handoff.py` | inline source comment | hash comment |
| `deeptutor/partners/channels/registry.py` | inline source comment | hash comment |
| `deeptutor/reading/catalog_store.py` | inline source comment | hash comment |
| `deeptutor/reading/store.py` | inline source comment | hash comment |
| `deeptutor/runtime/agentic/client.py` | inline source comment | hash comment |
| `deeptutor/runtime/background_leader.py` | inline source comment | hash comment |
| `deeptutor/runtime/banner.py` | inline source comment | hash comment |
| `deeptutor/runtime/bootstrap/builtin_capabilities.py` | inline source comment | hash comment |
| `deeptutor/runtime/coordination/recovery.py` | inline source comment | hash comment |
| `deeptutor/runtime/home.py` | inline source comment | hash comment |
| `deeptutor/runtime/launcher.py` | inline source comment | hash comment |
| `deeptutor/runtime/orchestrator.py` | inline source comment | hash comment |
| `deeptutor/runtime/request_contracts.py` | inline source comment | hash comment |
| `deeptutor/runtime/stream_bus.py` | inline source comment | hash comment |
| `deeptutor/runtime/update_worker.py` | inline source comment | hash comment |
| `deeptutor/services/app_update.py` | inline source comment | hash comment |
| `deeptutor/services/auth.py` | inline source comment | hash comment |
| `deeptutor/services/config/__init__.py` | inline source comment | hash comment |
| `deeptutor/services/config/model_catalog.py` | inline source comment | hash comment |
| `deeptutor/services/config/runtime_settings.py` | inline source comment | hash comment |
| `deeptutor/services/config/settings_draft.py` | inline source comment | hash comment |
| `deeptutor/services/courses.py` | inline source comment | hash comment |
| `deeptutor/services/courses_state.py` | inline source comment | hash comment |
| `deeptutor/services/cron/executor.py` | inline source comment | hash comment |
| `deeptutor/services/cron/repository.py` | inline source comment | hash comment |
| `deeptutor/services/llm/error_mapping.py` | inline source comment | hash comment |
| `deeptutor/services/llm/exceptions.py` | inline source comment | hash comment |
| `deeptutor/services/llm/factory.py` | inline source comment | hash comment |
| `deeptutor/services/llm/metrics.py` | inline source comment | hash comment |
| `deeptutor/services/llm/openai_http_client.py` | inline source comment | hash comment |
| `deeptutor/services/llm/provider_core/base.py` | inline source comment | hash comment |
| `deeptutor/services/llm/provider_core/codebuddy_provider.py` | inline source comment | hash comment |
| `deeptutor/services/llm/provider_core/openai_compat_provider.py` | inline source comment | hash comment |
| `deeptutor/services/llm/provider_core/openai_responses/parsing.py` | inline source comment | hash comment |
| `deeptutor/services/llm/provider_factory.py` | inline source comment | hash comment |
| `deeptutor/services/llm/usage_ledger.py` | inline source comment | hash comment |
| `deeptutor/services/memory/consolidator/prompts/zh/audit_l2.yaml` | inline source comment | hash comment |
| `deeptutor/services/memory/consolidator/prompts/zh/audit_l3.yaml` | inline source comment | hash comment |
| `deeptutor/services/memory/consolidator/prompts/zh/dedup.yaml` | inline source comment | hash comment |
| `deeptutor/services/memory/consolidator/prompts/zh/update_l2.yaml` | inline source comment | hash comment |
| `deeptutor/services/memory/consolidator/prompts/zh/update_l3.yaml` | inline source comment | hash comment |
| `deeptutor/services/memory/prompts/en.yaml` | inline source comment | hash comment |
| `deeptutor/services/model_selection/llm.py` | inline source comment | hash comment |
| `deeptutor/services/notebook/service.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/_install.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/docling/engine.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/factory.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/liteparse/engine.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/markitdown/engine.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/mineru/normalization.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/pymupdf4llm/engine.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/engines/pymupdf4llm/formats.py` | inline source comment | hash comment |
| `deeptutor/services/parsing/service.py` | inline source comment | hash comment |
| `deeptutor/services/partners/runtime_status.py` | inline source comment | hash comment |
| `deeptutor/services/pocketbase_client.py` | inline source comment | hash comment |
| `deeptutor/services/practice/storage.py` | inline source comment | hash comment |
| `deeptutor/services/prompt/language.py` | inline source comment | hash comment |
| `deeptutor/services/rag/factory.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/graphrag/__init__.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/graphrag/config.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/graphrag/pipeline.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/lightrag/config.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/lightrag/pipeline.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/llamaindex/document_loader.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/llamaindex/embedding_adapter.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/llamaindex/pipeline.py` | inline source comment | hash comment |
| `deeptutor/services/rag/pipelines/llamaindex/storage.py` | inline source comment | hash comment |
| `deeptutor/services/rag/preflight.py` | inline source comment | hash comment |
| `deeptutor/services/rag/service.py` | inline source comment | hash comment |
| `deeptutor/services/rag/source_pages.py` | inline source comment | hash comment |
| `deeptutor/services/search/providers/duckduckgo.py` | inline source comment | hash comment |
| `deeptutor/services/search/providers/perplexity.py` | inline source comment | hash comment |
| `deeptutor/services/session/__init__.py` | inline source comment | hash comment |
| `deeptutor/services/session/_turn_runtime_shared.py` | inline source comment | hash comment |
| `deeptutor/services/session/context_builder.py` | inline source comment | hash comment |
| `deeptutor/services/session/event_preview.py` | inline source comment | hash comment |
| `deeptutor/services/session/pocketbase_store.py` | inline source comment | hash comment |
| `deeptutor/services/session/protocol.py` | inline source comment | hash comment |
| `deeptutor/services/session/source_inventory.py` | inline source comment | hash comment |
| `deeptutor/services/session/sqlite_store.py` | inline source comment | hash comment |
| `deeptutor/services/session/turns/executor.py` | inline source comment | hash comment |
| `deeptutor/services/session/turns/lifecycle.py` | inline source comment | hash comment |
| `deeptutor/services/session/turns/request_preparer.py` | inline source comment | hash comment |
| `deeptutor/services/session/usage_statistics.py` | inline source comment | hash comment |
| `deeptutor/services/settings/interface_settings.py` | inline source comment | hash comment |
| `deeptutor/services/settings/provider_edit.py` | inline source comment | hash comment |
| `deeptutor/services/settings/provider_probe.py` | inline source comment | hash comment |
| `deeptutor/services/settings/registry_edit.py` | inline source comment | hash comment |
| `deeptutor/services/storage/attachment_store.py` | inline source comment | hash comment |
| `deeptutor/services/storage/file_library.py` | inline source comment | hash comment |
| `deeptutor/services/subagent/claude_models.py` | inline source comment | hash comment |
| `deeptutor/services/task_board.py` | inline source comment | hash comment |
| `deeptutor/services/web_source/crawler.py` | inline source comment | hash comment |
| `deeptutor/services/web_source/repository.py` | inline source comment | hash comment |
| `deeptutor/services/web_source/snapshot_assets.py` | inline source comment | hash comment |
| `deeptutor/services/workspace/catalog.py` | inline source comment | hash comment |
| `deeptutor/services/workspace/data_migration.py` | inline source comment | hash comment |
| `deeptutor/services/workspace/knowledge.py` | inline source comment | hash comment |
| `deeptutor/services/workspace/service.py` | inline source comment | hash comment |
| `deeptutor/skills/builtin/pdf/SKILL.md` | inline source comment | markdown/html comment |
| `deeptutor/tools/builtin/__init__.py` | inline source comment | hash comment |
| `deeptutor/tools/builtin_specs.py` | inline source comment | hash comment |
| `deeptutor/tools/question/question_extractor.py` | inline source comment | hash comment |
| `deeptutor/tools/tex_chunker.py` | inline source comment | hash comment |
| `deeptutor/tools/web_fetch.py` | inline source comment | hash comment |
| `deeptutor/utils/secret_files.py` | inline source comment | hash comment |
| `deeptutor_cli/README.md` | inline source comment | markdown/html comment |
| `deeptutor_cli/chat.py` | inline source comment | hash comment |
| `deeptutor_cli/config_cmd.py` | inline source comment | hash comment |
| `deeptutor_cli/doctor.py` | inline source comment | hash comment |
| `deeptutor_cli/init_cmd.py` | inline source comment | hash comment |
| `deeptutor_cli/main.py` | inline source comment | hash comment |
| `deeptutor_cli/provider_cmd.py` | inline source comment | hash comment |
| `deeptutor_cli/workspace_cmd.py` | inline source comment | hash comment |
| `docs-for-user/SECURITY_GUARD.md` | inline source comment | markdown/html comment |
| `docs-for-user/SOURCE_VISUALS.md` | inline source comment | markdown/html comment |
| `docs-for-user/workspaces.md` | inline source comment | markdown/html comment |
| `packaging/deeptutor-cli/pyproject.toml` | inline source comment | hash comment |
| `pyproject.toml` | inline source comment | hash comment |
| `requirements/cli.txt` | inline source comment | hash comment |
| `requirements/dev.txt` | inline source comment | hash comment |
| `requirements/server.txt` | inline source comment | hash comment |
| `requirements/video-learning.txt` | inline source comment | hash comment |
| `scripts/pb_setup.py` | inline source comment | hash comment |
| `scripts/prepare_web_package.py` | inline source comment | hash comment |
| `tests/agents/chat/test_agent_loop.py` | inline source comment | hash comment |
| `tests/agents/chat/test_context_budget.py` | inline source comment | hash comment |
| `tests/agents/chat/test_kb_seed_context.py` | inline source comment | hash comment |
| `tests/agents/chat/test_language_prompts.py` | inline source comment | hash comment |
| `tests/agents/math_animator/test_reasoning_retry.py` | inline source comment | hash comment |
| `tests/agents/question/test_pipeline.py` | inline source comment | hash comment |
| `tests/agents/test_base_agent_binding.py` | inline source comment | hash comment |
| `tests/agents/visualize/test_agent_llm_calls.py` | inline source comment | hash comment |
| `tests/api/routers/test_learning_records_access.py` | inline source comment | hash comment |
| `tests/api/test_book_permission_api.py` | inline source comment | hash comment |
| `tests/api/test_book_shared_access.py` | inline source comment | hash comment |
| `tests/api/test_canonical_route_surface.py` | inline source comment | hash comment |
| `tests/api/test_cors_settings.py` | inline source comment | hash comment |
| `tests/api/test_courses_router.py` | inline source comment | hash comment |
| `tests/api/test_file_library_router.py` | inline source comment | hash comment |
| `tests/api/test_file_preview.py` | inline source comment | hash comment |
| `tests/api/test_knowledge_router.py` | inline source comment | hash comment |
| `tests/api/test_main_exception_handler.py` | inline source comment | hash comment |
| `tests/api/test_main_notebook_router.py` | inline source comment | hash comment |
| `tests/api/test_output_files.py` | inline source comment | hash comment |
| `tests/api/test_security_guard.py` | inline source comment | hash comment |
| `tests/api/test_session_handoff.py` | inline source comment | hash comment |
| `tests/api/test_settings_router.py` | inline source comment | hash comment |
| `tests/api/test_system_router.py` | inline source comment | hash comment |
| `tests/api/test_tools_router.py` | inline source comment | hash comment |
| `tests/api/test_unified_ws_turn_runtime.py` | inline source comment | hash comment |
| `tests/api/test_websocket_routing.py` | inline source comment | hash comment |
| `tests/api/test_workspace_router.py` | inline source comment | hash comment |
| `tests/capabilities/test_explore_context_capability.py` | inline source comment | hash comment |
| `tests/capabilities/test_loop_registry.py` | inline source comment | hash comment |
| `tests/capabilities/test_mastery_loop_pipeline.py` | inline source comment | hash comment |
| `tests/capabilities/test_rag_consistency.py` | inline source comment | hash comment |
| `tests/cli/test_chat_cli.py` | inline source comment | hash comment |
| `tests/cli/test_docs_contract.py` | inline source comment | hash comment |
| `tests/cli/test_provider_cli.py` | inline source comment | hash comment |
| `tests/conftest.py` | inline source comment | hash comment |
| `tests/core/test_builtin_tools.py` | inline source comment | hash comment |
| `tests/core/test_capabilities_runtime.py` | inline source comment | hash comment |
| `tests/core/test_prompt_manager.py` | inline source comment | hash comment |
| `tests/knowledge/test_indexing_run.py` | inline source comment | hash comment |
| `tests/multi_user/test_book_permission.py` | inline source comment | hash comment |
| `tests/multi_user/test_guardians.py` | inline source comment | hash comment |
| `tests/multi_user/test_learner_profile.py` | inline source comment | hash comment |
| `tests/multi_user/test_learning_policy_http.py` | inline source comment | hash comment |
| `tests/multi_user/test_profile_router.py` | inline source comment | hash comment |
| `tests/multi_user/test_task_board.py` | inline source comment | hash comment |
| `tests/plugins/test_runtime.py` | inline source comment | hash comment |
| `tests/runtime/coordination/test_journal_recovery.py` | inline source comment | hash comment |
| `tests/runtime/test_background_leader.py` | inline source comment | hash comment |
| `tests/runtime/test_launcher.py` | inline source comment | hash comment |
| `tests/runtime/test_orchestrator.py` | inline source comment | hash comment |
| `tests/runtime/test_run_server_memory_mode.py` | inline source comment | hash comment |
| `tests/runtime/test_update_worker.py` | inline source comment | hash comment |
| `tests/runtime/test_uvicorn_launch_flags.py` | inline source comment | hash comment |
| `tests/services/config/test_model_catalog_secrets.py` | inline source comment | hash comment |
| `tests/services/config/test_runtime_settings.py` | inline source comment | hash comment |
| `tests/services/config/test_settings_draft.py` | inline source comment | hash comment |
| `tests/services/cron/test_cron_tool.py` | inline source comment | hash comment |
| `tests/services/llm/test_error_mapping.py` | inline source comment | hash comment |
| `tests/services/llm/test_factory_provider_exec.py` | inline source comment | hash comment |
| `tests/services/llm/test_openai_responses_parsing.py` | inline source comment | hash comment |
| `tests/services/llm/test_usage_ledger.py` | inline source comment | hash comment |
| `tests/services/parsing/test_engines.py` | inline source comment | hash comment |
| `tests/services/parsing/test_parse_service.py` | inline source comment | hash comment |
| `tests/services/partners/test_channel_manager.py` | inline source comment | hash comment |
| `tests/services/rag/test_kiwix_pipeline.py` | inline source comment | hash comment |
| `tests/services/rag/test_llamaindex_document_loader.py` | inline source comment | hash comment |
| `tests/services/rag/test_preflight.py` | inline source comment | hash comment |
| `tests/services/sandbox/test_sandbox.py` | inline source comment | hash comment |
| `tests/services/search/test_search_providers.py` | inline source comment | hash comment |
| `tests/services/session/test_capability_routing.py` | inline source comment | hash comment |
| `tests/services/session/test_context_builder.py` | inline source comment | hash comment |
| `tests/services/session/test_trace_memory.py` | inline source comment | hash comment |
| `tests/services/test_app_update.py` | inline source comment | hash comment |
| `tests/services/test_model_catalog.py` | inline source comment | hash comment |
| `tests/services/test_provider_probe.py` | inline source comment | hash comment |
| `tests/services/test_runtime_storage_guard.py` | inline source comment | hash comment |
| `tests/services/test_subagent_backends.py` | inline source comment | hash comment |
| `tests/services/workspace/test_data_migration.py` | inline source comment | hash comment |
| `tests/services/workspace/test_http_scope.py` | inline source comment | hash comment |
| `tests/services/workspace/test_learning_sources_review.py` | inline source comment | hash comment |
| `tests/services/workspace/test_navigation.py` | inline source comment | hash comment |
| `tests/test_packaging_metadata.py` | inline source comment | hash comment |
| `tests/test_release_workflow_guards.py` | inline source comment | hash comment |
| `tests/tools/test_code_execution_guidance.py` | inline source comment | hash comment |
| `tests/tools/test_office_artifact_execution.py` | inline source comment | hash comment |
| `tests/tools/test_pptx_workspace_flow.py` | inline source comment | hash comment |
| `tests/tools/test_rag_tool.py` | inline source comment | hash comment |
| `tests/tools/test_web_fetch.py` | inline source comment | hash comment |
| `tests/video_learning/test_router.py` | inline source comment | hash comment |
| `web/app/(auth)/layout.tsx` | inline source comment | slash comment |
| `web/app/(auth)/login/page.tsx` | inline source comment | slash comment |
| `web/app/(auth)/register/page.tsx` | inline source comment | slash comment |
| `web/app/(utility)/courses/[courseId]/page.tsx` | inline source comment | slash comment |
| `web/app/(utility)/layout.tsx` | inline source comment | slash comment |
| `web/app/(utility)/session-handoff/page.tsx` | inline source comment | slash comment |
| `web/app/(workspace)/kanban/page.tsx` | inline source comment | slash comment |
| `web/app/(workspace)/layout.tsx` | inline source comment | slash comment |
| `web/app/(workspace)/learning/practice/page.tsx` | inline source comment | slash comment |
| `web/app/(workspace)/page.tsx` | inline source comment | slash comment |
| `web/app/globals.css` | inline source comment | CSS block comment |
| `web/app/handoff/page.tsx` | inline source comment | slash comment |
| `web/app/layout.tsx` | inline source comment | slash comment |
| `web/components/Geogebra.tsx` | inline source comment | slash comment |
| `web/components/SessionList.tsx` | inline source comment | slash comment |
| `web/components/ThemeScript.tsx` | inline source comment | slash comment |
| `web/components/access/CapabilityAccessContext.tsx` | inline source comment | slash comment |
| `web/components/access/CapabilityGate.tsx` | inline source comment | slash comment |
| `web/components/access/RequireCapability.tsx` | inline source comment | slash comment |
| `web/components/activity/ActivityOrb.tsx` | inline source comment | slash comment |
| `web/components/agents/agent-icons.tsx` | inline source comment | slash comment |
| `web/components/chat/HistorySessionPicker.tsx` | inline source comment | slash comment |
| `web/components/chat/home/ChatComposer.module.css` | inline source comment | CSS block comment |
| `web/components/chat/home/ChatComposer.tsx` | inline source comment | slash comment |
| `web/components/chat/home/ComposerInput.tsx` | inline source comment | slash comment |
| `web/components/chat/home/ComposerResources.tsx` | inline source comment | slash comment |
| `web/components/chat/home/ContextBudgetChip.tsx` | inline source comment | slash comment |
| `web/components/chat/home/CourseHandoffCard.tsx` | inline source comment | slash comment |
| `web/components/chat/home/CoursePill.tsx` | inline source comment | slash comment |
| `web/components/chat/home/MasterySourcePresentation.tsx` | inline source comment | slash comment |
| `web/components/chat/home/ModelSelector.tsx` | inline source comment | slash comment |
| `web/components/chat/home/SessionLoadingView.tsx` | inline source comment | slash comment |
| `web/components/chat/home/SessionViewerPanel.tsx` | inline source comment | slash comment |
| `web/components/chat/home/StandaloneComposer.tsx` | inline source comment | slash comment |
| `web/components/chat/home/StarterSuggestions.tsx` | inline source comment | slash comment |
| `web/components/chat/home/TurnNavigator.tsx` | inline source comment | slash comment |
| `web/components/chat/preview/FilePreviewDrawer.tsx` | inline source comment | slash comment |
| `web/components/chat/space/ChatSpaceMenu.tsx` | inline source comment | slash comment |
| `web/components/common/AssistantResponse.tsx` | inline source comment | slash comment |
| `web/components/common/InlineFileCard.tsx` | inline source comment | slash comment |
| `web/components/common/MarkdownRenderer.tsx` | inline source comment | slash comment |
| `web/components/common/Modal.tsx` | inline source comment | slash comment |
| `web/components/common/MotionProvider.tsx` | inline source comment | slash comment |
| `web/components/common/PickerShell.tsx` | inline source comment | slash comment |
| `web/components/common/RichInlineMarkdown.tsx` | inline source comment | slash comment |
| `web/components/common/RichMarkdownRenderer.tsx` | inline source comment | slash comment |
| `web/components/common/SimpleMarkdownRenderer.tsx` | inline source comment | slash comment |
| `web/components/common/ToastViewport.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseDialog.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseNextStep.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseProgress.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseResources.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseScope.tsx` | inline source comment | slash comment |
| `web/components/courses/CourseSyllabus.tsx` | inline source comment | slash comment |
| `web/components/courses/CoursesShelf.tsx` | inline source comment | slash comment |
| `web/components/courses/OrganizedSessionList.tsx` | inline source comment | slash comment |
| `web/components/knowledge/CreateKbModal.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbDocumentList.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbDocumentsSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbFilePreview.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbFilesTab.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbGitHubSourcesSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbIndexingRun.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbLinkedFoldersSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbMarginNoteDevicesSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbSettingsSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbStatusBadge.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KbWebSourcesSection.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KnowledgeBaseDetail.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KnowledgeEngineIcon.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KnowledgeHome.tsx` | inline source comment | slash comment |
| `web/components/knowledge/KnowledgePage.tsx` | inline source comment | slash comment |
| `web/components/layout/AppShell.tsx` | inline source comment | slash comment |
| `web/components/layout/FeaturePage.tsx` | inline source comment | slash comment |
| `web/components/learning/ActivityLibrary.tsx` | inline source comment | slash comment |
| `web/components/learning/LearningWays.tsx` | inline source comment | slash comment |
| `web/components/learning/LibraryWorkspace.tsx` | inline source comment | slash comment |
| `web/components/learning/practice/PracticeImport.tsx` | inline source comment | slash comment |
| `web/components/learning/practice/PracticePage.tsx` | inline source comment | slash comment |
| `web/components/learning/practice/ReviewHome.tsx` | inline source comment | slash comment |
| `web/components/math-animator/MathAnimatorViewer.tsx` | inline source comment | slash comment |
| `web/components/memory/MemoryGraph.tsx` | inline source comment | slash comment |
| `web/components/memory/MemoryRunPanel.tsx` | inline source comment | slash comment |
| `web/components/memory/MemorySection.tsx` | inline source comment | slash comment |
| `web/components/memory/MemoryWorkbench.tsx` | inline source comment | slash comment |
| `web/components/notebook/NotebookConsole.tsx` | inline source comment | slash comment |
| `web/components/notebook/NotebookRecordActions.tsx` | inline source comment | slash comment |
| `web/components/notebook/NotebookRecordRow.tsx` | inline source comment | slash comment |
| `web/components/notebook/SaveToNotebookModal.tsx` | inline source comment | slash comment |
| `web/components/partners/PartnerComposer.tsx` | inline source comment | slash comment |
| `web/components/partners/group/PartnerSeat.tsx` | inline source comment | slash comment |
| `web/components/quiz/FollowupChatComposer.tsx` | inline source comment | slash comment |
| `web/components/quiz/QuizFollowupTabBody.tsx` | inline source comment | slash comment |
| `web/components/quiz/QuizViewer.tsx` | inline source comment | slash comment |
| `web/components/reading/AnnotationList.tsx` | inline source comment | slash comment |
| `web/components/reading/ReaderPane.tsx` | inline source comment | slash comment |
| `web/components/reading/TextUnitView.tsx` | inline source comment | slash comment |
| `web/components/reading/library/AddMaterialsDialog.tsx` | inline source comment | slash comment |
| `web/components/reading/library/FolderDialog.tsx` | inline source comment | slash comment |
| `web/components/reading/library/LibraryShell.tsx` | inline source comment | slash comment |
| `web/components/reading/library/MaterialLibrary.tsx` | inline source comment | slash comment |
| `web/components/reading/library/ReadingFolder.tsx` | inline source comment | slash comment |
| `web/components/reading/library/ReadingLibrary.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace-menu-context.ts` | inline source comment | slash comment |
| `web/components/reading/workspace/LegacyWatchingSession.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/MediaReadingStage.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/ReadAloudButton.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/ReadingCompanion.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/ReadingComposer.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/ReadingPanelSeparator.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/ReadingWorkspace.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/SourceNavigator.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/WorkspaceChrome.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/WorkspaceMenu.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/dialogs.tsx` | inline source comment | slash comment |
| `web/components/reading/workspace/useLearningMode.ts` | inline source comment | slash comment |
| `web/components/reading/workspace/useReadingPanelLayout.ts` | inline source comment | slash comment |
| `web/components/reading/workspace/useReadingWorkspace.ts` | inline source comment | slash comment |
| `web/components/research/ResearchOutlineEditor.tsx` | inline source comment | slash comment |
| `web/components/settings/CodexOAuthCard.tsx` | inline source comment | slash comment |
| `web/components/settings/EmbeddingModelUsage.tsx` | inline source comment | slash comment |
| `web/components/settings/ProvidersWorkspace.tsx` | inline source comment | slash comment |
| `web/components/settings/RegistryControls.tsx` | inline source comment | slash comment |
| `web/components/settings/ServiceConfigEditor.tsx` | inline source comment | slash comment |
| `web/components/settings/ServicePreviewPanel.tsx` | inline source comment | slash comment |
| `web/components/settings/SettingsNav.tsx` | inline source comment | slash comment |
| `web/components/settings/SettingsOverview.tsx` | inline source comment | slash comment |
| `web/components/settings/SettingsPageContent.tsx` | inline source comment | slash comment |
| `web/components/settings/SettingsToolbar.tsx` | inline source comment | slash comment |
| `web/components/settings/SubagentSettingsEditor.tsx` | inline source comment | slash comment |
| `web/components/settings/ThemePreviewCard.tsx` | inline source comment | slash comment |
| `web/components/settings/VoiceModelFields.tsx` | inline source comment | slash comment |
| `web/components/sidebar/SidebarNav.tsx` | inline source comment | slash comment |
| `web/components/sidebar/SidebarShell.tsx` | inline source comment | slash comment |
| `web/components/sidebar/UtilitySidebar.tsx` | inline source comment | slash comment |
| `web/components/sidebar/VersionBadge.tsx` | inline source comment | slash comment |
| `web/components/sidebar/WorkspaceSidebar.tsx` | inline source comment | slash comment |
| `web/components/sidebar/nav-entries.ts` | inline source comment | slash comment |
| `web/components/space/ChatHistorySection.tsx` | inline source comment | slash comment |
| `web/components/space/PersonasSection.tsx` | inline source comment | slash comment |
| `web/components/space/SkillsSection.tsx` | inline source comment | slash comment |
| `web/components/space/SpaceDashboard.tsx` | inline source comment | slash comment |
| `web/components/space/SpaceMain.tsx` | inline source comment | slash comment |
| `web/components/space/learning/MasteryComposer.tsx` | inline source comment | slash comment |
| `web/components/ui/ConfirmDialog.tsx` | inline source comment | slash comment |
| `web/components/visualize/VisualizationViewer.tsx` | inline source comment | slash comment |
| `web/components/visualize/svg-theme.css` | inline source comment | CSS block comment |
| `web/components/whisper/WhisperRoomChip.tsx` | inline source comment | slash comment |
| `web/components/workspaces/SystemWorkspaceSnapshot.tsx` | inline source comment | slash comment |
| `web/components/workspaces/WorkspacePill.tsx` | inline source comment | slash comment |
| `web/components/workspaces/WorkspaceResourcePicker.tsx` | inline source comment | slash comment |
| `web/context/AppShellContext.tsx` | inline source comment | slash comment |
| `web/context/QuizFollowupContext.tsx` | inline source comment | slash comment |
| `web/contracts/generated/api.ts` | inline source comment | generated TypeScript notice is made reproducible by the generator |
| `web/contracts/generated/turn-protocol.ts` | inline source comment | generated TypeScript notice is made reproducible by the generator |
| `web/contracts/schema/openapi.json` | `web/contracts/schema/openapi.json.modification.md` | format cannot safely carry a source comment |
| `web/contracts/schema/turn-protocol.json` | `web/contracts/schema/turn-protocol.json.modification.md` | format cannot safely carry a source comment |
| `web/features/capabilities/presentation.tsx` | inline source comment | slash comment |
| `web/features/chat/ChatStateAdapter.tsx` | inline source comment | slash comment |
| `web/features/chat/components/ChatWorkspace.tsx` | inline source comment | slash comment |
| `web/features/chat/controllers/buildStartTurnInput.ts` | inline source comment | slash comment |
| `web/features/chat/controllers/reply-language-save.ts` | inline source comment | slash comment |
| `web/features/chat/controllers/useChatRouteSession.ts` | inline source comment | slash comment |
| `web/features/chat/messages/ChatMessageList.tsx` | inline source comment | slash comment |
| `web/features/chat/messages/UsageFooter.tsx` | inline source comment | slash comment |
| `web/features/chat/model/start-turn.ts` | inline source comment | slash comment |
| `web/features/chat/trace/ActivityOrb.tsx` | inline source comment | slash comment |
| `web/features/chat/trace/TracePresentation.tsx` | inline source comment | slash comment |
| `web/features/chat/trace/memory.ts` | inline source comment | slash comment |
| `web/features/chat/transport/TurnRuntimeClient.ts` | inline source comment | slash comment |
| `web/features/chat/transport/reconnect-policy.ts` | inline source comment | slash comment |
| `web/features/knowledge/api/client.ts` | inline source comment | slash comment |
| `web/features/knowledge/components/engines/EngineDetail.tsx` | inline source comment | slash comment |
| `web/features/runtime-status/TurnCoordinationSettings.tsx` | inline source comment | slash comment |
| `web/features/settings/components/UsageActivity.tsx` | inline source comment | slash comment |
| `web/features/settings/navigation/settings-access.ts` | inline source comment | slash comment |
| `web/features/settings/navigation/settings-nav.ts` | inline source comment | slash comment |
| `web/features/settings/navigation/settings-pages.ts` | inline source comment | slash comment |
| `web/features/settings/sections/AboutSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/ArchivedChatsSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/CapabilitiesSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/DataMigrationSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/DocumentParsingSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/LearnerProfileSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/UsageSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/WorkspaceSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/models/EmbeddingSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/sections/models/VoiceSettingsSection.tsx` | inline source comment | slash comment |
| `web/features/settings/store/SettingsStore.tsx` | inline source comment | slash comment |
| `web/hooks/useAuthStatus.ts` | inline source comment | slash comment |
| `web/hooks/useKnowledgeBases.ts` | inline source comment | slash comment |
| `web/hooks/useModalDialog.ts` | inline source comment | slash comment |
| `web/hooks/useTopicSourceLibrary.ts` | inline source comment | slash comment |
| `web/hooks/useVoiceRecorder.ts` | inline source comment | slash comment |
| `web/i18n/I18nClientBridge.tsx` | inline source comment | slash comment |
| `web/i18n/I18nProvider.tsx` | inline source comment | slash comment |
| `web/i18n/init.ts` | inline source comment | slash comment |
| `web/i18n/languages.ts` | inline source comment | slash comment |
| `web/lib/app-update.ts` | inline source comment | slash comment |
| `web/lib/auth.ts` | inline source comment | slash comment |
| `web/lib/backend-forward.ts` | inline source comment | slash comment |
| `web/lib/book-api.ts` | inline source comment | slash comment |
| `web/lib/book-types.ts` | inline source comment | slash comment |
| `web/lib/capability-routes.ts` | inline source comment | slash comment |
| `web/lib/chat-export.ts` | inline source comment | slash comment |
| `web/lib/chat-launch-intent.ts` | inline source comment | slash comment |
| `web/lib/chat-outline.ts` | inline source comment | slash comment |
| `web/lib/client-cache.ts` | inline source comment | slash comment |
| `web/lib/composer-keyboard.ts` | inline source comment | slash comment |
| `web/lib/conversation-notebook-save.ts` | inline source comment | slash comment |
| `web/lib/courses-api.ts` | inline source comment | slash comment |
| `web/lib/datetime.ts` | inline source comment | slash comment |
| `web/lib/failed-submissions.ts` | inline source comment | slash comment |
| `web/lib/iframe-html.ts` | inline source comment | slash comment |
| `web/lib/knowledge-helpers.ts` | inline source comment | slash comment |
| `web/lib/learning-api.ts` | inline source comment | slash comment |
| `web/lib/learning-records-api.ts` | inline source comment | slash comment |
| `web/lib/learning-routes.ts` | inline source comment | slash comment |
| `web/lib/llm-options.ts` | inline source comment | slash comment |
| `web/lib/markdown-display.ts` | inline source comment | slash comment |
| `web/lib/mastery-question.ts` | inline source comment | slash comment |
| `web/lib/mastery-session.ts` | inline source comment | slash comment |
| `web/lib/notebook-api.ts` | inline source comment | slash comment |
| `web/lib/pdfjs-loader.ts` | inline source comment | slash comment |
| `web/lib/profile-api.ts` | inline source comment | slash comment |
| `web/lib/provider-branding.ts` | inline source comment | slash comment |
| `web/lib/proxy-policy.ts` | inline source comment | slash comment |
| `web/lib/reading-api.ts` | inline source comment | slash comment |
| `web/lib/reading-workspace-api.ts` | inline source comment | slash comment |
| `web/lib/recovery-principal.ts` | inline source comment | slash comment |
| `web/lib/resource-reuse.ts` | inline source comment | slash comment |
| `web/lib/session-api.ts` | inline source comment | slash comment |
| `web/lib/session-archive.ts` | inline source comment | slash comment |
| `web/lib/settings-extensions.ts` | inline source comment | slash comment |
| `web/lib/settings-readiness.ts` | inline source comment | slash comment |
| `web/lib/space-items.ts` | inline source comment | slash comment |
| `web/lib/streaming-upload-proxy.ts` | inline source comment | slash comment |
| `web/lib/subagents-api.ts` | inline source comment | slash comment |
| `web/lib/task-board-api.ts` | inline source comment | slash comment |
| `web/lib/task-board-store.ts` | inline source comment | slash comment |
| `web/lib/theme.ts` | inline source comment | slash comment |
| `web/lib/usage-statistics.ts` | inline source comment | slash comment |
| `web/lib/workspace-drafts.ts` | inline source comment | slash comment |
| `web/locales/en/app.json` | `web/locales/en/app.json.modification.md` | format cannot safely carry a source comment |
| `web/locales/zh/app.json` | `web/locales/zh/app.json.modification.md` | format cannot safely carry a source comment |
| `web/locales/zh/common.json` | `web/locales/zh/common.json.modification.md` | format cannot safely carry a source comment |
| `web/next.config.js` | inline source comment | slash comment |
| `web/package-lock.json` | `web/package-lock.json.modification.md` | format cannot safely carry a source comment |
| `web/package.json` | `web/package.json.modification.md` | format cannot safely carry a source comment |
| `web/playwright.config.ts` | inline source comment | slash comment |
| `web/proxy.ts` | inline source comment | slash comment |
| `web/public/agent-icons/README.md` | inline source comment | markdown/html comment |
| `web/public/agent-icons/opencode.svg` | `docs/legal/web-public/agent-icons/opencode.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/apple-touch-icon.png` | `docs/legal/web-public/apple-touch-icon.png.modification.md` | format cannot safely carry a source comment |
| `web/public/knowledge-engine-icons/README.md` | inline source comment | markdown/html comment |
| `web/public/logo-ver2.png` | `docs/legal/web-public/logo-ver2.png.modification.md` | format cannot safely carry a source comment |
| `web/public/logo.png` | `docs/legal/web-public/logo.png.modification.md` | format cannot safely carry a source comment |
| `web/public/logo_black.png` | `docs/legal/web-public/logo_black.png.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/aihubmix-color.svg` | `docs/legal/web-public/provider-icons/aihubmix-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/alibabacloud-color.svg` | `docs/legal/web-public/provider-icons/alibabacloud-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/anthropic.svg` | `docs/legal/web-public/provider-icons/anthropic.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/atlascloud.svg` | `docs/legal/web-public/provider-icons/atlascloud.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/azure-color.svg` | `docs/legal/web-public/provider-icons/azure-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/baidu-color.svg` | `docs/legal/web-public/provider-icons/baidu-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/baiducloud-color.svg` | `docs/legal/web-public/provider-icons/baiducloud-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/bailian-color.svg` | `docs/legal/web-public/provider-icons/bailian-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/bocha-color.svg` | `docs/legal/web-public/provider-icons/bocha-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/bytedance-color.svg` | `docs/legal/web-public/provider-icons/bytedance-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/cheaperinference.svg` | `docs/legal/web-public/provider-icons/cheaperinference.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/cohere-color.svg` | `docs/legal/web-public/provider-icons/cohere-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/deepseek-color.svg` | `docs/legal/web-public/provider-icons/deepseek-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/exa-color.svg` | `docs/legal/web-public/provider-icons/exa-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/firecrawl-color.svg` | `docs/legal/web-public/provider-icons/firecrawl-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/gemini-color.svg` | `docs/legal/web-public/provider-icons/gemini-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/githubcopilot.svg` | `docs/legal/web-public/provider-icons/githubcopilot.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/groq.svg` | `docs/legal/web-public/provider-icons/groq.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/jina.svg` | `docs/legal/web-public/provider-icons/jina.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/lmstudio.svg` | `docs/legal/web-public/provider-icons/lmstudio.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/minimax-color.svg` | `docs/legal/web-public/provider-icons/minimax-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/mistral-color.svg` | `docs/legal/web-public/provider-icons/mistral-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/moonshot.svg` | `docs/legal/web-public/provider-icons/moonshot.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/nvidia-color.svg` | `docs/legal/web-public/provider-icons/nvidia-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/ollama.svg` | `docs/legal/web-public/provider-icons/ollama.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/openai.svg` | `docs/legal/web-public/provider-icons/openai.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/perplexity-color.svg` | `docs/legal/web-public/provider-icons/perplexity-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/qwen-color.svg` | `docs/legal/web-public/provider-icons/qwen-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/siliconcloud-color.svg` | `docs/legal/web-public/provider-icons/siliconcloud-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/sources.json` | `docs/legal/web-public/provider-icons/sources.json.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/stepfun-color.svg` | `docs/legal/web-public/provider-icons/stepfun-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/tavily-color.svg` | `docs/legal/web-public/provider-icons/tavily-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/vllm-color.svg` | `docs/legal/web-public/provider-icons/vllm-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/volcengine-color.svg` | `docs/legal/web-public/provider-icons/volcengine-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/xiaomimimo.svg` | `docs/legal/web-public/provider-icons/xiaomimimo.svg.modification.md` | format cannot safely carry a source comment |
| `web/public/provider-icons/zhipu-color.svg` | `docs/legal/web-public/provider-icons/zhipu-color.svg.modification.md` | format cannot safely carry a source comment |
| `web/scripts/build.mjs` | inline source comment | slash comment |
| `web/scripts/copy-pdfjs-assets.mjs` | inline source comment | slash comment |
| `web/scripts/dev.mjs` | inline source comment | slash comment |
| `web/scripts/generate-contracts.mjs` | inline source comment | slash comment |
| `web/scripts/i18n_audit.mjs` | inline source comment | slash comment |
| `web/scripts/route_budgets.mjs` | inline source comment | slash comment |
| `web/shared/api/errors.ts` | inline source comment | slash comment |
| `web/shared/storage/store.ts` | inline source comment | slash comment |
| `web/shared/ui/Button.tsx` | inline source comment | slash comment |
| `web/tailwind.config.js` | inline source comment | slash comment |
| `web/tests/account-role.test.ts` | inline source comment | slash comment |
| `web/tests/app-shell-language-adoption.spec.tsx` | inline source comment | slash comment |
| `web/tests/app-shell-language-bootstrap.test.ts` | inline source comment | slash comment |
| `web/tests/app-update.test.ts` | inline source comment | slash comment |
| `web/tests/archived-chats-settings.spec.tsx` | inline source comment | slash comment |
| `web/tests/attachment-processing-status.spec.tsx` | inline source comment | slash comment |
| `web/tests/book-api-transport.test.ts` | inline source comment | slash comment |
| `web/tests/build-wrapper.test.ts` | inline source comment | slash comment |
| `web/tests/chat-failed-submission-recovery.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat-history-search.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat-launch-intent.test.ts` | inline source comment | slash comment |
| `web/tests/chat-provider-topology.test.ts` | inline source comment | slash comment |
| `web/tests/chat-streaming-status.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat-submission-clock.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat-workspace-binding.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat/ChatWorkspace.smoke.spec.tsx` | inline source comment | slash comment |
| `web/tests/chat/StandaloneComposer.smoke.spec.tsx` | inline source comment | slash comment |
| `web/tests/codex-oauth-client.test.ts` | inline source comment | slash comment |
| `web/tests/composer-keyboard-admission.spec.tsx` | inline source comment | slash comment |
| `web/tests/composer-language-command.spec.tsx` | inline source comment | slash comment |
| `web/tests/composer-reply-fallthrough.spec.tsx` | inline source comment | slash comment |
| `web/tests/composer-resources.spec.tsx` | inline source comment | slash comment |
| `web/tests/consultation-message-reference.spec.tsx` | inline source comment | slash comment |
| `web/tests/course-detail-delete.spec.tsx` | inline source comment | slash comment |
| `web/tests/courses-shelf.spec.tsx` | inline source comment | slash comment |
| `web/tests/dev-heap-ceiling.test.ts` | inline source comment | slash comment |
| `web/tests/e2e/fixtures/task-board.ts` | inline source comment | slash comment |
| `web/tests/e2e/learning-progress.audit.ts` | inline source comment | slash comment |
| `web/tests/e2e/settings-navigation.audit.ts` | inline source comment | slash comment |
| `web/tests/failed-submission-account-isolation.spec.ts` | inline source comment | slash comment |
| `web/tests/guardian-management.test.ts` | inline source comment | slash comment |
| `web/tests/history-session-search.spec.tsx` | inline source comment | slash comment |
| `web/tests/iframe-html.test.ts` | inline source comment | slash comment |
| `web/tests/integration/chat-messages.spec.tsx` | inline source comment | slash comment |
| `web/tests/internal-route-contract.test.ts` | inline source comment | slash comment |
| `web/tests/knowledge-api-boundaries.test.ts` | inline source comment | slash comment |
| `web/tests/language-preferences.test.ts` | inline source comment | slash comment |
| `web/tests/learner-navigation.spec.tsx` | inline source comment | slash comment |
| `web/tests/learning-library-workspaces.spec.tsx` | inline source comment | slash comment |
| `web/tests/learning-records-api.test.ts` | inline source comment | slash comment |
| `web/tests/learning-routes.test.ts` | inline source comment | slash comment |
| `web/tests/learning-source-library.spec.tsx` | inline source comment | slash comment |
| `web/tests/markdown-math-renderer.spec.tsx` | inline source comment | slash comment |
| `web/tests/mastery-source-presentation.spec.tsx` | inline source comment | slash comment |
| `web/tests/media-reading-stage.spec.tsx` | inline source comment | slash comment |
| `web/tests/model-settings-store.spec.tsx` | inline source comment | slash comment |
| `web/tests/notebook-save-cancellation.spec.tsx` | inline source comment | slash comment |
| `web/tests/partial-locale-fallback.spec.ts` | inline source comment | slash comment |
| `web/tests/provider-branding-locale.spec.tsx` | inline source comment | slash comment |
| `web/tests/provider-branding.spec.ts` | inline source comment | slash comment |
| `web/tests/provider-registry-workflow.spec.tsx` | inline source comment | slash comment |
| `web/tests/proxy-policy.test.ts` | inline source comment | slash comment |
| `web/tests/quiz-image-answer.test.ts` | inline source comment | slash comment |
| `web/tests/quiz-option-latex.test.ts` | inline source comment | slash comment |
| `web/tests/quiz/QuizViewer.smoke.spec.tsx` | inline source comment | slash comment |
| `web/tests/reading-composer-resources.spec.tsx` | inline source comment | slash comment |
| `web/tests/reading-learning-mode.spec.tsx` | inline source comment | slash comment |
| `web/tests/reading-mobile-header.spec.tsx` | inline source comment | slash comment |
| `web/tests/reading-panel-layout.spec.tsx` | inline source comment | slash comment |
| `web/tests/reading-text-navigation.spec.tsx` | inline source comment | slash comment |
| `web/tests/reply-language-save.test.ts` | inline source comment | slash comment |
| `web/tests/session-archive.test.ts` | inline source comment | slash comment |
| `web/tests/settings-agent-setup.spec.tsx` | inline source comment | slash comment |
| `web/tests/settings-context-ui-sync.test.ts` | inline source comment | slash comment |
| `web/tests/settings-continuous-navigation.test.ts` | inline source comment | slash comment |
| `web/tests/settings-readiness.test.ts` | inline source comment | slash comment |
| `web/tests/settings-unified-draft.spec.tsx` | inline source comment | slash comment |
| `web/tests/sidebar-defaults.spec.tsx` | inline source comment | slash comment |
| `web/tests/sidebar-lazy-history.spec.tsx` | inline source comment | slash comment |
| `web/tests/space-dashboard-capability-gate.test.ts` | inline source comment | slash comment |
| `web/tests/streaming-upload-proxy.test.ts` | inline source comment | slash comment |
| `web/tests/subagent-harnesses.test.ts` | inline source comment | slash comment |
| `web/tests/subagent-settings-apply.spec.tsx` | inline source comment | slash comment |
| `web/tests/task-board.spec.tsx` | inline source comment | slash comment |
| `web/tests/task-links.spec.tsx` | inline source comment | slash comment |
| `web/tests/trace-stored-expansion.spec.tsx` | inline source comment | slash comment |
| `web/tests/turn-runtime-client.test.ts` | inline source comment | slash comment |
| `web/tests/usage-statistics.spec.tsx` | inline source comment | slash comment |
| `web/tests/visualize/VisualizationViewer.spec.tsx` | inline source comment | slash comment |
| `web/tests/workspace-i18n.spec.ts` | inline source comment | slash comment |
| `web/tests/workspace-navigation.spec.tsx` | inline source comment | slash comment |
| `web/tests/workspace-session-menu.spec.tsx` | inline source comment | slash comment |
| `web/tsconfig.node-tests.json` | `web/tsconfig.node-tests.json.modification.md` | format cannot safely carry a source comment |

Canonical notice text: `Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.`

## Local candidate changes

The current patch updates quiz self-assessment, page-question drafts, course recovery actions, the placement and verification of source citations in explanations, responsive layouts, installer diagnostics, HTTP document delivery and the legacy task-board stream. Course answers also check whether a cited passage supports a claimed direction of change and display neutral section headings alongside verified teaching text. The index above identifies all modified files inherited from DeepTutor v1.6.15. The following additional Learner Studio files were added or revised in this patch.

- `CHANGELOG.md`
- `deeptutor/services/course_materials/answer_gate.py`
- `deeptutor/services/course_materials/answer_headings.py`
- `deeptutor/services/course_materials/grounding.py`
- `deeptutor/services/task_board_legacy.py`
- `docs-for-user/QUICKSTART.md`
- `docs-for-user/images/beta/citation-popup-en.png`
- `docs-for-user/images/beta/citation-popup.png`
- `docs-for-user/images/beta/plan-confirmation-en.png`
- `docs-for-user/images/beta/plan-confirmation.png`
- `docs/learner-studio-ui-motion.md`
- `packaging/macos-fast-install/install-online.sh`
- `scripts/check_brand_assets.py`
- `tests/api/test_selected_source_library.py`
- `tests/scripts/test_install_online_retry.py`
- `tests/services/test_course_citation_placement.py`
- `tests/services/test_course_directional_grounding.py`
- `tests/services/test_course_materials_grounding.py`
- `tests/services/test_course_neutral_section_headings.py`
- `tests/services/test_task_board_bootstrap_reads.py`
- `tests/services/test_task_board_legacy_sources.py`
- `web/components/courses/useSessionDeleteDialog.tsx`
- `web/features/chat/messages/AgendaTaskAction.tsx`
- `web/features/learner-studio/StudioRetrospective.tsx`
- `web/features/learner-studio/StudioSetup.tsx`
- `web/features/learner-studio/StudyCalendar.tsx`
- `web/features/learner-studio/canvas/CanvasDock.tsx`
- `web/features/learner-studio/canvas/CanvasHome.tsx`
- `web/features/learner-studio/canvas/IdeaCanvas.tsx`
- `web/features/learner-studio/canvas/canvas.module.css`
- `web/features/learner-studio/canvas/scatter-layout.ts`
- `web/features/settings/components/MonthlyModelUsage.tsx`
- `web/features/study-desk/GenerateLibraryOutput.tsx`
- `web/features/study-desk/LibraryConversation.tsx`
- `web/features/study-desk/StudyRecoveryActions.tsx`
- `web/hooks/useLocalCalendarDay.ts`
- `web/lib/manual-study-drafts.ts`
- `web/locales/zh/common.json.modification.md`
- `web/tests/canvas-scatter-layout.test.ts`
- `web/tests/e2e/studio-layout-widths.audit.ts`
- `web/tests/learner-studio-ui.spec.tsx`
- `web/tests/source-conversation-drafts.properties.spec.tsx`
- `web/tests/study-desk-recovery.spec.tsx`

Removed files in this patch include the retired quiz judge client and the earlier project banner.

- `web/lib/quiz-judge.ts`
- `web/public/banner.png`
