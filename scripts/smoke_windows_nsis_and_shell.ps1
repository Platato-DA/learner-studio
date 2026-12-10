# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerExe,
    [string]$DiagnosticsDir = '',
    [string]$WorkDir = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') {
    throw 'This NSIS installer and shell smoke must run on Windows.'
}

$codePage = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage').ACP
Write-Host "System ANSI code page: $codePage"
if ([string]$codePage -eq '65001') {
    throw 'Runner ANSI code page is UTF-8; this smoke must exercise the legacy non-UTF-8 path.'
}

if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    $runnerTemp = [System.Environment]::GetEnvironmentVariable('RUNNER_TEMP')
    $tempRoot = if ([string]::IsNullOrWhiteSpace($runnerTemp)) {
        [System.IO.Path]::GetTempPath()
    } else {
        $runnerTemp
    }
    $WorkDir = Join-Path $tempRoot 'desktop-nsis-shell-smoke'
}
$WorkDir = [System.IO.Path]::GetFullPath($WorkDir)
if ([string]::IsNullOrWhiteSpace($DiagnosticsDir)) {
    $DiagnosticsDir = Join-Path $WorkDir 'diagnostics'
}
$DiagnosticsDir = [System.IO.Path]::GetFullPath($DiagnosticsDir)

$script:RedactionPaths = New-Object System.Collections.Generic.List[string]

function Add-RedactionPath {
    param([string]$Path)
    if (-not [string]::IsNullOrWhiteSpace($Path) -and -not $script:RedactionPaths.Contains($Path)) {
        $script:RedactionPaths.Add($Path)
    }
}

function ConvertTo-RedactedText {
    param([AllowNull()][string]$Text)
    if ($null -eq $Text) {
        return ''
    }
    $Text = [regex]::Replace($Text, 'LEARNER_STUDIO_DESKTOP_READY\s+\{[^\r\n]*\}', 'LEARNER_STUDIO_DESKTOP_READY <redacted>')
    $Text = [regex]::Replace($Text, '(?i)(token=)(?:''[^''\r\n]*''?|"[^"\r\n]*"?|[^&\s"'']+)', '$1<redacted>')
    foreach ($token in ($script:RedactionPaths | Sort-Object Length -Descending)) {
        foreach ($variant in @($token, $token.Replace('\', '/')) | Select-Object -Unique) {
            if (-not [string]::IsNullOrWhiteSpace($variant)) {
                $Text = [regex]::Replace(
                    $Text,
                    [regex]::Escape($variant),
                    '<redacted-path>',
                    [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
                )
            }
        }
    }
    return $Text
}

function Read-TextShared {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $null
    }
    $stream = $null
    $reader = $null
    try {
        $stream = [System.IO.FileStream]::new($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $reader = [System.IO.StreamReader]::new($stream, [System.Text.Encoding]::UTF8)
        return $reader.ReadToEnd()
    } catch {
        return $null
    } finally {
        if ($null -ne $reader) {
            $reader.Dispose()
        } elseif ($null -ne $stream) {
            $stream.Dispose()
        }
    }
}

function Copy-RedactedLog {
    param(
        [string]$SourcePath,
        [string]$DestinationPath
    )
    $text = Read-TextShared -Path $SourcePath
    if ($null -eq $text) {
        $text = "missing`n"
    }
    [System.IO.File]::WriteAllText($DestinationPath, (ConvertTo-RedactedText -Text $text), [System.Text.UTF8Encoding]::new($false))
}

function Get-PathBoundaryPrefix {
    param([string]$Root)
    $prefix = [System.IO.Path]::GetFullPath($Root)
    $separator = [string][System.IO.Path]::DirectorySeparatorChar
    if (-not $prefix.EndsWith($separator)) {
        $prefix += $separator
    }
    return $prefix
}

function Get-InstallProcesses {
    param([string]$Root)
    $prefix = Get-PathBoundaryPrefix -Root $Root
    $wanted = @('learner-studio.exe', 'python.exe', 'node.exe')
    return @(Get-CimInstance Win32_Process | Where-Object {
        try {
            if ([string]::IsNullOrWhiteSpace($_.ExecutablePath)) {
                $false
            } else {
                $imageName = [System.IO.Path]::GetFileName($_.ExecutablePath).ToLowerInvariant()
                $fullPath = [System.IO.Path]::GetFullPath($_.ExecutablePath)
                ($wanted -contains $imageName) -and $fullPath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
            }
        } catch {
            $false
        }
    })
}

function Stop-InstallProcesses {
    param([string]$Root)
    foreach ($process in @(Get-InstallProcesses -Root $Root)) {
        try { & taskkill /PID $process.ProcessId /T /F *> $null } catch { }
    }
}

function Get-PackagedPythonListenPorts {
    param([string]$Root)
    $pythonIds = @(Get-InstallProcesses -Root $Root | Where-Object {
        [string]$_.Name -ieq 'python.exe'
    } | ForEach-Object { $_.ProcessId })
    if ($pythonIds.Count -eq 0) {
        return @()
    }
    $loopbackAddresses = @('127.0.0.1', '0.0.0.0', '::1', '::')
    return @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {
        ($pythonIds -contains $_.OwningProcess) -and ($loopbackAddresses -contains [string]$_.LocalAddress)
    } | ForEach-Object { [int]$_.LocalPort } | Sort-Object -Unique)
}

function Test-LoopbackHealthReady {
    param([int]$Port)
    try {
        $health = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 3 -NoProxy
        if ($health.StatusCode -ne 200) {
            return $false
        }
        $body = $health.Content | ConvertFrom-Json
        return $body.status -eq 'ready'
    } catch {
        return $false
    }
}

function Wait-ForCondition {
    param(
        [scriptblock]$Condition,
        [int]$TimeoutSeconds,
        [int]$PollMilliseconds = 250
    )
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    while ($clock.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        if (& $Condition) {
            return $true
        }
        Start-Sleep -Milliseconds $PollMilliseconds
    }
    return [bool](& $Condition)
}

function Test-SamePath {
    param(
        [string]$First,
        [string]$Second
    )
    return [string]::Equals(
        [System.IO.Path]::GetFullPath($First),
        [System.IO.Path]::GetFullPath($Second),
        [System.StringComparison]::OrdinalIgnoreCase
    )
}

function Get-PyvenvHomeLine {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return ''
    }
    $line = [System.IO.File]::ReadAllLines($Path) | Where-Object { $_ -match '^home\s*=' } | Select-Object -First 1
    if ($null -eq $line) {
        return ''
    }
    return [string]$line
}

function Get-ReadyPayloadFromShellLog {
    param([AllowNull()][string]$ShellLogText)
    if ([string]::IsNullOrWhiteSpace($ShellLogText)) {
        return $null
    }
    $match = [regex]::Match($ShellLogText, 'sidecar process started; ready file ([^\r\n]+)')
    if (-not $match.Success) {
        return $null
    }
    $readyPath = $match.Groups[1].Value.Trim()
    if (-not (Test-Path -LiteralPath $readyPath -PathType Leaf)) {
        return $null
    }
    try {
        return Get-Content -LiteralPath $readyPath -Raw -Encoding utf8 | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Get-UninstallerCandidates {
    param([string]$InstallDir)
    if (-not (Test-Path -LiteralPath $InstallDir -PathType Container)) {
        return @()
    }
    return @(Get-ChildItem -LiteralPath $InstallDir -Filter '*.exe' -File -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match 'uninstall'
    })
}

function Get-UninstallCommandProcesses {
    param(
        [string]$InstallDir,
        [string]$UninstallerPath
    )
    $installPattern = [regex]::Escape($InstallDir)
    $uninstallerPattern = [regex]::Escape($UninstallerPath)
    return @(Get-CimInstance Win32_Process | Where-Object {
        try {
            $commandLine = [string]$_.CommandLine
            -not [string]::IsNullOrWhiteSpace($commandLine) -and (
                $commandLine -match $installPattern -or $commandLine -match $uninstallerPattern
            )
        } catch {
            $false
        }
    })
}

function Invoke-NsisUninstall {
    param(
        [string]$UninstallerPath,
        [string]$InstallDir,
        [System.Collections.IDictionary]$Summary
    )
    $uninstallProcess = Start-Process -FilePath $UninstallerPath -ArgumentList '/S' -Wait -PassThru
    $Summary['uninstall_exit_code'] = $uninstallProcess.ExitCode
    if ($uninstallProcess.ExitCode -ne 0) {
        throw "NSIS uninstaller exited with code $($uninstallProcess.ExitCode)"
    }

    $shellExe = Join-Path $InstallDir 'learner-studio.exe'
    $venvPython = Join-Path $InstallDir 'runtime\venv\Scripts\python.exe'
    $venvNode = Join-Path $InstallDir 'runtime\venv\Scripts\node.exe'
    $uninstallClock = [System.Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        $coreRemoved = -not (Test-Path -LiteralPath $shellExe -PathType Leaf) -and
            -not (Test-Path -LiteralPath $venvPython -PathType Leaf) -and
            -not (Test-Path -LiteralPath $venvNode -PathType Leaf)
        $complete = $coreRemoved -and
            @(Get-InstallProcesses -Root $InstallDir).Count -eq 0 -and
            @(Get-UninstallCommandProcesses -InstallDir $InstallDir -UninstallerPath $UninstallerPath).Count -eq 0
        if ($complete -or $uninstallClock.Elapsed.TotalSeconds -ge 60) {
            break
        }
        Start-Sleep -Milliseconds 250
    }
    if (-not $complete) {
        $remaining = @(Get-InstallProcesses -Root $InstallDir)
        $details = if ($remaining.Count -gt 0) {
            ($remaining | ForEach-Object { "$($_.ProcessId) $($_.ExecutablePath)" }) -join '; '
        } else {
            'core binaries still present or uninstaller still running'
        }
        throw "NSIS uninstall did not finish within 60 seconds: $details"
    }
}

$installerPath = ''
$installDir = if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    ''
} else {
    Join-Path $env:LOCALAPPDATA 'Learner Studio'
}
$studyHome = Join-Path $WorkDir '学习 测试\Learner Studio'
$logDir = Join-Path $studyHome 'data\user\logs'
$shellLog = Join-Path $logDir 'desktop-shell.log'
$stdoutLog = Join-Path $logDir 'desktop-sidecar.stdout.log'
$stderrLog = Join-Path $logDir 'desktop-sidecar.stderr.log'
$launcherPid = Join-Path $studyHome 'data\user\launcher.pid'

Add-RedactionPath -Path $WorkDir
Add-RedactionPath -Path $DiagnosticsDir
Add-RedactionPath -Path $studyHome
Add-RedactionPath -Path $installDir
Add-RedactionPath -Path $InstallerExe
Add-RedactionPath -Path ([System.Environment]::GetEnvironmentVariable('USERPROFILE'))
Add-RedactionPath -Path ([System.Environment]::GetEnvironmentVariable('TEMP'))

if (Test-Path -LiteralPath $WorkDir) {
    Remove-Item -LiteralPath $WorkDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $DiagnosticsDir | Out-Null

$summary = [ordered]@{
    schema_version = 1
    started_at_utc = [System.DateTimeOffset]::UtcNow.ToString('o')
    ansi_code_page = [string]$codePage
    installer_name = [System.IO.Path]::GetFileName($InstallerExe)
    install_dir = $installDir
    learner_studio_home = $studyHome
    phase = 'starting'
    succeeded = $false
    error = ''
    close_method = 'not_started'
    shell_pid = 0
    main_window_handle = 0
    ready_seconds = 0.0
    backend_health = 'not_attempted'
    uninstall_exit_code = $null
    uninstalled = $false
    installation_owned_by_smoke = $false
    cleanup_uninstall_attempted = $false
    diagnostics_copied = @()
    diagnostic_errors = @()
}

$failure = $null
$proc = $null
$uninstallerPath = ''
$uninstallAttempted = $false
$installationOwnedBySmoke = $false
$diagnosticErrors = New-Object System.Collections.Generic.List[string]

try {
    if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        throw 'LOCALAPPDATA is required to locate the current-user NSIS installation.'
    }
    $installerPath = (Resolve-Path -LiteralPath $InstallerExe).Path
    if ([System.IO.Path]::GetExtension($installerPath) -ne '.exe') {
        throw "InstallerExe must be an .exe: $installerPath"
    }
    Add-RedactionPath -Path $installerPath
    if (Test-Path -LiteralPath $installDir) {
        throw "Refusing to replace an existing Learner Studio installation at $installDir"
    }

    $summary['phase'] = 'nsis-install'
    $installationOwnedBySmoke = $true
    $summary['installation_owned_by_smoke'] = $true
    $installProcess = Start-Process -FilePath $installerPath -ArgumentList '/S' -Wait -PassThru
    $summary['installer_exit_code'] = $installProcess.ExitCode
    if ($installProcess.ExitCode -ne 0) {
        throw "NSIS installer exited with code $($installProcess.ExitCode)"
    }

    $shellExe = Join-Path $installDir 'learner-studio.exe'
    $runtimeDir = Join-Path $installDir 'runtime'
    $venvPython = Join-Path $runtimeDir 'venv\Scripts\python.exe'
    $venvNode = Join-Path $runtimeDir 'venv\Scripts\node.exe'
    $pyvenv = Join-Path $runtimeDir 'venv\pyvenv.cfg'
    $required = @(
        $shellExe,
        (Join-Path $installDir 'runtime\runtime.json'),
        $venvPython,
        $venvNode,
        $pyvenv
    )
    $installed = Wait-ForCondition -TimeoutSeconds 60 -Condition {
        foreach ($path in $required) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
                return $false
            }
        }
        return $true
    }
    if (-not $installed) {
        throw 'NSIS installer did not produce the required shell, runtime manifest, Python and Node files within 60 seconds'
    }
    foreach ($path in $required) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Installed layout is missing $path"
        }
    }

    $uninstallers = @(Get-UninstallerCandidates -InstallDir $installDir)
    if ($uninstallers.Count -ne 1) {
        throw "Expected exactly one NSIS uninstaller in $installDir, found $($uninstallers.Count)"
    }
    $uninstallerPath = $uninstallers[0].FullName
    $summary['uninstaller_name'] = $uninstallers[0].Name
    Add-RedactionPath -Path $uninstallerPath
    $summary['pyvenv_home_before_shell'] = Get-PyvenvHomeLine -Path $pyvenv

    $summary['phase'] = 'shell-start'
    $psi = [System.Diagnostics.ProcessStartInfo]::new($shellExe)
    $psi.WorkingDirectory = $installDir
    $psi.UseShellExecute = $false
    foreach ($name in @('PYTHONUTF8', 'PYTHONIOENCODING', 'PYTHONHOME', 'PYTHONPATH', 'LEARNER_STUDIO_REPO', 'LEARNER_STUDIO_PYTHON', 'LEARNER_STUDIO_HOME', 'DEEPTUTOR_HOME', 'BACKEND_PORT', 'FRONTEND_PORT', 'PORT')) {
        [void]$psi.Environment.Remove($name)
    }
    $psi.Environment['LEARNER_STUDIO_HOME'] = $studyHome

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $proc) {
        throw 'Failed to start learner-studio.exe'
    }
    $summary['shell_pid'] = $proc.Id

    $readyMilestone = 'backend health validated; navigated to loopback bootstrap URL'
    $ready = $false
    $shellText = ''
    while ($clock.Elapsed.TotalSeconds -lt 180) {
        if ($proc.HasExited) {
            throw "learner-studio.exe exited with code $($proc.ExitCode) before the shell became ready"
        }
        $shellText = Read-TextShared -Path $shellLog
        if ($null -ne $shellText -and $shellText.Contains($readyMilestone)) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 250
    }
    if (-not $ready) {
        throw 'desktop-shell.log did not record backend health validation within 180 seconds'
    }
    $summary['ready_seconds'] = [math]::Round($clock.Elapsed.TotalSeconds, 3)
    $proc.Refresh()
    $summary['main_window_handle'] = $proc.MainWindowHandle.ToInt64()
    Write-Host "Shell ready after $([math]::Round($clock.Elapsed.TotalSeconds, 1)) seconds; MainWindowHandle=$($proc.MainWindowHandle)"

    $summary['phase'] = 'shell-verify'
    $pyvenvHomeLine = Get-PyvenvHomeLine -Path $pyvenv
    $summary['pyvenv_home_after_shell'] = $pyvenvHomeLine
    if ([string]::IsNullOrWhiteSpace($pyvenvHomeLine)) {
        throw 'runtime\venv\pyvenv.cfg has no home line after shell startup'
    }
    $configuredPythonHome = ($pyvenvHomeLine -replace '^home\s*=\s*', '').Trim()
    if (-not [System.IO.Path]::IsPathRooted($configuredPythonHome)) {
        throw 'runtime\venv\pyvenv.cfg still uses a relative home; the Rust shell repair did not run'
    }
    if (-not (Test-SamePath -First $configuredPythonHome -Second (Join-Path $runtimeDir 'python'))) {
        throw "runtime\venv\pyvenv.cfg home is $configuredPythonHome, expected the installed runtime python home"
    }

    foreach ($path in @($stdoutLog, $stderrLog)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Expected sidecar log is missing: $path"
        }
    }
    $stdoutText = Read-TextShared -Path $stdoutLog
    $stderrText = Read-TextShared -Path $stderrLog
    $combinedLogs = [string]$stdoutText + "`n" + [string]$stderrText
    foreach ($pattern in @('UnicodeDecodeError', 'UnicodeEncodeError', 'BrokenPipeError', 'OSError: \[Errno 22\]')) {
        if ($combinedLogs -match $pattern) {
            throw "Sidecar logs contain decoding or broken-pipe failure pattern: $pattern"
        }
    }

    $readyPayload = Get-ReadyPayloadFromShellLog -ShellLogText $shellText
    $backendPort = 0
    if ($null -ne $readyPayload) {
        $backendUrlProperty = $readyPayload.PSObject.Properties['backend_url']
        if ($null -ne $backendUrlProperty -and -not [string]::IsNullOrWhiteSpace([string]$backendUrlProperty.Value)) {
            $backendUri = [System.Uri]([string]$backendUrlProperty.Value)
            if ($backendUri.Scheme -ne 'http' -or -not $backendUri.IsLoopback) {
                throw 'ready payload backend_url is not loopback http'
            }
            $backendPort = $backendUri.Port
        }
    }
    if ($backendPort -gt 0) {
        if (-not (Test-LoopbackHealthReady -Port $backendPort)) {
            throw 'ready payload backend port did not return /health ready'
        }
        $summary['backend_health'] = 'ready'
        $summary['backend_port'] = $backendPort
    } else {
        $pythonPorts = @(Get-PackagedPythonListenPorts -Root $installDir)
        foreach ($port in $pythonPorts) {
            if (Test-LoopbackHealthReady -Port $port) {
                $backendPort = $port
                break
            }
        }
        if ($backendPort -gt 0) {
            $summary['backend_health'] = 'ready'
            $summary['backend_port'] = $backendPort
        } elseif ($pythonPorts.Count -gt 0) {
            throw 'packaged Python loopback listener did not return /health ready'
        } else {
            $summary['backend_health'] = 'not_attempted_no_packaged_python_listener'
        }
    }

    $summary['phase'] = 'shell-close'
    $proc.Refresh()
    if ($proc.HasExited) {
        $summary['close_method'] = 'already_exited'
    } elseif ($proc.MainWindowHandle -ne [System.IntPtr]::Zero) {
        $closeAccepted = $proc.CloseMainWindow()
        if ($closeAccepted -and $proc.WaitForExit(30000)) {
            $summary['close_method'] = 'CloseMainWindow'
        } else {
            $summary['close_method'] = if ($closeAccepted) { 'CloseMainWindow_timeout_taskkill' } else { 'CloseMainWindow_refused_taskkill' }
            & taskkill /PID $proc.Id /T /F *> $null
            if (-not $proc.WaitForExit(10000) -and -not $proc.HasExited) {
                throw 'learner-studio.exe did not exit after CloseMainWindow fallback cleanup'
            }
        }
    } else {
        $summary['close_method'] = 'no_main_window_taskkill'
        & taskkill /PID $proc.Id /T /F *> $null
        if (-not $proc.WaitForExit(10000) -and -not $proc.HasExited) {
            throw 'learner-studio.exe did not exit after safe fallback cleanup'
        }
    }
    if ($proc.HasExited) {
        $summary['shell_exit_code'] = $proc.ExitCode
    }

    $processesClear = Wait-ForCondition -TimeoutSeconds 15 -Condition {
        @(Get-InstallProcesses -Root $installDir).Count -eq 0
    }
    if (-not $processesClear) {
        $survivors = @(Get-InstallProcesses -Root $installDir)
        throw "Installed processes survived shell shutdown: $(($survivors | ForEach-Object { "$($_.ProcessId) $($_.ExecutablePath)" }) -join '; ')"
    }
    $launcherPidRemoved = Wait-ForCondition -TimeoutSeconds 10 -Condition {
        -not (Test-Path -LiteralPath $launcherPid -PathType Leaf)
    }
    if (-not $launcherPidRemoved) {
        throw 'launcher.pid was left behind after shell shutdown'
    }

    $summary['phase'] = 'nsis-uninstall'
    $uninstallAttempted = $true
    Invoke-NsisUninstall -UninstallerPath $uninstallerPath -InstallDir $installDir -Summary $summary
    $summary['uninstalled'] = $true
    $summary['phase'] = 'passed'
    $summary['succeeded'] = $true
    Write-Host 'NSIS installer, real shell first-start, shutdown and uninstall smoke passed.'
} catch {
    $failure = $_
    $summary['succeeded'] = $false
    $summary['error'] = $_.Exception.Message
    if ([string]::IsNullOrWhiteSpace([string]$summary['phase']) -or $summary['phase'] -eq 'passed') {
        $summary['phase'] = 'failed'
    }
} finally {
    if ($null -ne $proc) {
        try {
            if (-not $proc.HasExited) {
                & taskkill /PID $proc.Id /T /F *> $null
            }
        } catch { }
    }
    if ($installationOwnedBySmoke -and -not [string]::IsNullOrWhiteSpace($installDir)) {
        try {
            Stop-InstallProcesses -Root $installDir
        } catch {
            $diagnosticErrors.Add("process sweep failed: $($_.Exception.Message)")
        }

        if (-not $uninstallAttempted) {
            try {
                $cleanupUninstallers = @(Get-UninstallerCandidates -InstallDir $installDir)
                if ($cleanupUninstallers.Count -eq 1) {
                    $summary['cleanup_uninstall_attempted'] = $true
                    Invoke-NsisUninstall -UninstallerPath $cleanupUninstallers[0].FullName -InstallDir $installDir -Summary $summary
                    $summary['uninstalled'] = $true
                }
            } catch {
                $diagnosticErrors.Add("cleanup uninstall failed: $($_.Exception.Message)")
            }
        }
    }

    try {
        New-Item -ItemType Directory -Force -Path $DiagnosticsDir | Out-Null
        $copied = New-Object System.Collections.Generic.List[string]
        foreach ($pair in @(
            @($shellLog, 'desktop-shell.log'),
            @($stdoutLog, 'desktop-sidecar.stdout.log'),
            @($stderrLog, 'desktop-sidecar.stderr.log')
        )) {
            try {
                Copy-RedactedLog -SourcePath $pair[0] -DestinationPath (Join-Path $DiagnosticsDir $pair[1])
                $copied.Add($pair[1])
            } catch {
                $diagnosticErrors.Add("copy $($pair[1]) failed: $($_.Exception.Message)")
            }
        }
        $summary['diagnostics_copied'] = @($copied)
    } catch {
        $diagnosticErrors.Add("diagnostics directory failed: $($_.Exception.Message)")
    }

    $summary['finished_at_utc'] = [System.DateTimeOffset]::UtcNow.ToString('o')
    $summary['diagnostic_errors'] = @($diagnosticErrors)
    try {
        $summaryJson = $summary | ConvertTo-Json -Depth 8
        $summaryJson = ConvertTo-RedactedText -Text $summaryJson
        [System.IO.File]::WriteAllText((Join-Path $DiagnosticsDir 'shell-smoke-summary.json'), $summaryJson, [System.Text.UTF8Encoding]::new($false))
    } catch {
        $diagnosticErrors.Add("summary write failed: $($_.Exception.Message)")
        Write-Host "could not write shell-smoke-summary.json: $($_.Exception.Message)"
    }
}

if ($diagnosticErrors.Count -gt 0) {
    Write-Host "diagnostic warnings: $(@($diagnosticErrors) -join '; ')"
}
if ($null -ne $failure) {
    throw "NSIS installer and shell smoke failed: $($failure.Exception.Message)"
}
if ($diagnosticErrors.Count -gt 0) {
    throw 'NSIS installer and shell smoke diagnostics were incomplete'
}
