# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Contracts that keep the public docs aligned with the CLI surface."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
from urllib.parse import unquote, urlsplit

from typer.main import get_command

from deeptutor_cli.main import app

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DOCS = tuple(
    ROOT / name
    for name in (
        "README.md",
        "README.zh-CN.md",
        "deeptutor_cli/README.md",
        "CONTRIBUTING.md",
        "packs/SCHEMA.md",
        "docs-for-user/INSTALL-MACOS.md",
        "docs-for-user/MODEL-COSTS.md",
        "docs-for-user/QUICKSTART.md",
    )
)


def _docs_text() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in PUBLIC_DOCS)


def _documented_commands() -> list[str]:
    commands: list[str] = []
    pending = ""
    for path in PUBLIC_DOCS:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not pending and not stripped.startswith(("deeptutor ", "learner-studio ")):
                continue
            continued = stripped.endswith("\\")
            line_part = stripped[:-1].strip() if continued else stripped
            pending = f"{pending} {line_part}".strip()
            if continued:
                continue
            commands.append(pending)
            pending = ""
    return commands


def test_internal_docs_links_point_to_existing_pages() -> None:
    missing = []
    for path in PUBLIC_DOCS:
        for target in re.findall(r"!?\[[^\]\n]*\]\(([^)\n]+)\)", path.read_text(encoding="utf-8")):
            url = urlsplit(target.strip("<>"))
            if (
                url.path
                and not (url.scheme or url.netloc)
                and not (path.parent / unquote(url.path)).is_file()
            ):
                missing.append((path.relative_to(ROOT), target))
    assert not missing, f"Broken public documentation links: {missing}"


def test_documented_deeptutor_subcommands_exist() -> None:
    top_level = get_command(app).commands
    provider_subcommands = top_level["provider"].commands

    for command in _documented_commands():
        first_segment = command.split("|", 1)[0].split("#", 1)[0].strip()
        if "<" in first_segment or "[" in first_segment:
            continue
        tokens = shlex.split(first_segment)
        if len(tokens) < 2:
            continue
        if tokens[1] in ("--help", "--version"):
            continue
        assert tokens[1] in top_level, command
        if tokens[1] == "provider" and len(tokens) >= 3:
            assert tokens[2] in provider_subcommands, command


def test_documented_course_quiz_uses_valid_json_config_and_a_named_knowledge_base() -> None:
    examples = [
        shlex.split(command)
        for command in _documented_commands()
        if "run deep_question" in command and "--config-json" in command
    ]
    assert examples, "Document a course exercise using a knowledge base and a JSON configuration."
    for args in examples:
        assert "--kb" in args and args[args.index("--kb") + 1].strip()
        config = json.loads(args[args.index("--config-json") + 1])
        assert isinstance(config["num_questions"], int) and config["num_questions"] > 0
        assert config["difficulty"] in {"easy", "medium", "hard"}


def test_docs_do_not_advertise_removed_cli_forms() -> None:
    text = _docs_text()

    assert "deeptutor run deep_research" not in text
    assert "deeptutor provider logout" not in text
    assert "deeptutor memory show summary" not in text
    assert "WS /api/turns" not in text


def test_pack_guides_distinguish_drafts_from_reviewed_examples() -> None:
    for name in ("packs/SCHEMA.md", "CONTRIBUTING.md"):
        guide = (ROOT / name).read_text(encoding="utf-8")
        assert "python -m deeptutor.packs check <path>" in guide
        assert "BUILTINS" in guide and "counterexample.yml" in guide
    schema = (ROOT / "packs/SCHEMA.md").read_text(encoding="utf-8")
    assert 'mktemp -d "$HOME/ls-pack.XXXXXX"' in schema
    assert 'python3.12 -m deeptutor.packs check "$DRAFT" --json' in schema
    assert "py -3.12 -m deeptutor.packs check $draft --json" in schema


def test_default_setup_guides_start_on_canvas_and_connect_on_demand() -> None:
    for name in ("README.md", "README.zh-CN.md", "docs-for-user/QUICKSTART.md"):
        guide = (ROOT / name).read_text(encoding="utf-8")
        assert "/studio" in guide and "WebView2" in guide
        assert "Test and connect" in guide or "测试并连接" in guide
        assert "Continue without a model" not in guide and "先不用模型" not in guide
        assert "or export `.ics`" not in guide and "或导出 `.ics`" not in guide
    model_guide = (ROOT / "docs-for-user/MODEL-COSTS.md").read_text(encoding="utf-8")
    assert "Test and connect" in model_guide and "测试并连接" in model_guide
    assert "first-run wizard" not in model_guide and "首次启动向导" not in model_guide
