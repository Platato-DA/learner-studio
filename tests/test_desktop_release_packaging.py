import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github/workflows/desktop-release.yml"


def _desktop_workflow():
    return yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))


def _named_step(workflow, job_name, step_name):
    return next(
        step for step in workflow["jobs"][job_name]["steps"] if step.get("name") == step_name
    )


def _assert_updater_environment(env):
    assert env["TAURI_UPDATER_ENABLED"] == "${{ vars.TAURI_UPDATER_ENABLED }}"
    assert env["TAURI_UPDATER_PUBKEY"] == "${{ vars.TAURI_UPDATER_PUBKEY }}"
    assert env["TAURI_UPDATER_MIRROR_ENDPOINTS"] == "${{ vars.TAURI_UPDATER_MIRROR_ENDPOINTS }}"
    assert env["TAURI_UPDATER_DEFAULT_ENDPOINT"] == (
        "${{ github.server_url }}/${{ github.repository }}/releases/latest/download/latest.json"
    )
    assert env["TAURI_UPDATER_RELEASES_URL"] == (
        "${{ github.server_url }}/${{ github.repository }}/releases"
    )


def test_tauri_desktop_release_version_and_webview2_bootstrapper():
    config = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text())

    assert config["version"] == "0.9.0-beta.6"
    assert config["bundle"]["windows"]["webviewInstallMode"] == {
        "type": "embedBootstrapper",
        "silent": True,
    }
    assert config["bundle"]["windows"]["nsis"]["installMode"] == "currentUser"


def test_desktop_package_jobs_skip_dependabot_actor_and_branches():
    workflow = _desktop_workflow()
    expected = (
        "github.actor != 'dependabot[bot]' && "
        "!startsWith(github.ref, 'refs/heads/dependabot/') && "
        "!startsWith(github.head_ref, 'dependabot/')"
    )

    for job_name in ("macos-arm64", "windows-x64"):
        assert workflow["jobs"][job_name]["if"] == expected


def test_desktop_jobs_run_updater_manifest_tests_after_locked_tauri_cli():
    workflow = _desktop_workflow()

    for job_name in ("macos-arm64", "windows-x64"):
        steps = workflow["jobs"][job_name]["steps"]
        install_index = next(
            index
            for index, step in enumerate(steps)
            if step.get("name") == "Install locked Tauri CLI"
        )
        test_index = next(
            index
            for index, step in enumerate(steps)
            if step.get("name") == "Run desktop updater manifest tests"
        )
        assert install_index < test_index
        assert steps[test_index]["run"] == (
            "uv run --no-project --with pytest --with pytest-asyncio pytest --noconftest -q tests/test_desktop_updater_manifest.py"
        )


def test_desktop_release_workflow_unsigned_signpath_fallback():
    workflow = yaml.safe_load((ROOT / ".github/workflows/desktop-release.yml").read_text())
    windows_steps = workflow["jobs"]["windows-x64"]["steps"]
    signpath = next(
        step
        for step in windows_steps
        if step.get("name") == "Optional SignPath open-source signing"
    )
    unsigned = next(
        step for step in windows_steps if step.get("name") == "Unsigned artifact notice"
    )

    assert signpath["if"] == "vars.SIGNPATH_ORGANIZATION_ID != ''"
    assert unsigned["if"] == "vars.SIGNPATH_ORGANIZATION_ID == ''"
    assert workflow["permissions"] == {"contents": "read"}


def test_updater_public_key_is_validated_before_packaging_on_both_desktop_jobs():
    workflow = _desktop_workflow()
    jobs = {
        "macos-arm64": (
            "Validate macOS updater public key",
            "Build offline runtime and signed artifacts",
            "=~ ^[[:space:]]*$",
            "exit 1",
        ),
        "windows-x64": (
            "Validate Windows updater public key",
            "Build offline runtime and packages",
            "IsNullOrWhiteSpace",
            "throw",
        ),
    }

    for job_name, (validation_name, build_name, whitespace_check, failure) in jobs.items():
        steps = workflow["jobs"][job_name]["steps"]
        validation = _named_step(workflow, job_name, validation_name)
        build = _named_step(workflow, job_name, build_name)

        assert validation["if"] == "vars.TAURI_UPDATER_ENABLED == 'true'"
        assert validation["env"]["TAURI_UPDATER_PUBKEY"] == "${{ vars.TAURI_UPDATER_PUBKEY }}"
        assert whitespace_check in validation["run"]
        assert "vars.TAURI_UPDATER_PUBKEY is missing or empty" in validation["run"]
        assert failure in validation["run"]
        assert steps.index(validation) < steps.index(build)


def test_macos_updater_arguments_follow_default_mirror_order_and_disabled_stays_offline():
    workflow = _desktop_workflow()
    build = _named_step(workflow, "macos-arm64", "Build offline runtime and signed artifacts")

    assert build["shell"] == "bash"
    _assert_updater_environment(build["env"])
    run = build["run"]
    guard = 'if [[ "${TAURI_UPDATER_ENABLED:-}" == "true" ]]; then'
    guard_index = run.index(guard)
    end_index = run.index("\nfi\nscripts/package_desktop_macos.sh", guard_index)
    enabled = run[guard_index:end_index]
    outside_enabled = run[:guard_index] + run[end_index:]

    assert (
        "package_args=(--runtime-dir dist/runtime/macos-arm64 "
        "--output-dir dist/desktop/macos-arm64)" in outside_enabled
    )
    assert "--updater-pubkey" not in outside_enabled
    assert "--updater-endpoint" not in outside_enabled
    assert "--releases-url" not in outside_enabled
    assert 'scripts/package_desktop_macos.sh "${package_args[@]}"' in outside_enabled

    assert (
        enabled.index('endpoints=("$TAURI_UPDATER_DEFAULT_ENDPOINT")')
        < enabled.index("IFS=',' read -r -a mirror_endpoints")
        < enabled.index('endpoints+=("$trimmed_endpoint")')
    )
    assert "trimmed_endpoint=" in enabled
    assert 'if [[ -n "$trimmed_endpoint" ]]; then' in enabled
    assert 'package_args+=(--updater-pubkey "$TAURI_UPDATER_PUBKEY")' in enabled
    assert 'for endpoint in "${endpoints[@]}"; do' in enabled
    assert 'package_args+=(--updater-endpoint "$endpoint")' in enabled
    assert 'package_args+=(--releases-url "$TAURI_UPDATER_RELEASES_URL")' in enabled


def test_windows_updater_arguments_follow_default_mirror_order_and_disabled_stays_offline():
    workflow = _desktop_workflow()
    build = _named_step(workflow, "windows-x64", "Build offline runtime and packages")

    assert build["shell"] == "pwsh"
    _assert_updater_environment(build["env"])
    run = build["run"]

    assert "if ($env:TAURI_UPDATER_ENABLED -ceq 'true') {" in run
    assert (
        run.index("$endpoints = @($env:TAURI_UPDATER_DEFAULT_ENDPOINT)")
        < run.index("$env:TAURI_UPDATER_MIRROR_ENDPOINTS -split ','")
        < run.index("$endpoints += $trimmedMirror")
    )
    assert "$trimmedMirror = $mirror.Trim()" in run
    assert "if (-not [string]::IsNullOrWhiteSpace($trimmedMirror))" in run
    assert (
        "scripts/package_desktop_windows.ps1 -RebuildRuntime "
        "-UpdaterPubkey $env:TAURI_UPDATER_PUBKEY "
        "-UpdaterEndpoints $endpoints "
        "-ReleasesUrl $env:TAURI_UPDATER_RELEASES_URL"
    ) in run
    assert "} else {\n  scripts/package_desktop_windows.ps1 -RebuildRuntime\n}" in run
    assert run.count("scripts/package_desktop_windows.ps1") == 2


def test_desktop_jobs_install_locked_tauri_cli_before_packaging_and_signing():
    workflow = _desktop_workflow()
    jobs = {
        "macos-arm64": (
            "~/.cargo/bin/cargo-tauri",
            "Build offline runtime and signed artifacts",
            "Sign macOS updater artifact and manifest",
        ),
        "windows-x64": (
            "~/.cargo/bin/cargo-tauri.exe",
            "Build offline runtime and packages",
            "Sign Windows updater artifact and manifest",
        ),
    }

    for job_name, (cached_binary, build_name, signing_name) in jobs.items():
        steps = workflow["jobs"][job_name]["steps"]
        build = _named_step(workflow, job_name, build_name)
        signing = _named_step(workflow, job_name, signing_name)
        caches = [
            step
            for step in steps
            if step.get("uses") == "actions/cache@v4"
            and step.get("with", {}).get("key")
            == "tauri-cli-2.13.0-${{ runner.os }}-${{ runner.arch }}"
        ]
        assert len(caches) == 1
        cache = caches[0]
        assert cache["id"] == "cache-tauri-cli"
        assert cache["with"]["path"] == cached_binary

        install = _named_step(workflow, job_name, "Install locked Tauri CLI")
        run = install["run"]
        assert 'expected="tauri-cli 2.13.0"' in run
        assert 'cache_hit="${{ steps.cache-tauri-cli.outputs.cache-hit }}"' in run
        assert 'version="$(cargo tauri --version 2>/dev/null || true)"' in run
        assert 'if [[ "$cache_hit" != "true" || "$version" != "$expected" ]]; then' in run
        assert "cargo install tauri-cli --version 2.13.0 --locked" in run
        assert 'version="$(cargo tauri --version)"' in run
        assert "printf '%s\\n' \"$version\"" in run
        assert '[[ "$version" == "$expected" ]]' in run
        assert steps.index(cache) < steps.index(install) < steps.index(build) < steps.index(signing)


def test_windows_boundary_tests_install_measured_python_dependencies():
    workflow = _desktop_workflow()
    boundary = _named_step(workflow, "windows-x64", "Python Windows boundary tests")
    install_lines = [
        line.strip()
        for line in boundary["run"].splitlines()
        if line.strip().startswith("python -m pip install")
    ]

    assert install_lines == [
        "python -m pip install --upgrade pip",
        "python -m pip install pytest pytest-asyncio psutil PyYAML cryptography httpx aiohttp pydantic pydantic-settings loguru rich packaging typer fastapi uvicorn PyMuPDF 'pywin32; sys_platform == \"win32\"'",
    ]


def test_windows_boundary_tests_cover_launcher_desktop_contract():
    workflow = _desktop_workflow()
    boundary = _named_step(workflow, "windows-x64", "Python Windows boundary tests")

    assert (
        "python -m pytest -q tests/test_desktop_runtime_builder.py "
        "tests/services/parsing/test_mineru_process_lifecycle.py "
        "tests/runtime/test_launcher.py tests/runtime/test_desktop_handshake.py "
        "tests/test_prepare_web_package.py tests/cli/test_start_desktop.py "
        "tests/runtime/test_windows_paths_and_encoding.py"
    ) in boundary["run"]


def test_windows_packaged_first_start_smoke_is_desktop_shell_equivalent():
    workflow = _desktop_workflow()
    steps = workflow["jobs"]["windows-x64"]["steps"]
    package_smoke = _named_step(workflow, "windows-x64", "Package smoke checks")
    first_start = _named_step(workflow, "windows-x64", "Packaged first-start smoke")
    diagnostics = _named_step(workflow, "windows-x64", "Upload packaged first-start diagnostics")
    script = (ROOT / "scripts/smoke_windows_desktop_first_start.ps1").read_text(encoding="utf-8")

    assert steps.index(package_smoke) < steps.index(first_start) < steps.index(diagnostics)
    assert first_start["shell"] == "pwsh"
    assert "scripts/smoke_windows_desktop_first_start.ps1 -PortableZip $zip" in first_start["run"]
    assert diagnostics["if"] == "failure()"
    assert diagnostics["with"]["name"] == "learner-studio-desktop-first-start-logs-windows-x64"
    assert diagnostics["with"]["path"] == "${{ runner.temp }}/desktop-first-start/logs/"
    for expected in (
        "RedirectStandardInput = $true",
        "RedirectStandardOutput = $true",
        "RedirectStandardError = $true",
        "'--desktop'",
        "'--no-browser'",
        "'--ready-file'",
        "$psi.Environment['PYTHONIOENCODING'] = 'utf-8:replace'",
        "@('PYTHONUTF8'",
        "$proc.StandardInput.Close()",
        "/health",
        "Get-NetTCPConnection -State Listen",
        "LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>",
        "UnicodeDecodeError",
        "BrokenPipeError",
        "desktop-shell.log",
        "desktop-sidecar.stdout.log",
        "desktop-sidecar.stderr.log",
        "[System.IO.FileShare]::ReadWrite",
        "public string LogError",
        'RecordLogError("open", error)',
        'RecordLogError("write", error)',
        "output = null",
        "RegexOptions.IgnoreCase",
        'TokenPattern.Replace(text, "${1}<redacted>")',
        "(token=)(?:\\'",
        "(?i)(token=)(?:''",
        '\\"[^\\"\\\\r\\\\n]*\\"?',
        '"[^"\\r\\n]*"?',
        "$stdoutDrain.LogError",
        "$stderrDrain.LogError",
        "Get-PathBoundaryPrefix -Root $Root",
        "Get-PathBoundaryPrefix -Root $extract",
    ):
        assert expected in script


def test_windows_nsis_install_and_real_shell_smoke_uploads_redacted_diagnostics():
    workflow = _desktop_workflow()
    steps = workflow["jobs"]["windows-x64"]["steps"]
    package_smoke = _named_step(workflow, "windows-x64", "Package smoke checks")
    first_start = _named_step(workflow, "windows-x64", "Packaged first-start smoke")
    first_start_diagnostics = _named_step(
        workflow, "windows-x64", "Upload packaged first-start diagnostics"
    )
    nsis_smoke = _named_step(workflow, "windows-x64", "NSIS install and shell smoke")
    nsis_diagnostics = _named_step(workflow, "windows-x64", "Upload NSIS shell diagnostics")
    signing = _named_step(workflow, "windows-x64", "Sign Windows updater artifact and manifest")
    script = (ROOT / "scripts/smoke_windows_nsis_and_shell.ps1").read_text(encoding="utf-8")

    assert ".GetNewClosure(" not in script
    assert (
        steps.index(package_smoke)
        < steps.index(first_start)
        < steps.index(first_start_diagnostics)
        < steps.index(nsis_smoke)
        < steps.index(nsis_diagnostics)
        < steps.index(signing)
    )
    assert nsis_smoke["shell"] == "pwsh"
    assert nsis_smoke["timeout-minutes"] == 20
    assert "Learner-Studio-*-windows-x64-setup.exe" in nsis_smoke["run"]
    assert "scripts/smoke_windows_nsis_and_shell.ps1" in nsis_smoke["run"]
    assert "-InstallerExe $installers[0].FullName" in nsis_smoke["run"]
    assert "-WorkDir" in nsis_smoke["run"]
    assert "-DiagnosticsDir" in nsis_smoke["run"]

    assert nsis_diagnostics["if"] == "always()"
    assert nsis_diagnostics["uses"] == "actions/upload-artifact@v4"
    assert nsis_diagnostics["with"]["name"] == (
        "learner-studio-desktop-nsis-shell-logs-windows-x64"
    )
    assert nsis_diagnostics["with"]["path"] == (
        "${{ runner.temp }}/desktop-nsis-shell-smoke/diagnostics/"
    )
    assert nsis_diagnostics["with"]["retention-days"] == 7

    for expected in (
        "Join-Path $env:LOCALAPPDATA 'Learner Studio'",
        "Join-Path $WorkDir '学习 测试\\Learner Studio'",
        "Start-Process -FilePath $installerPath -ArgumentList '/S' -Wait -PassThru",
        "runtime\\runtime.json",
        "runtime\\venv\\Scripts\\python.exe",
        "runtime\\venv\\Scripts\\node.exe",
        "Get-UninstallerCandidates",
        "$psi.Environment['LEARNER_STUDIO_HOME'] = $studyHome",
        "backend health validated; navigated to loopback bootstrap URL",
        "Get-PackagedPythonListenPorts",
        "Test-LoopbackHealthReady",
        "Test-SamePath -First $configuredPythonHome",
        "CloseMainWindow()",
        "WaitForExit(30000)",
        "'learner-studio.exe', 'python.exe', 'node.exe'",
        "launcher.pid",
        "Start-Process -FilePath $UninstallerPath -ArgumentList '/S' -Wait -PassThru",
        "TimeoutSeconds 60",
        "desktop-shell.log",
        "desktop-sidecar.stdout.log",
        "desktop-sidecar.stderr.log",
        "shell-smoke-summary.json",
        "token=",
        "<redacted>",
    ):
        assert expected in script


def test_windows_packaged_edge_e2e_smoke_uploads_five_step_evidence():
    workflow = _desktop_workflow()
    steps = workflow["jobs"]["windows-x64"]["steps"]
    nsis_diagnostics = _named_step(workflow, "windows-x64", "Upload NSIS shell diagnostics")
    e2e = _named_step(workflow, "windows-x64", "Packaged browser E2E smoke (Edge)")
    upload = _named_step(workflow, "windows-x64", "Upload Windows E2E evidence")
    signing = _named_step(workflow, "windows-x64", "Sign Windows updater artifact and manifest")
    powershell = (ROOT / "scripts/smoke_windows_packaged_e2e.ps1").read_text(encoding="utf-8")
    browser = (ROOT / "scripts/smoke_windows_packaged_e2e.mjs").read_text(encoding="utf-8")

    assert ".GetNewClosure(" not in powershell
    assert (
        steps.index(nsis_diagnostics)
        < steps.index(e2e)
        < steps.index(upload)
        < steps.index(signing)
    )
    assert e2e["shell"] == "pwsh"
    assert e2e["timeout-minutes"] == 20
    assert "Learner-Studio-*-windows-x64-portable.zip" in e2e["run"]
    assert "scripts/smoke_windows_packaged_e2e.ps1 -PortableZip $zips[0].FullName" in e2e["run"]
    assert '-WorkDir "${{ runner.temp }}/desktop-packaged-e2e"' in e2e["run"]
    assert '-EvidenceDir "${{ runner.temp }}/desktop-packaged-e2e-evidence"' in e2e["run"]
    assert "bootstrap_url" not in e2e["run"]
    assert "token=" not in e2e["run"]

    assert upload["if"] == "always()"
    assert upload["uses"] == "actions/upload-artifact@v4"
    assert upload["with"]["name"] == "learner-studio-windows-e2e-evidence"
    assert upload["with"]["path"] == "${{ runner.temp }}/desktop-packaged-e2e-evidence/"
    assert upload["with"]["if-no-files-found"] == "warn"
    assert upload["with"]["retention-days"] == 7

    assert powershell.startswith(
        "# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.\n"
    )
    assert browser.startswith(
        "// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.\n"
    )
    for expected in (
        "$env:OS -ne 'Windows_NT'",
        "$codePage -eq '65001'",
        "Join-Path $WorkDir '学习 测试\\Learner Studio'",
        "Join-Path $WorkDir '学习 资料'",
        "现场 读取.pdf",
        "课程 笔记.md",
        "pyvenv.cfg",
        "'--desktop'",
        "'--no-browser'",
        "'--ready-file', $readyFile",
        "$nodeArguments = @($e2eScript, '--ready-file', $readyFile)",
        "$env:LEARNER_STUDIO_E2E_EVIDENCE_DIR = $EvidenceDir",
        "$env:LEARNER_STUDIO_E2E_MATERIALS_DIR = $materialsDir",
        "$env:LEARNER_STUDIO_E2E_CHANNEL = $Channel",
        "$env:NODE_PATH",
        "@playwright\\test\\package.json",
        "$proc.StandardInput.Close()",
        "Test-EvidenceRedaction",
        "packaged-e2e-output.log",
        "01-workspace.png",
        "02-upload-zh-path.png",
        "03-original-preview.png",
        "04-task-date.png",
        "05-offline-recovery.png",
        "Remove-Item -LiteralPath $extract",
    ):
        assert expected in powershell

    for expected in (
        "process.platform === 'win32' ? 'msedge' : ''",
        "createRequire",
        "@playwright/test",
        "page.on('console'",
        "console.error",
        "page.on('pageerror'",
        "page.on('response'",
        "page.on('requestfailed'",
        "e2e-summary.json",
        "01-workspace.png",
        "02-upload-zh-path.png",
        "03-original-preview.png",
        "04-task-date.png",
        "05-offline-recovery.png",
        "failure-${stepId}.png",
        "先看示例（不用模型）",
        "示例学习空间",
        'input[aria-label="选择课件文件"]',
        "第一条引文",
        "查看原页",
        "dialog.innerText",
        "Learner Studio smoke PDF page one has readable text.",
        "MARKDOWN_SMOKE_MARKER",
        "年份需在 2000 至 2100 年之间，请选择有效日期。",
        "/api/settings/language",
        "deeptutor-language",
        "连接学习助手",
        "稍后再说",
        "先配置模型才能发送，草稿已保留。",
        "先配置模型才能发送。",
        "当前离线，消息未发送；草稿已保留，联网后即可发送。",
        "setOffline(true)",
        "setOffline(false)",
        "[data-studio-chat]",
        "bootstrapToken",
        "<redacted-token>",
    ):
        assert expected in browser


def test_windows_packaged_edge_pdf_fixture_has_count_guard_and_pymupdf_self_check():
    powershell = (ROOT / "scripts/smoke_windows_packaged_e2e.ps1").read_text(encoding="utf-8")

    assert "if ($pdfObjects.Count -ne 5)" in powershell
    assert "throw 'Generated smoke PDF failed PyMuPDF self-check'" in powershell
    assert "fitz.open" in powershell


def test_windows_smoke_powershell_arrays_do_not_mix_plus_with_trailing_comma():
    mixed_plus_comma = re.compile(r"\+[^\r\n]*,\s*$")

    for relative in (
        "scripts/smoke_windows_nsis_and_shell.ps1",
        "scripts/smoke_windows_packaged_e2e.ps1",
    ):
        for line_number, line in enumerate(
            (ROOT / relative).read_text(encoding="utf-8").splitlines(), start=1
        ):
            assert not mixed_plus_comma.search(line), (
                f"{relative}:{line_number} mixes + with a trailing comma"
            )


def test_macos_leak_scan_skips_third_party_dylibs_but_scans_owned_and_runtime_files(tmp_path):
    script = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")
    start = script.index("<<'PYSCAN'\n") + len("<<'PYSCAN'\n")
    end = script.index("\nPYSCAN\n", start)
    scanner = tmp_path / "packaged_scan.py"
    scanner.write_text(script[start:end], encoding="utf-8")

    app = tmp_path / "Learner Studio.app"
    runtime = app / "Contents" / "Resources" / "runtime"
    site_packages = runtime / "venv" / "lib" / "python3.12" / "site-packages"
    third_party = site_packages / "PIL" / ".dylibs"
    third_party.mkdir(parents=True)
    leak = f"{Path.home()}/secret"
    (third_party / "libjpeg.62.4.0.dylib").write_text(leak, encoding="utf-8")

    def run_scan():
        return subprocess.run(
            [sys.executable, str(scanner), str(app), str(ROOT), str(tmp_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            check=False,
        )

    skipped = run_scan()
    assert skipped.returncode == 0, skipped.stdout + skipped.stderr
    assert "0 findings" in skipped.stdout

    owned = site_packages / "deeptutor" / "native.dylib"
    owned.parent.mkdir(parents=True)
    owned.write_text(leak, encoding="utf-8")
    owned_result = run_scan()
    assert owned_result.returncode != 0
    assert "site-packages/deeptutor/native.dylib" in owned_result.stderr
    owned.unlink()

    runtime_python = runtime / "python" / "libpython3.12.dylib"
    runtime_python.parent.mkdir(parents=True)
    runtime_python.write_text(leak, encoding="utf-8")
    runtime_result = run_scan()
    assert runtime_result.returncode != 0
    assert "runtime/python/libpython3.12.dylib" in runtime_result.stderr
    runtime_python.unlink()

    direct_url = site_packages / "thirdpkg.dist-info" / "direct_url.json"
    direct_url.parent.mkdir(parents=True)
    direct_url.write_text(leak, encoding="utf-8")
    direct_result = run_scan()
    assert direct_result.returncode != 0
    assert "thirdpkg.dist-info/direct_url.json" in direct_result.stderr


def test_windows_powershell_packager_uses_hash_locked_runtime_contract():
    script = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")

    assert "--platform windows-x64" in script
    assert "venv/Scripts/python.exe" in script
    assert "venv/Scripts/node.exe" in script
    assert "Write-Sha256Sidecar" in script
    assert "Compress-Archive" in script


def test_windows_packager_avoids_ps7_only_variables_under_strict_mode():
    script = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")

    assert "Set-StrictMode" in script
    assert "$IsWindows" not in script
    assert "$env:OS -ne 'Windows_NT'" in script


def test_windows_nsis_bundles_runtime_and_ci_verifies_contents():
    script = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8")
    build_rs = (ROOT / "apps/desktop/src-tauri/build.rs").read_text(encoding="utf-8")

    assert "resources = @{" in script
    assert "$RuntimeDir = 'runtime'" in script
    assert "ConvertTo-Json -Depth 4 -Compress" in script
    assert "7z l $exe" in workflow
    assert "runtime[\\\\/]runtime\\.json" in workflow
    assert '"open_external_url"' in build_rs


def test_macos_packager_disables_appledouble_and_validates_archive_members():
    script = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")

    assert (
        'COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs -C "$TMPDIR_PACKAGE" '
        '-czf "$APP_TAR" "Learner Studio.app"'
    ) in script
    assert 'ARCHIVE_MEMBERS=$(tar -tzf "$APP_TAR")' in script
    assert "'(^|/)[.]_'" in script
    assert "'^Learner Studio[.]app(/|$)'" in script
    assert "application archive contains AppleDouble metadata entries" in script
    assert "application archive entries must stay inside Learner Studio.app" in script
    assert "while ((DMG_ATTEMPT <= 3)); do" in script
    assert 'rm -f -- "$DMG"' in script
    assert "retrying in 5 seconds" in script
    assert 'fail "hdiutil create failed after 3 attempts"' in script


def test_macos_packager_expands_empty_updater_endpoint_array_for_stock_bash():
    script = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")

    assert '${UPDATER_ENDPOINTS[@]+"${UPDATER_ENDPOINTS[@]}"}' in script
    assert '"${UPDATER_ENDPOINTS[@]}"' not in script.replace(
        '${UPDATER_ENDPOINTS[@]+"${UPDATER_ENDPOINTS[@]}"}', ""
    )


def test_macos_package_smoke_checks_reject_appledouble_and_foreign_roots():
    workflow = _desktop_workflow()
    smoke = _named_step(workflow, "macos-arm64", "Package smoke checks")["run"]

    assert (
        'archive_members=$(tar -tzf "$artifact_dir/Learner-Studio-0.9.0b6-macos-arm64.app.tar.gz")'
        in smoke
    )
    assert "'(^|/)[.]_'" in smoke
    assert "'^Learner Studio[.]app(/|$)'" in smoke
    assert smoke.index("archive_members=$(tar -tzf") < smoke.index("tar -xzf")


def test_macos_workflow_reads_mirror_endpoints_only_when_non_empty():
    workflow = _desktop_workflow()
    build = _named_step(workflow, "macos-arm64", "Build offline runtime and signed artifacts")
    enabled = build["run"]

    assert 'if [[ -n "${TAURI_UPDATER_MIRROR_ENDPOINTS:-}" ]]; then' in enabled
    assert enabled.index('if [[ -n "${TAURI_UPDATER_MIRROR_ENDPOINTS:-}" ]]; then') < enabled.index(
        "IFS=',' read -r -a mirror_endpoints"
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="stock macOS /bin/bash regression")
def test_stock_bash_empty_updater_endpoints_reach_cargo_without_unbound_array(tmp_path):
    runtime = tmp_path / "runtime"
    for relative in (
        "python/bin/python3.12",
        "venv/bin/python",
        "venv/bin/node",
        "node/bin/node",
        "node/LICENSE",
    ):
        target = runtime / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")
    (runtime / "runtime.json").write_text(
        json.dumps({"platform": "macos-arm64", "app_version": "0.9.0b6"}),
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cargo_args = tmp_path / "cargo-args.txt"
    fake_cargo = bin_dir / "cargo"
    fake_cargo.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "tauri" ] && [ "$2" = "--version" ]; then\n'
        "  echo tauri-cli-test\n"
        "  exit 0\n"
        "fi\n"
        'printf \'%s\\n\' "$@" > "$PROBE_CARGO_ARGS"\n'
        "exit 42\n",
        encoding="utf-8",
    )
    fake_cargo.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["PROBE_CARGO_ARGS"] = str(cargo_args)
    env["TMPDIR"] = str(tmp_path)

    result = subprocess.run(
        [
            "/bin/bash",
            str(ROOT / "scripts/package_desktop_macos.sh"),
            "--runtime-dir",
            str(runtime),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )

    assert cargo_args.is_file()
    assert b"unbound variable" not in result.stderr
    assert result.returncode == 42


@pytest.mark.skipif(sys.platform != "darwin", reason="stock macOS /bin/bash regression")
def test_stock_bash_packager_parameter_validation_has_no_unbound_array(tmp_path):
    result = subprocess.run(
        [
            "/bin/bash",
            str(ROOT / "scripts/package_desktop_macos.sh"),
            "--updater-endpoint",
            "https://downloads.example.invalid/latest.json",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )

    assert result.returncode != 0
    assert b"--updater-endpoint requires --updater-pubkey" in result.stderr
    assert b"unbound variable" not in result.stderr


RELEASE_DRAFT_PATH = ROOT / ".github/workflows/release-draft.yml"
MERGED_MANIFEST_ARTIFACT = "learner-studio-desktop-updater-manifest"
MACOS_UPDATER_ARTIFACT = "learner-studio-desktop-updater-macos-arm64"
WINDOWS_UPDATER_ARTIFACT = "learner-studio-desktop-updater-windows-x64"


def _release_draft_workflow():
    return yaml.safe_load(RELEASE_DRAFT_PATH.read_text(encoding="utf-8"))


def _triggers(workflow):
    return workflow.get("on", workflow.get(True, {}))


def _step_bodies(job):
    return "\n".join(step.get("run", "") for step in job.get("steps", []))


def test_release_workflows_are_parseable_yaml_with_read_default_permissions():
    for path in (WORKFLOW_PATH, RELEASE_DRAFT_PATH):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(workflow, dict)
        assert isinstance(workflow["jobs"], dict) and workflow["jobs"]
        assert workflow["permissions"] == {"contents": "read"}


def test_desktop_release_triggers_are_preserved_and_reusable():
    triggers = _triggers(_desktop_workflow())

    assert "workflow_dispatch" in triggers
    assert "workflow_call" in triggers
    assert triggers["push"]["branches"] == ["**"]
    for event in ("push", "pull_request"):
        paths = triggers[event]["paths"]
        assert ".github/workflows/desktop-release.yml" in paths
        assert "scripts/prepare_web_package.py" in paths
        assert "scripts/smoke_windows_*.ps1" in paths
        assert "scripts/smoke_windows_*.mjs" in paths
        assert "scripts/generate_updater_manifest.py" in paths
        assert "scripts/merge_updater_manifests.py" in paths
        assert "apps/desktop/**" in paths


def test_assemble_updater_manifest_job_merges_signed_fragments():
    workflow = _desktop_workflow()
    job = workflow["jobs"]["assemble-updater-manifest"]

    assert job["if"] == "vars.TAURI_UPDATER_ENABLED == 'true'"
    assert set(job["needs"]) == {"macos-arm64", "windows-x64"}
    assert int(job["timeout-minutes"]) < 360
    steps = job["steps"]

    checkout = next(step for step in steps if step.get("uses") == "actions/checkout@v4")
    assert checkout["with"]["persist-credentials"] in (False, "false")

    downloads = {
        step["with"]["name"]: step["with"]["path"]
        for step in steps
        if step.get("uses") == "actions/download-artifact@v4"
    }
    assert downloads[MACOS_UPDATER_ARTIFACT] == "dist/updater-fragments/macos-arm64"
    assert downloads[WINDOWS_UPDATER_ARTIFACT] == "dist/updater-fragments/windows-x64"

    merge = _named_step(workflow, "assemble-updater-manifest", "Merge updater manifest fragments")
    run = merge["run"]
    assert "python scripts/merge_updater_manifests.py" in run
    assert "--require-platform darwin-aarch64" in run
    assert "--require-platform windows-x86_64" in run
    assert "--output dist/updater/latest.json" in run
    assert "--input" in run
    assert "--allow-loopback-http" not in run

    validate = _named_step(
        workflow, "assemble-updater-manifest", "Validate merged updater manifest"
    )
    assert "test -s dist/updater/latest.json" in validate["run"]
    assert "darwin-aarch64" in validate["run"] and "windows-x86_64" in validate["run"]

    uploads = [step for step in steps if step.get("uses") == "actions/upload-artifact@v4"]
    assert len(uploads) == 1
    assert uploads[0]["with"]["name"] == MERGED_MANIFEST_ARTIFACT
    assert uploads[0]["with"]["path"] == "dist/updater/latest.json"
    assert uploads[0]["with"]["if-no-files-found"] == "error"
    assert steps.index(validate) < steps.index(uploads[0])

    merge_index = steps.index(merge)
    download_indices = [
        index
        for index, step in enumerate(steps)
        if step.get("uses") == "actions/download-artifact@v4"
    ]
    assert download_indices and max(download_indices) < merge_index


def test_assemble_updater_manifest_job_uses_no_secrets():
    workflow = _desktop_workflow()
    job = workflow["jobs"]["assemble-updater-manifest"]
    serialized = yaml.safe_dump(job)

    assert "secrets." not in serialized
    assert "TAURI_SIGNING_PRIVATE_KEY" not in serialized


def test_release_draft_workflow_triggers_are_tag_push_and_manual_dispatch():
    triggers = _triggers(_release_draft_workflow())

    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"]["tags"] == ["v*"]
    assert "branches" not in triggers["push"]
    assert "pull_request" not in triggers


def test_release_draft_validates_tag_before_building_and_publishing():
    workflow = _release_draft_workflow()
    jobs = workflow["jobs"]

    validate = jobs["validate-release-ref"]
    assert validate["if"] == "github.event.deleted != true"
    run = _step_bodies(validate)
    assert "refs/tags/v*" in run
    assert "TAURI_UPDATER_ENABLED" in run
    assert "TAURI_UPDATER_PUBKEY" in run
    assert "exit 1" in run
    envs = [step.get("env", {}) for step in validate["steps"]]
    assert any(
        env.get("TAURI_UPDATER_ENABLED") == "${{ vars.TAURI_UPDATER_ENABLED }}" for env in envs
    )
    assert any(
        env.get("TAURI_UPDATER_PUBKEY") == "${{ vars.TAURI_UPDATER_PUBKEY }}" for env in envs
    )

    build = jobs["build-desktop-packages"]
    assert build["uses"] == "./.github/workflows/desktop-release.yml"
    assert "steps" not in build
    needs = build["needs"]
    assert needs == "validate-release-ref" or set(needs) == {"validate-release-ref"}

    publish = jobs["publish-draft-release"]
    publish_needs = publish["needs"]
    assert publish_needs == "build-desktop-packages" or set(publish_needs) == {
        "build-desktop-packages"
    }


def test_release_draft_passes_only_declared_signing_secrets_to_the_build():
    build = _release_draft_workflow()["jobs"]["build-desktop-packages"]
    passed = build["secrets"]

    assert passed == {
        "TAURI_SIGNING_PRIVATE_KEY": "${{ secrets.TAURI_SIGNING_PRIVATE_KEY }}",
        "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": "${{ secrets.TAURI_SIGNING_PRIVATE_KEY_PASSWORD }}",
        "SIGNPATH_API_TOKEN": "${{ secrets.SIGNPATH_API_TOKEN }}",
    }

    triggers = _triggers(_desktop_workflow())
    declared = triggers["workflow_call"]["secrets"]
    assert set(declared) == set(passed)
    for secret in declared.values():
        assert secret["required"] in (False, "false")


def test_release_draft_publication_permissions_are_scoped_to_one_job():
    workflow = _release_draft_workflow()

    writers = []
    for job_name, job in workflow["jobs"].items():
        permissions = job.get("permissions")
        if permissions and permissions.get("contents") == "write":
            writers.append(job_name)
    assert writers == ["publish-draft-release"]

    desktop = _desktop_workflow()
    for job_name, job in desktop["jobs"].items():
        permissions = job.get("permissions", {})
        assert permissions.get("contents") != "write", job_name


def test_macos_installer_preserves_quarantine_and_verifies_downloads():
    script = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")
    installer_start = script.index('cat > "$INSTALLER"')
    installer = script[installer_start:]

    assert "xattr" not in installer
    assert "com.apple.quarantine" not in installer
    assert "shasum -a 256" in installer and "SHA-256 mismatch" in installer
    assert "codesign --verify --deep --strict" in installer


def test_release_draft_downloads_desktop_and_updater_artifacts():
    workflow = _release_draft_workflow()
    steps = workflow["jobs"]["publish-draft-release"]["steps"]

    downloads = [step for step in steps if step.get("uses") == "actions/download-artifact@v4"]
    by_name = {step["with"].get("name"): step for step in downloads if "name" in step["with"]}
    assert by_name["learner-studio-desktop-macos-arm64"]["with"]["path"] == (
        "dist/release-artifacts/macos-arm64"
    )
    assert by_name["learner-studio-desktop-windows-x64"]["with"]["path"] == (
        "dist/release-artifacts/windows-x64"
    )
    updater = next(step for step in downloads if "pattern" in step["with"])
    assert updater["with"]["pattern"] == "learner-studio-desktop-updater-*"
    assert updater["if"] == "vars.TAURI_UPDATER_ENABLED == 'true'"


def test_release_draft_stages_packages_signatures_digests_and_merged_manifest():
    workflow = _release_draft_workflow()
    publish = workflow["jobs"]["publish-draft-release"]
    stage = next(step for step in publish["steps"] if step.get("name") == "Stage release assets")
    run = stage["run"]

    assert 'mac_prefix="Learner-Studio-${version_label}-macos-arm64"' in run
    assert 'windows_prefix="Learner-Studio-${version_label}-windows-x64"' in run
    for asset in (
        'stage_one "$mac_dir" "${mac_prefix}.dmg"',
        'stage_one "$mac_dir" "${mac_prefix}.app.tar.gz"',
        'stage_one "$mac_dir" "install-desktop-macos.sh"',
        'stage_one "$windows_dir" "${windows_prefix}-setup.exe"',
        'stage_one "$windows_dir" "${windows_prefix}-portable.zip"',
    ):
        assert asset in run
    assert ".sha256" in run
    assert "${mac_prefix}.app.tar.gz.sig" in run
    assert "${windows_prefix}-setup.exe.sig" in run
    assert 'stage_one "$manifest_dir" "latest.json"' in run
    assert '"${TAURI_UPDATER_ENABLED:-}" == "true"' in run
    updater_index = run.index('"${TAURI_UPDATER_ENABLED:-}" == "true"')
    assert run.index("${mac_prefix}.app.tar.gz.sig") > updater_index
    assert run.index('stage_one "$manifest_dir" "latest.json"') > updater_index
    assert MERGED_MANIFEST_ARTIFACT in run

    verify = next(step for step in publish["steps"] if step.get("name") == "Verify asset digests")
    assert "sha256sum --strict --check" in verify["run"]


def test_release_draft_notes_include_bilingual_macos_open_anyway_steps():
    workflow = _release_draft_workflow()
    publish = workflow["jobs"]["publish-draft-release"]
    create = next(
        step for step in publish["steps"] if step.get("name") == "Create draft GitHub Release"
    )
    notes = create["run"]

    assert "System Settings → Privacy & Security → Open Anyway" in notes
    assert "系统设置 → 隐私与安全性" in notes
    assert "仍要打开" in notes
    assert "Do not remove macOS quarantine attributes manually" in notes
    assert "不要手动删除 macOS 隔离属性" in notes


def test_release_draft_creates_draft_release_with_gh_cli():
    workflow = _release_draft_workflow()
    publish = workflow["jobs"]["publish-draft-release"]
    create = next(
        step for step in publish["steps"] if step.get("name") == "Create draft GitHub Release"
    )

    assert create["env"]["GH_TOKEN"] == "${{ github.token }}"
    run = create["run"]
    assert "gh release create" in run
    assert "--draft" in run
    assert '--repo "$GITHUB_REPOSITORY"' in run
    assert "git/ref/tags/" in run
    stage_index = next(
        index
        for index, step in enumerate(publish["steps"])
        if step.get("name") == "Stage release assets"
    )
    create_index = publish["steps"].index(create)
    verify_index = next(
        index
        for index, step in enumerate(publish["steps"])
        if step.get("name") == "Verify asset digests"
    )
    assert stage_index < verify_index < create_index


def test_release_draft_never_marks_prerelease_and_warns_to_publish_latest():
    workflow_text = RELEASE_DRAFT_PATH.read_text(encoding="utf-8")
    assert "--prerelease" not in workflow_text

    workflow = _release_draft_workflow()
    publish = workflow["jobs"]["publish-draft-release"]
    create = next(
        step for step in publish["steps"] if step.get("name") == "Create draft GitHub Release"
    )
    assert 'cat > "$RUNNER_TEMP/release-notes.md"' in create["run"]
    assert '--notes-file "$RUNNER_TEMP/release-notes.md"' in create["run"]
    assert "cat > release-notes.md" not in create["run"]
    assert "--notes-file release-notes.md" not in create["run"]
    assert "Draft desktop release built from tag" not in create["run"]
    assert "## Learner Studio desktop beta" in create["run"]
    assert "## Learner Studio 桌面 Beta" in create["run"]
    assert "Apple Silicon macOS" in create["run"]
    assert "Windows x64" in create["run"]
    assert "shasum -a 256 -c" in create["run"]
    assert "Get-FileHash" in create["run"]
    assert "ad-hoc signed" in create["run"]
    assert "Authenticode" in create["run"]
    assert "SignPath Foundation" in create["run"]
    summary_line = next(
        line for line in create["run"].splitlines() if "GITHUB_STEP_SUMMARY" in line
    )
    assert "Set as the latest release" in create["run"]
    assert "Set as a pre-release" in create["run"]
    assert "/releases/latest/download/latest.json" in create["run"]
    assert create["run"].index(summary_line) < create["run"].index('gh release create "$tag"')

    signing_runbook = (ROOT / "docs-for-user/RELEASE-SIGNING.md").read_text(encoding="utf-8")
    assert "Set as the latest release" in signing_runbook
    assert "Set as a pre-release" in signing_runbook
    assert "/releases/latest/download/latest.json" in signing_runbook
    assert "404" in signing_runbook


def test_workflows_do_not_echo_signing_secret_values():
    for path in (WORKFLOW_PATH, RELEASE_DRAFT_PATH):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_name, job in workflow["jobs"].items():
            for step in job.get("steps", []):
                run = step.get("run", "")
                for line in run.splitlines():
                    stripped = line.strip()
                    if re.match(r"^(echo|printf|Write-Host|print)\b", stripped):
                        assert "$TAURI_SIGNING_PRIVATE_KEY" not in stripped, (path, job_name)
                        assert "${TAURI_SIGNING_PRIVATE_KEY" not in stripped, (path, job_name)
                assert "echo $GH_TOKEN" not in run and "echo ${GH_TOKEN" not in run


def test_release_draft_publish_job_uses_no_repository_secrets():
    workflow = _release_draft_workflow()
    publish = workflow["jobs"]["publish-draft-release"]
    serialized = yaml.safe_dump(publish)

    assert "secrets." not in serialized
    assert "TAURI_SIGNING_PRIVATE_KEY" not in serialized


def test_release_artifact_names_are_consistent_across_workflows():
    desktop = _desktop_workflow()
    upload_names = set()
    for job in desktop["jobs"].values():
        for step in job.get("steps", []):
            if step.get("uses") == "actions/upload-artifact@v4":
                upload_names.add(step["with"]["name"])

    assert "learner-studio-desktop-macos-arm64" in upload_names
    assert "learner-studio-desktop-windows-x64" in upload_names
    assert MACOS_UPDATER_ARTIFACT in upload_names
    assert WINDOWS_UPDATER_ARTIFACT in upload_names
    assert MERGED_MANIFEST_ARTIFACT in upload_names

    publish = _release_draft_workflow()["jobs"]["publish-draft-release"]
    for step in publish["steps"]:
        if step.get("uses") != "actions/download-artifact@v4":
            continue
        name = step["with"].get("name")
        if name is not None:
            assert name in upload_names


def test_desktop_packagers_remap_compile_time_paths_and_scan_final_packages():
    macos = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")
    windows = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")

    for script in (macos, windows):
        assert "--remap-path-prefix=" in script
        assert "/learner-studio" in script
        assert "/builder" in script
        assert "/cargo" in script
        assert "/rustup" in script
    assert 'export RUSTFLAGS="${RUSTFLAGS:+$RUSTFLAGS }$REMAP_RUSTFLAGS"' in macos
    assert "packaged app local-path scan: 0 findings" in macos
    assert "Windows package local-path scan: 0 findings" in windows
    assert "file:///private/" in macos and "file:///private/" in windows


def test_release_shell_never_embeds_compile_time_source_checkout():
    runtime = (ROOT / "apps/desktop/src-tauri/src/runtime.rs").read_text(encoding="utf-8")
    sidecar = (ROOT / "apps/desktop/src-tauri/src/sidecar.rs").read_text(encoding="utf-8")
    cargo = (ROOT / "apps/desktop/src-tauri/Cargo.toml").read_text(encoding="utf-8")

    assert "#[cfg(debug_assertions)]\nfn compile_time_repository()" in runtime
    assert (
        "#[cfg(not(debug_assertions))]\nfn compile_time_repository() -> Option<PathBuf> {\n    None\n}"
        in runtime
    )
    assert "pub(crate) fn installed_home()" in runtime
    assert "crate::runtime::installed_home()" in sidecar
    assert 'env!("CARGO_MANIFEST_DIR")' not in sidecar
    assert '[profile.release]\nstrip = "symbols"' in cargo


def test_every_actions_checkout_disables_persisted_credentials():
    failures = []
    for workflow_path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
        for job in (workflow.get("jobs") or {}).values():
            for step in job.get("steps") or []:
                if step.get("uses", "").startswith("actions/checkout@"):
                    if step.get("with", {}).get("persist-credentials") is not False:
                        failures.append(
                            f"{workflow_path.name}:{step.get('name', step.get('uses'))}"
                        )
    assert failures == []


def test_secrets_baseline_has_no_stale_wave3_entries_or_implicit_verdicts():
    baseline = json.loads((ROOT / ".secrets.baseline").read_text(encoding="utf-8"))
    rows = [row for rows in baseline["results"].values() for row in rows]

    assert all("is_secret" in row for row in rows)
    assert not any(row.get("is_secret") is True for row in rows)
    absent = {
        "tests/services/config/test_embedding_runtime.py:985b0557",
        "tests/services/llm/test_factory_provider_exec.py:6b8f36db",
        "tests/services/test_model_catalog.py:3090ca86",
        "deeptutor_web/.next/static/chunks/1812.a8ac8fdc5a3b4b48.js:fd820149",
        "deeptutor_web/.next/static/chunks/51fb665c.78ac1a2ce8e85b14.js:372ea08c",
    }
    present = {
        f"{filename}:{row['hashed_secret'][:8]}"
        for filename, rows in baseline["results"].items()
        for row in rows
    }
    assert absent.isdisjoint(present)


def test_packaged_path_leak_scans_use_path_boundaries_not_bare_usernames():
    macos = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")
    windows = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")
    builder = (ROOT / "scripts/build_desktop_runtime.py").read_text(encoding="utf-8")

    assert "Path.home().name," not in macos
    assert "Path.home().name," not in builder
    assert "(Split-Path -Leaf $env:USERPROFILE)" not in windows
    assert 'f"/Users/{username}"' in builder or '"/Users/{username}"' in builder
    assert 'f"/Users/{username}"' in macos or '"/Users/{username}"' in macos
    assert "Users/$UserName" in windows
    assert "Users\\$UserName" in windows
    assert "$env:USERPROFILE.Replace" in windows
    assert "$Root.Replace" in windows
    assert "$Scratch.Replace" in windows
    assert "$env:TEMP.Replace" in windows
    assert "GENERIC_TMP_DIRS" in macos
    assert 'rstrip("/")' in macos
    assert windows.index("$Hits = New-Object") < windows.index("Compress-Archive")


def test_package_leak_scan_skips_only_third_party_native_extensions_and_sboms():
    macos = (ROOT / "scripts/package_desktop_macos.sh").read_text(encoding="utf-8")
    windows = (ROOT / "scripts/package_desktop_windows.ps1").read_text(encoding="utf-8")

    assert 'OWN_PACKAGE_PREFIXES = ("deeptutor", "learner_studio")' in macos
    assert 'THIRD_PARTY_NATIVE_SUFFIXES = {".so", ".dylib", ".pyd", ".dll"}' in macos
    assert 'relative[1] == "sboms"' in macos
    assert "top_level.startswith(OWN_PACKAGE_PREFIXES)" in macos
    assert "not should_scan(path)" in macos
    assert "$IsOwnedPackage = $TopLevel.StartsWith('deeptutor')" in windows
    assert "$TopLevel.StartsWith('learner_studio')" in windows
    assert "$Relative -match '\\.dist-info/sboms/'" in windows
    assert "@('.so', '.pyd', '.dll')" in windows
    assert "if ($SkipThirdPartyNative) { continue }" in windows
