# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Windows legacy-encoding path boundaries for desktop runtime data."""

from __future__ import annotations

import asyncio
from pathlib import Path

from deeptutor.services.course_materials.extract import extract_original_from_path
from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.course_materials.types import MATERIAL_READY
from deeptutor.services.path_service import PathService
from deeptutor.services.session.sqlite_store import SQLiteSessionStore

ROOT = Path(__file__).resolve().parents[2]


def _write_pdf(path: Path) -> None:
    import fitz

    document = fitz.open()
    try:
        page = document.new_page()
        page.insert_text(
            (72, 72),
            "Windows Unicode path smoke test with enough text for extraction.",
        )
        path.write_bytes(document.tobytes())
    finally:
        document.close()


def test_unicode_spaced_home_import_extract_sqlite_and_original_readback(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "学习 测试" / "Learner Studio"
    monkeypatch.setenv("DEEPTUTOR_HOME", str(home))
    PathService.reset_instance()
    try:
        source_dir = home / "学习 资料"
        source_dir.mkdir(parents=True)
        markdown = source_dir / "现场 读取.md"
        markdown.write_text(
            "# 现场 读取\n\n"
            "这是一段用于验证中文和空格路径的学习资料。"
            "It also has enough English text to be a readable page.\n",
            encoding="utf-8",
        )
        pdf = source_dir / "现场 读取.pdf"
        _write_pdf(pdf)

        service = CourseMaterialService(home / "data" / "user" / "course-materials")
        for source in (markdown, pdf):
            material = service.import_material_from_path(
                "课程 1",
                filename=source.name,
                source_path=source,
                background=False,
            )
            assert material.status == MATERIAL_READY
            assert material.filename == source.name
            assert material.page_count == 1
            read_name, read_bytes = service.read_original(
                "课程 1", material.id, version=material.version
            )
            assert read_name == source.name
            assert read_bytes == source.read_bytes()

        extracted = extract_original_from_path(markdown, filename=markdown.name)
        assert extracted.pages
        assert "中文和空格路径" in extracted.pages[0].text

        store = SQLiteSessionStore(db_path=home / "data" / "user" / "chat_history.db")

        async def roundtrip() -> tuple[dict, int, list[dict]]:
            session = await store.create_session(title="学习 测试 会话")
            content = "中文 内容 with spaces"
            message_id = await store.add_message(session["id"], "user", content)
            rows = await store.get_messages(session["id"])
            return session, message_id, rows

        session, message_id, rows = asyncio.run(roundtrip())
        assert session["title"] == "学习 测试 会话"
        assert message_id > 0
        assert rows[0]["content"] == "中文 内容 with spaces"
        assert (home / "data" / "user" / "chat_history.db").is_file()
    finally:
        PathService.reset_instance()


def test_nsis_shell_smoke_static_contract_matches_non_utf8_shell_boundary() -> None:
    script = (ROOT / "scripts/smoke_windows_nsis_and_shell.ps1").read_text(encoding="utf-8")
    runtime_rs = (ROOT / "apps/desktop/src-tauri/src/runtime.rs").read_text(encoding="utf-8")
    lib_rs = (ROOT / "apps/desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")

    assert script.startswith(
        "# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md."
    )
    for expected in (
        "[string]$InstallerExe",
        "[string]$DiagnosticsDir = ''",
        "[string]$WorkDir = ''",
        "$env:OS -ne 'Windows_NT'",
        "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Nls\\CodePage",
        "[string]$codePage -eq '65001'",
        "Join-Path $env:LOCALAPPDATA 'Learner Studio'",
        "Join-Path $WorkDir '学习 测试\\Learner Studio'",
        "Start-Process -FilePath $installerPath -ArgumentList '/S' -Wait -PassThru",
        "runtime\\runtime.json",
        "runtime\\venv\\Scripts\\python.exe",
        "runtime\\venv\\Scripts\\node.exe",
        "Get-UninstallerCandidates",
        "$psi.Environment['LEARNER_STUDIO_HOME'] = $studyHome",
        "'PYTHONUTF8'",
        "'PYTHONIOENCODING'",
        "'DEEPTUTOR_HOME'",
        "backend health validated; navigated to loopback bootstrap URL",
        "Get-PackagedPythonListenPorts",
        "Get-NetTCPConnection -State Listen",
        "Test-LoopbackHealthReady",
        "runtime\\venv\\pyvenv.cfg",
        "Test-SamePath -First $configuredPythonHome",
        "UnicodeDecodeError",
        "UnicodeEncodeError",
        "BrokenPipeError",
        "OSError: \\[Errno 22\\]",
        "CloseMainWindow()",
        "WaitForExit(30000)",
        "no_main_window_taskkill",
        "'learner-studio.exe', 'python.exe', 'node.exe'",
        "launcher.pid",
        "Start-Process -FilePath $UninstallerPath -ArgumentList '/S' -Wait -PassThru",
        "TimeoutSeconds 60",
        "desktop-shell.log",
        "desktop-sidecar.stdout.log",
        "desktop-sidecar.stderr.log",
        "shell-smoke-summary.json",
        "ConvertTo-RedactedText",
        "token=",
        "<redacted>",
    ):
        assert expected in script

    assert 'env::var_os("LEARNER_STUDIO_HOME")' in runtime_rs
    assert "repair_windows_venv_home(&repository)?" in runtime_rs
    assert 'root.join("venv").join("pyvenv.cfg")' in runtime_rs
    assert (
        "backend health validated; navigated to loopback bootstrap URL (credential omitted)"
        in lib_rs
    )
