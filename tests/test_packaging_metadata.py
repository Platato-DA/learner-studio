# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Tests for dependency metadata shared by the published packages."""

from __future__ import annotations

from pathlib import Path
import tomllib

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _project(path: Path) -> dict:
    with path.open("rb") as file:
        return tomllib.load(file)["project"]


def _cli_requirement_lines() -> list[str]:
    return [
        line.split("#", 1)[0].strip()
        for line in (REPOSITORY_ROOT / "requirements" / "cli.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.split("#", 1)[0].strip()
    ]


def test_learner_studio_installs_both_console_commands() -> None:
    project = _project(REPOSITORY_ROOT / "pyproject.toml")

    assert project["name"] == "learner-studio"
    assert project["scripts"]["learner-studio"] == "deeptutor_cli.main:main"
    assert project["scripts"]["deeptutor"] == project["scripts"]["learner-studio"]


def test_parser_extras_track_current_upstream_floors() -> None:
    extras = _project(REPOSITORY_ROOT / "pyproject.toml")["optional-dependencies"]

    assert extras["parse-markitdown"] == ["markitdown[all]>=0.1.7"]
    assert extras["parse-liteparse"] == ["liteparse>=2.14.2"]
    assert extras["parse-docling"] == [
        "docling[xbrl]>=2.123.1",
        "docling-slim[format-iwork,format-opendocument,format-video]>=2.123.1",
    ]


def test_parse_pymupdf4llm_extra_stays_removed() -> None:
    """pymupdf4llm>=1.28 requires a PyMuPDF release line that conflicts with
    the pinned `PyMuPDF>=1.26.0,<2.0.0` core dependency, so offering the extra
    again would resolve to an environment that breaks the core PDF engine.
    The parser adapter stays registered and reports a clear error instead."""
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    extras = root["optional-dependencies"]

    assert "parse-pymupdf4llm" not in extras
    for name, requirements in extras.items():
        assert not [item for item in requirements if item.lower().startswith("pymupdf4llm")], (
            f"pymupdf4llm leaked back into extra {name!r}"
        )
    assert not [item for item in root["dependencies"] if item.lower().startswith("pymupdf4llm")]


def test_license_metadata_is_agpl_with_the_full_notice_bundle() -> None:
    """Route 2 outbound licensing: the application links PyMuPDF
    (AGPL-3.0-only), and the wheel must ship the complete license/notice set."""
    expected_files = [
        "LICENSE",
        "LICENSE-APACHE-2.0",
        "NOTICE",
        "MODIFICATIONS.md",
        "THIRD_PARTY_NOTICES.md",
    ]
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    assert root["license"] == "AGPL-3.0-only"
    assert root["license-files"] == expected_files
    assert cli_package["license"] == "AGPL-3.0-only"
    # The CLI distribution nests under packaging/, so its entries reach the
    # same repository-root files with relative paths.
    assert cli_package["license-files"] == [f"../../{name}" for name in expected_files]


def test_python_314_is_supported_by_both_distributions() -> None:
    expected = ">=3.11,<3.15"
    assert _project(REPOSITORY_ROOT / "pyproject.toml")["requires-python"] == expected
    assert (
        _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")[
            "requires-python"
        ]
        == expected
    )


def test_python_314_rag_dependency_guards_match_optional_vector_extra() -> None:
    bm25 = "llama-index-retrievers-bm25>=0.7.1,<0.8.0; python_version < '3.14'"
    faiss = [
        "faiss-cpu>=1.8.0,<2.0.0; python_version < '3.14'",
        "faiss-cpu>=1.12.0,<2.0.0; python_version >= '3.14'",
    ]
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    for dependencies in (
        root["optional-dependencies"]["rag-vector"],
        cli_package["optional-dependencies"]["rag-vector"],
    ):
        assert [
            item for item in dependencies if item.startswith("llama-index-retrievers-bm25")
        ] == [bm25]
        assert [item for item in dependencies if item.startswith("faiss-cpu")] == faiss

    assert not [
        item for item in root["dependencies"] if item.startswith(("llama-index", "faiss-cpu"))
    ]
    assert not [
        item for item in _cli_requirement_lines() if item.startswith(("llama-index", "faiss-cpu"))
    ]


def test_graphrag_extra_remains_guarded_until_upstream_supports_python_314() -> None:
    extras = _project(REPOSITORY_ROOT / "pyproject.toml")["optional-dependencies"]
    assert extras["graphrag"] == ["graphrag>=3.0.1,<4.0.0; python_version < '3.14'"]


@pytest.mark.parametrize(
    "metadata_path",
    [
        REPOSITORY_ROOT / "pyproject.toml",
        REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml",
    ],
)
def test_typer_dependency_does_not_request_removed_all_extra(metadata_path: Path) -> None:
    with metadata_path.open("rb") as file:
        dependencies = tomllib.load(file)["project"]["dependencies"]

    typer_requirements = [item for item in dependencies if item.startswith("typer")]
    assert typer_requirements == ["typer>=0.9.0"]


@pytest.mark.parametrize(
    "metadata_path",
    [
        REPOSITORY_ROOT / "pyproject.toml",
        REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml",
    ],
)
def test_mcp_client_is_a_core_dependency(metadata_path: Path) -> None:
    """`mcp` must install by default, not only via an extra (issue #792).

    Both distributions ship the configurable MCP tool surface. An extra-gated
    client would leave ordinary configured servers failing with
    ``ModuleNotFoundError`` on a plain install.
    """
    with metadata_path.open("rb") as file:
        dependencies = tomllib.load(file)["project"]["dependencies"]

    mcp_requirements = [item for item in dependencies if item.split(">")[0].strip() == "mcp"]
    assert mcp_requirements == ["mcp>=1.26.0,<2.0.0"]


def test_partners_extra_does_not_redeclare_the_core_mcp_client() -> None:
    """The `partners` extra is IM channel SDKs only; `mcp` is core now."""
    with (REPOSITORY_ROOT / "pyproject.toml").open("rb") as file:
        extras = tomllib.load(file)["project"]["optional-dependencies"]

    assert not [item for item in extras["partners"] if item.split(">")[0].strip() == "mcp"]


def test_requirements_mirror_the_core_mcp_client() -> None:
    """Docker/CI installs read requirements/, which must agree with pyproject."""
    requirements = REPOSITORY_ROOT / "requirements"
    cli_text = (requirements / "cli.txt").read_text(encoding="utf-8")
    partners_text = (requirements / "partners.txt").read_text(encoding="utf-8")

    # cli.txt mirrors the core dependency set, so the client belongs there...
    assert "mcp>=1.26.0,<2.0.0" in cli_text
    # ...and partners.txt inherits it transitively rather than redeclaring it.
    assert "-r server.txt" in partners_text
    assert "mcp>=" not in partners_text


def test_cli_qrcode_dependency_matches_every_install_surface() -> None:
    """Plain CLI installs include the QR renderer used by partner onboarding."""
    expected = "qrcode>=7.4.0,<9.0.0"
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    assert root["dependencies"].count(expected) == 1
    assert cli_package["dependencies"].count(expected) == 1
    assert _cli_requirement_lines().count(expected) == 1


def test_full_app_cron_dependency_matches_every_server_install_surface() -> None:
    expected = "croniter>=6.0.0,<7.0.0"
    with (REPOSITORY_ROOT / "pyproject.toml").open("rb") as file:
        project = tomllib.load(file)["project"]

    assert project["dependencies"].count(expected) == 1
    assert project["optional-dependencies"]["server"].count(expected) == 1
    assert (REPOSITORY_ROOT / "requirements" / "server.txt").read_text(
        encoding="utf-8"
    ).splitlines().count(expected) == 1


def test_pageindex_sdk_is_an_explicit_optional_extra() -> None:
    expected = "pageindex>=0.2.10,<0.3.0"
    with (REPOSITORY_ROOT / "pyproject.toml").open("rb") as file:
        root = tomllib.load(file)["project"]
    with (REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml").open("rb") as file:
        cli_package = tomllib.load(file)["project"]

    assert root["optional-dependencies"]["rag-pageindex"].count(expected) == 1
    assert cli_package["optional-dependencies"]["rag-pageindex"].count(expected) == 1
    assert root["dependencies"].count(expected) == 0
    assert cli_package["dependencies"].count(expected) == 0
    assert (REPOSITORY_ROOT / "requirements" / "cli.txt").read_text(
        encoding="utf-8"
    ).splitlines().count(expected) == 0


def test_lightrag_extra_is_the_exact_native_sdk_without_parser_transitives() -> None:
    with (REPOSITORY_ROOT / "pyproject.toml").open("rb") as file:
        extras = tomllib.load(file)["project"]["optional-dependencies"]

    requirements = extras["rag-lightrag"]
    assert requirements == ["lightrag-hku==1.5.7"]
    names = [requirement.lower().split("=", 1)[0].split("<", 1)[0] for requirement in requirements]
    assert "raganything" not in names
    assert "mineru" not in names


@pytest.mark.parametrize(
    "expected",
    [
        "packaging>=24.2",
        "loguru>=0.7.3,<1.0.0",
        "json-repair>=0.57.0,<1.0.0",
    ],
)
def test_cli_runtime_dependencies_match_every_install_surface(expected: str) -> None:
    """CLI-only installs must include everything used by terminal workflows."""
    with (REPOSITORY_ROOT / "pyproject.toml").open("rb") as file:
        root = tomllib.load(file)["project"]
    with (REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml").open("rb") as file:
        cli_package = tomllib.load(file)["project"]

    assert root["dependencies"].count(expected) == 1
    assert cli_package["dependencies"].count(expected) == 1
    requirement_lines = [
        line.split("#", 1)[0].strip()
        for line in (REPOSITORY_ROOT / "requirements" / "cli.txt")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert requirement_lines.count(expected) == 1


# Feature dependencies moved out of the core install into their own opt-in
# extras: (distribution requirement, extra name). They must not leak back into
# any default install surface, and each extra must exist in both distributions
# with exactly one mirrored requirement.
_MOVED_TO_OPT_IN_EXTRAS = [
    ("pyte>=0.8.1", "claude-model-sync"),
    ("reportlab>=4.0.0", "pdf-authoring"),
    ("perplexityai>=0.1.0", "perplexity"),
    ("pocketbase>=0.12.0", "pocketbase"),
]


@pytest.mark.parametrize("expected,extra", _MOVED_TO_OPT_IN_EXTRAS)
def test_moved_dependencies_are_opt_in_extras_not_core(expected: str, extra: str) -> None:
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    # Present exactly once in each distribution's matching extra...
    assert root["optional-dependencies"][extra] == [expected]
    assert cli_package["optional-dependencies"][extra] == [expected]
    # ...mirrored exactly once in the extra's requirements file...
    mirror_lines = [
        line.split("#", 1)[0].strip()
        for line in (REPOSITORY_ROOT / "requirements" / f"{extra}.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.split("#", 1)[0].strip() and not line.startswith("-")
    ]
    assert mirror_lines == [expected]
    # ...and absent from every default (non-extra) install surface.
    assert expected not in root["dependencies"]
    assert expected not in cli_package["dependencies"]
    assert expected not in root["optional-dependencies"]["cli"]
    assert expected not in root["optional-dependencies"]["server"]
    assert expected not in _cli_requirement_lines()
    server_lines = [
        line.split("#", 1)[0].strip()
        for line in (REPOSITORY_ROOT / "requirements" / "server.txt")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert expected not in server_lines


def test_core_lock_files_exclude_the_moved_and_ocr_packages() -> None:
    """The macOS core install lock is the default-closure evidence: the moved
    feature packages, the OCR stack (LGPLv2.1 GEOS/FFmpeg transitives) and
    pymupdf4llm must never appear in it."""
    import re

    forbidden = {
        "pyte",
        "reportlab",
        "perplexityai",
        "pocketbase",
        "pymupdf4llm",
        "rapidocr-onnxruntime",
        "rapidocr_onnxruntime",
        "onnxruntime",
        "opencv-python",
        "shapely",
        "pyclipper",
    }
    text = (REPOSITORY_ROOT / "requirements" / "macos-arm64-py312-core.lock.txt").read_text(
        encoding="utf-8"
    )
    pinned = {
        match.group(1).lower()
        for line in text.splitlines()
        if (match := re.match(r"^([A-Za-z0-9_.\-]+)==", line.strip()))
    }
    assert not (forbidden & pinned), f"core lock still pins: {sorted(forbidden & pinned)}"
    assert "pymupdf" in pinned  # the core PDF engine itself stays, pinned <2.0.0


def test_optional_first_install_extras_are_explicit() -> None:
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")
    for extras in (root["optional-dependencies"], cli_package["optional-dependencies"]):
        assert extras["web-search"] == ["ddgs>=9.9.1"]
        assert extras["pdf-tables"] == ["pdfplumber>=0.11.0"]
        assert extras["video-learning"] == ["youtube-transcript-api>=1.2.0,<2.0.0"]
    assert "PyMuPDF>=1.26.0,<2.0.0" in root["dependencies"]
    assert "PyMuPDF>=1.26.0,<2.0.0" in cli_package["dependencies"]


_OPT_IN_RUNTIME_EXTRAS = [
    "rag-vector",
    "rag-pageindex",
    "web-search",
    "pdf-tables",
    "video-learning",
    "pdf-authoring",
    "claude-model-sync",
    "pocketbase",
    "perplexity",
]

# Extras mirrored in requirements/ for install-path parity but deliberately
# absent from the dev/test install. `ocr` stays out: its closure ships LGPLv2.1
# binaries and the OCR tests probe with importorskip instead.
_MIRROR_ONLY_EXTRAS = [
    "ocr",
]


def _normalized_requirements(lines) -> list[str]:
    from packaging.requirements import Requirement

    return sorted(str(Requirement(line)) for line in lines)


@pytest.mark.parametrize("extra", _OPT_IN_RUNTIME_EXTRAS + _MIRROR_ONLY_EXTRAS)
def test_opt_in_extra_requirements_mirror_matches_pyproject(extra: str) -> None:
    """requirements/<extra>.txt is the Docker/CI mirror of the extra; a drift
    silently installs different pins depending on the install path."""
    root = _project(REPOSITORY_ROOT / "pyproject.toml")

    expected = _normalized_requirements(root["optional-dependencies"][extra])

    mirror_lines = [
        line.split("#", 1)[0].strip()
        for line in (REPOSITORY_ROOT / "requirements" / f"{extra}.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.split("#", 1)[0].strip() and not line.startswith("-")
    ]
    assert _normalized_requirements(mirror_lines) == expected


@pytest.mark.parametrize("extra", _OPT_IN_RUNTIME_EXTRAS)
def test_cli_distribution_mirrors_the_opt_in_extras(extra: str) -> None:
    """The CLI-only distribution ships the same deeptutor modules, so the
    opt-in dependency declarations behind their features must match the root
    project exactly or the two install paths diverge."""
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    assert _normalized_requirements(
        cli_package["optional-dependencies"][extra]
    ) == _normalized_requirements(root["optional-dependencies"][extra])


def test_dev_install_brings_in_the_optional_stacks_the_test_suite_imports() -> None:
    """The retrieval/search extras are opt-in at runtime, but `pytest` imports
    them at collection time — the documented `.[dev]` install must pull them in
    or a fresh contributor cannot even collect the suite."""
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    dev = root["optional-dependencies"]["dev"]
    for extra in _OPT_IN_RUNTIME_EXTRAS:
        assert f"learner-studio[{extra}]" in dev

    dev_txt = (REPOSITORY_ROOT / "requirements" / "dev.txt").read_text(encoding="utf-8")
    for extra in _OPT_IN_RUNTIME_EXTRAS:
        assert f"-r {extra}.txt" in dev_txt


def test_ocr_extra_is_opt_in_python_capped_and_never_in_dev() -> None:
    """Every published rapidocr-onnxruntime release declares
    ``Requires-Python <3.13``; the extra must carry that boundary explicitly so
    Python 3.13/3.14 installs resolve it to a no-op instead of failing. The
    closure ships LGPLv2.1 binaries, so it must never enter the default or dev
    install."""
    from packaging.requirements import Requirement

    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    ocr = root["optional-dependencies"]["ocr"]
    assert len(ocr) == 1
    requirement = Requirement(ocr[0])
    assert requirement.name == "rapidocr_onnxruntime"
    assert requirement.marker is not None
    assert requirement.marker.evaluate({"python_version": "3.12"}) is True
    assert requirement.marker.evaluate({"python_version": "3.13"}) is False
    assert requirement.marker.evaluate({"python_version": "3.14"}) is False

    dev = root["optional-dependencies"]["dev"]
    assert "learner-studio[ocr]" not in dev
    all_extra = root["optional-dependencies"]["all"]
    assert "learner-studio[ocr]" not in all_extra
    assert not [item for item in root["dependencies"] if item.startswith("rapidocr")]
    dev_txt = (REPOSITORY_ROOT / "requirements" / "dev.txt").read_text(encoding="utf-8")
    assert "-r ocr.txt" not in dev_txt


def test_timezone_database_is_installed_on_every_install_surface() -> None:
    """Windows has no system zoneinfo database, so named zones need ``tzdata``.

    Without it ``ZoneInfo("UTC")`` raises on Windows and the usage statistics,
    practice review and cron features reject every timezone (issue #1907).
    """
    expected = "tzdata>=2024.1"
    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")

    assert root["dependencies"].count(expected) == 1
    assert cli_package["dependencies"].count(expected) == 1
    assert _cli_requirement_lines().count(expected) == 1


def test_windows_mineru_worker_dependencies_match_every_install_surface() -> None:
    from packaging.requirements import Requirement

    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli_package = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")
    for dependencies in (
        root["dependencies"],
        root["optional-dependencies"]["cli"],
        cli_package["dependencies"],
        _cli_requirement_lines(),
    ):
        requirements = {
            requirement.name: requirement
            for line in dependencies
            if not line.startswith("-")
            for requirement in [Requirement(line)]
        }
        assert "psutil" in requirements
        win32 = requirements["pywin32"]
        assert win32.marker.evaluate({"sys_platform": "win32"})
        assert not win32.marker.evaluate({"sys_platform": "linux"})
        assert not win32.marker.evaluate({"sys_platform": "darwin"})


def test_legacy_page_lexical_engine_is_available_on_every_supported_python() -> None:
    from packaging.requirements import Requirement

    root = _project(REPOSITORY_ROOT / "pyproject.toml")
    cli = _project(REPOSITORY_ROOT / "packaging" / "deeptutor-cli" / "pyproject.toml")
    # bm25s moved to the opt-in `rag-vector` extra; its own requirement must
    # stay installable on every supported Python (only the PyStemmer-bound
    # retriever carries the <3.14 marker).
    for dependencies in (
        root["optional-dependencies"]["rag-vector"],
        cli["optional-dependencies"]["rag-vector"],
    ):
        engine = next(Requirement(line) for line in dependencies if line.startswith("bm25s"))
        assert engine.marker is None or engine.marker.evaluate({"python_version": "3.14"})
    # ...and it must not leak back into the default install surfaces.
    for dependencies in (
        root["dependencies"],
        root["optional-dependencies"]["cli"],
        cli["dependencies"],
        _cli_requirement_lines(),
    ):
        assert not [line for line in dependencies if line.startswith("bm25s")]
