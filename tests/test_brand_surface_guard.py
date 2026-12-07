# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Guard user-facing Learner Studio setup/help copy against upstream package drift."""

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
_OPTION_VALUE = r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"'`]+)"""
_OPTIONS = (
    r"(?:[ \t]+(?:--(?:index-url|extra-index-url|find-links|python|target)|-[ift])[= \t]+"
    rf"{_OPTION_VALUE}|[ \t]+--?[\w-]+(?:={_OPTION_VALUE})?)*"
)
_PIP_INSTALL = rf"\bpip(?:3)?[ \t]+install{_OPTIONS}[ \t]+[\"']?"
_PACKAGE_END = r"""(?=$|[ \t\r\n\[`"'<>=!~;])"""
UPSTREAM_INSTALL = re.compile(rf"{_PIP_INSTALL}deeptutor(?:[-_.]cli)?{_PACKAGE_END}", re.I)
LEARNER_STUDIO_INDEX_INSTALL = re.compile(rf"{_PIP_INSTALL}learner[-_.]studio{_PACKAGE_END}", re.I)


def _texts(path: Path) -> str:
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        return "\n".join(f"{key}\n{value}" for key, value in data.items())
    return path.read_text(encoding="utf-8")


def test_agent_setup_prompt_is_learner_studio_branded():
    for lang in ("zh", "en"):
        data = json.loads((ROOT / "web/locales" / lang / "app.json").read_text(encoding="utf-8"))
        prompt = data["settings.agentSetup.prompt"]
        assert "Learner Studio" in prompt
        assert "HKUDS/DeepTutor" not in prompt
        assert "github.com/HKUDS" not in prompt
        assert UPSTREAM_INSTALL.search(prompt) is None


def test_user_facing_runtime_copy_has_no_legacy_package_or_docs_guidance():
    surfaces = [
        ROOT / "web/locales/zh/app.json",
        ROOT / "web/locales/en/app.json",
        ROOT / "web/features/settings/sections/DocumentParsingSettingsSection.tsx",
        ROOT / "web/components/knowledge/KbWebSourcesSection.tsx",
        ROOT / "web/components/knowledge/KbGitHubSourcesSection.tsx",
        ROOT / "deeptutor/api/routers/settings.py",
        ROOT / "deeptutor/services/parsing/engines/docling/engine.py",
        ROOT / "deeptutor/services/parsing/engines/liteparse/engine.py",
        ROOT / "deeptutor/services/parsing/engines/markitdown/engine.py",
        ROOT / "deeptutor_cli/doctor.py",
        ROOT / "deeptutor/runtime/launcher.py",
        ROOT / "deeptutor/agents/math_animator/capability.py",
        ROOT / "deeptutor/agents/visualize/capability.py",
        ROOT / "deeptutor/api/routers/knowledge.py",
        ROOT / "deeptutor/api/security_guard.py",
        ROOT / "deeptutor/services/llm/provider_core/codebuddy_provider.py",
        ROOT / "deeptutor/services/rag/factory.py",
        ROOT / "deeptutor/services/rag/pipelines/graphrag/__init__.py",
        ROOT / "deeptutor/services/rag/pipelines/graphrag/config.py",
        ROOT / "deeptutor/services/rag/pipelines/graphrag/pipeline.py",
        ROOT / "deeptutor/services/rag/pipelines/lightrag/config.py",
        ROOT / "deeptutor/services/rag/pipelines/lightrag/pipeline.py",
        ROOT / "deeptutor/services/rag/preflight.py",
        ROOT / "docs-for-user/INSTALL-MACOS.md",
        ROOT / "docs-for-user/SECURITY_GUARD.md",
        ROOT / "web/features/knowledge/components/engines/EngineDetail.tsx",
    ]
    for path in surfaces:
        text = _texts(path)
        assert UPSTREAM_INSTALL.search(text) is None, path
        assert "docs.deeptutor.info" not in text, path


def test_cli_and_source_maintenance_use_corresponding_installation_paths():
    for relative_path in ("deeptutor_cli/README.md", "AGENTS.md", "deeptutor_cli/main.py"):
        text = _texts(ROOT / relative_path)
        assert UPSTREAM_INSTALL.search(text) is None, relative_path
        assert LEARNER_STUDIO_INDEX_INSTALL.search(text) is None, relative_path


def test_guard_matches_package_index_instructions_and_allows_local_install_paths():
    for command in (
        "pip install 'deeptutor[graphrag]'",
        'uv pip install -U "deeptutor[guard]"',
        "pip install deeptutor-cli",
        "`pip install -U deeptutor`",
        "python -m pip install --upgrade --no-deps deeptutor==1.6.15",
        'uv pip install --python "./work env/bin/python" --upgrade deeptutor_cli',
    ):
        assert UPSTREAM_INSTALL.search(command), command
    assert LEARNER_STUDIO_INDEX_INSTALL.search("pip install -U learner-studio")
    for command in (
        "uv pip install -e '.[graphrag]'",
        'uv pip install --python "./work env/bin/python" -e ./packaging/deeptutor-cli',
        'pip install "./learner_studio-0.9.0b1-py3-none-any.whl[guard]"',
        "The upstream project HKUDS/DeepTutor is credited in NOTICE.",
    ):
        assert UPSTREAM_INSTALL.search(command) is None, command
        assert LEARNER_STUDIO_INDEX_INSTALL.search(command) is None, command
