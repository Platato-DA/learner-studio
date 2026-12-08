#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PortableZip,
    [string]$WorkDir = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') {
    throw 'This packaged first-start smoke must run on Windows.'
}
if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    $runnerTemp = [System.Environment]::GetEnvironmentVariable('RUNNER_TEMP')
    $tempRoot = if ([string]::IsNullOrWhiteSpace($runnerTemp)) {
        [System.IO.Path]::GetTempPath()
    } else {
        $runnerTemp
    }
    $WorkDir = Join-Path $tempRoot 'desktop-first-start'
}

function Write-RedactedTail {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Write-Host "--- $Path missing ---"
        return
    }
    Write-Host "--- $Path (tail, redacted) ---"
    $text = ''
    $stream = $null
    $reader = $null
    try {
        $stream = [System.IO.FileStream]::new($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $reader = [System.IO.StreamReader]::new($stream, [System.Text.Encoding]::UTF8)
        $text = $reader.ReadToEnd()
    } catch {
        Write-Host "could not read ${Path}: $($_.Exception.Message)"
        return
    } finally {
        if ($null -ne $reader) {
            $reader.Dispose()
        } elseif ($null -ne $stream) {
            $stream.Dispose()
        }
    }
    $text = [regex]::Replace($text, 'LEARNER_STUDIO_DESKTOP_READY\s+\{[^\r\n]*\}', 'LEARNER_STUDIO_DESKTOP_READY <redacted>')
    $text = [regex]::Replace($text, '(?i)(token=)(?:''[^''\r\n]*''?|"[^"\r\n]*"?|[^&\s"'']+)', '$1<redacted>')
    $lines = $text -split "`r?`n"
    $lines | Select-Object -Last 80 | ForEach-Object { Write-Host $_ }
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

function Stop-RuntimeProcesses {
    param([string]$Root)
    $prefix = Get-PathBoundaryPrefix -Root $Root
    Get-CimInstance Win32_Process | Where-Object {
        try {
            $_.ExecutablePath -and [System.IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
        } catch {
            $false
        }
    } | ForEach-Object {
        try { & taskkill /PID $_.ProcessId /T /F *> $null } catch { }
    }
}

$pipeDrainSource = @'
using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

public sealed class ShellPipeDrain
{
    private static readonly byte[] ReadyPrefix = Encoding.ASCII.GetBytes("LEARNER_STUDIO_DESKTOP_READY ");
    private static readonly Regex TokenPattern = new Regex("(token=)(?:\'[^\'\\r\\n]*\'?|\"[^\"\\r\\n]*\"?|[^&\\s\"\']+)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private readonly Stream source;
    private readonly string path;
    public int InvalidUtf8Lines;
    public string LogError;
    public readonly Thread Worker;

    public ShellPipeDrain(Stream source, string path)
    {
        this.source = source;
        this.path = path;
        Worker = new Thread(Run) { IsBackground = true, Name = "shell-pipe-drain" };
        Worker.Start();
    }

    private void Run()
    {
        var strict = new UTF8Encoding(false, true);
        FileStream output = null;
        try
        {
            output = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite);
        }
        catch (Exception error)
        {
            RecordLogError("open", error);
        }

        var buffer = new byte[4096];
        var line = new MemoryStream();
        try
        {
            int count;
            while ((count = source.Read(buffer, 0, buffer.Length)) > 0)
            {
                for (var index = 0; index < count; index++)
                {
                    if (buffer[index] == (byte)'\n')
                    {
                        Emit(line.ToArray(), ref output, strict);
                        line.SetLength(0);
                    }
                    else
                    {
                        line.WriteByte(buffer[index]);
                    }
                }
            }
            if (line.Length > 0)
            {
                Emit(line.ToArray(), ref output, strict);
            }
        }
        catch (IOException) { }
        catch (ObjectDisposedException) { }
        catch (Exception error)
        {
            RecordLogError("read", error);
        }
        finally
        {
            if (output != null)
            {
                try
                {
                    output.Dispose();
                }
                catch (Exception error)
                {
                    RecordLogError("close", error);
                }
            }
            line.Dispose();
        }
    }

    private void RecordLogError(string operation, Exception error)
    {
        if (LogError == null)
        {
            LogError = operation + " failed: " + error.GetType().Name + ": " + error.Message;
        }
    }

    private void Emit(byte[] raw, ref FileStream output, Encoding strict)
    {
        var length = raw.Length;
        if (length > 0 && raw[length - 1] == (byte)'\r') length--;
        var invalid = false;
        try
        {
            strict.GetString(raw, 0, length);
        }
        catch (DecoderFallbackException)
        {
            invalid = true;
        }
        var handshake = length >= ReadyPrefix.Length;
        if (handshake)
        {
            for (var index = 0; index < ReadyPrefix.Length; index++)
            {
                if (raw[index] != ReadyPrefix[index]) { handshake = false; break; }
            }
        }
        var text = handshake
            ? "LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>"
            : Encoding.UTF8.GetString(raw, 0, length);
        text = TokenPattern.Replace(text, "${1}<redacted>");
        if (invalid) InvalidUtf8Lines++;
        if (output == null) return;

        try
        {
            var bytes = Encoding.UTF8.GetBytes(text + "\n");
            output.Write(bytes, 0, bytes.Length);
            output.Flush();
        }
        catch (Exception error)
        {
            RecordLogError("write", error);
            try
            {
                output.Dispose();
            }
            catch (Exception disposeError)
            {
                RecordLogError("close", disposeError);
            }
            output = null;
        }
    }
}
'@

$success = $false
$extract = Join-Path $WorkDir 'extract'
$logs = Join-Path $WorkDir 'logs'
$studyHome = Join-Path $WorkDir 'home\Learner Studio'
$readyFile = Join-Path $WorkDir 'ready.json'
$proc = $null
$stdoutDrain = $null
$stderrDrain = $null
$payload = $null

try {
    if (Test-Path -LiteralPath $WorkDir) {
        Remove-Item -LiteralPath $WorkDir -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $extract, $logs | Out-Null

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path -LiteralPath $PortableZip).Path, $extract)

    $app = Join-Path $extract 'Learner Studio'
    $runtime = Join-Path $app 'runtime'
    $venvPython = Join-Path $runtime 'venv\Scripts\python.exe'
    $venvNode = Join-Path $runtime 'venv\Scripts\node.exe'
    $pyvenv = Join-Path $runtime 'venv\pyvenv.cfg'
    $required = @(
        (Join-Path $app 'learner-studio.exe'),
        (Join-Path $runtime 'runtime.json'),
        (Join-Path $runtime 'python\python.exe'),
        $venvPython,
        $venvNode,
        (Join-Path $runtime 'node\node.exe'),
        (Join-Path $runtime 'node\LICENSE'),
        $pyvenv
    )
    foreach ($path in $required) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Portable layout is missing $path"
        }
    }

    $manifest = Get-Content -LiteralPath (Join-Path $runtime 'runtime.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($manifest.platform -ne 'windows-x64') {
        throw "Runtime manifest platform is $($manifest.platform), expected windows-x64"
    }

    $codePage = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage').ACP
    Write-Host "System ANSI code page: $codePage"
    if ($codePage -eq '65001') {
        throw 'Runner ANSI code page is UTF-8; this smoke must exercise the legacy non-UTF-8 path.'
    }

    $configLines = [System.IO.File]::ReadAllLines($pyvenv)
    if (-not ($configLines -contains 'home = ..\python')) {
        throw 'Packaged pyvenv.cfg does not carry the relative home expected before shell repair.'
    }
    $repaired = @("home = $(Join-Path $runtime 'python')") + @($configLines | Where-Object { -not ($_.StartsWith('home =') -or $_.StartsWith('home=')) })
    [System.IO.File]::WriteAllText($pyvenv, (($repaired | ForEach-Object { "$_`n" }) -join ''), [System.Text.UTF8Encoding]::new($false))

    $cliVersion = (& $venvPython -m deeptutor_cli.main --version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $cliVersion -ne "learner-studio $($manifest.app_version)") {
        throw "Packaged CLI version check failed: exit=$LASTEXITCODE output=$cliVersion"
    }
    $nodeVersion = (& $venvNode --version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -ne "v$($manifest.node)") {
        throw "Packaged node version check failed: exit=$LASTEXITCODE output=$nodeVersion expected=v$($manifest.node)"
    }

    if (-not ('ShellPipeDrain' -as [type])) {
        Add-Type -TypeDefinition $pipeDrainSource
    }

    $shellLog = Join-Path $logs 'desktop-shell.log'
    $stdoutLog = Join-Path $logs 'desktop-sidecar.stdout.log'
    $stderrLog = Join-Path $logs 'desktop-sidecar.stderr.log'
    [System.IO.File]::WriteAllText($shellLog, "starting desktop-shell-equivalent smoke`npython=$venvPython`nnode=$venvNode`nhome=$studyHome`n", [System.Text.Encoding]::UTF8)

    $psi = [System.Diagnostics.ProcessStartInfo]::new($venvPython)
    foreach ($argument in @('-m', 'deeptutor_cli.main', 'start', '--home', $studyHome, '--desktop', '--no-browser', '--ready-file', $readyFile)) {
        $psi.ArgumentList.Add($argument)
    }
    $psi.WorkingDirectory = $runtime
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    foreach ($name in @('PYTHONUTF8', 'PYTHONIOENCODING', 'PYTHONHOME', 'PYTHONPATH', 'LEARNER_STUDIO_REPO', 'LEARNER_STUDIO_PYTHON', 'LEARNER_STUDIO_HOME', 'DEEPTUTOR_HOME', 'BACKEND_PORT', 'FRONTEND_PORT', 'PORT')) {
        [void]$psi.Environment.Remove($name)
    }
    $psi.Environment['PYTHONUNBUFFERED'] = '1'
    $psi.Environment['PYTHONDONTWRITEBYTECODE'] = '1'
    $psi.Environment['PYTHONIOENCODING'] = 'utf-8:replace'
    $psi.Environment['DEEPTUTOR_HOME'] = $studyHome

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = [System.Diagnostics.Process]::Start($psi)
    $stdoutDrain = [ShellPipeDrain]::new($proc.StandardOutput.BaseStream, $stdoutLog)
    $stderrDrain = [ShellPipeDrain]::new($proc.StandardError.BaseStream, $stderrLog)

    while ($clock.Elapsed.TotalSeconds -lt 180) {
        if ($proc.HasExited) {
            throw "Runtime exited with code $($proc.ExitCode) before becoming ready"
        }
        if ((Test-Path -LiteralPath $readyFile -PathType Leaf) -and (Get-Item -LiteralPath $readyFile).Length -gt 0) {
            try {
                $candidate = Get-Content -LiteralPath $readyFile -Raw -Encoding utf8 | ConvertFrom-Json
            } catch {
                $candidate = $null
            }
            if ($candidate) {
                $health = $null
                try {
                    $health = Invoke-WebRequest -Uri ($candidate.backend_url.TrimEnd('/') + '/health') -TimeoutSec 2 -NoProxy
                } catch {
                    $health = $null
                }
                if ($health -and $health.StatusCode -eq 200) {
                    $payload = $candidate
                    break
                }
            }
        }
        Start-Sleep -Milliseconds 150
    }
    if (-not $payload) {
        throw 'Runtime did not become ready within 180 seconds'
    }
    Write-Host "Ready after $([math]::Round($clock.Elapsed.TotalSeconds, 1)) seconds"

    foreach ($field in @('url', 'bootstrap_url', 'backend_url')) {
        $uri = [System.Uri]$payload.$field
        if ($uri.Scheme -ne 'http' -or -not $uri.IsLoopback) {
            throw "ready.$field is not loopback http"
        }
    }
    $bootstrap = [System.Uri]$payload.bootstrap_url
    if ($bootstrap.AbsolutePath -ne '/api/auth/local-bootstrap' -or $bootstrap.Query -notmatch '(^|[?&])token=[^&]+') {
        throw 'ready.bootstrap_url does not match the desktop bootstrap contract'
    }
    if (([System.Uri]$payload.url).Port -ne $payload.frontend_port -or ([System.Uri]$payload.backend_url).Port -ne $payload.backend_port) {
        throw 'ready payload URL ports do not match its numeric ports'
    }
    if ($payload.launcher_pid -le 0 -or $payload.pids.backend -le 0 -or $payload.pids.frontend -le 0) {
        throw 'ready payload contains invalid process ids'
    }
    if ([System.IO.Path]::GetFullPath($payload.home) -ne [System.IO.Path]::GetFullPath($studyHome)) {
        throw "ready home mismatch: $($payload.home)"
    }

    $healthBody = (Invoke-WebRequest -Uri ($payload.backend_url.TrimEnd('/') + '/health') -TimeoutSec 5 -NoProxy).Content | ConvertFrom-Json
    if ($healthBody.status -ne 'ready') {
        throw "/health returned status $($healthBody.status), expected ready"
    }
    $frontend = Invoke-WebRequest -Uri $payload.url -TimeoutSec 10 -NoProxy -SkipHttpErrorCheck
    if ($frontend.StatusCode -lt 200 -or $frontend.StatusCode -ge 400) {
        throw "Frontend returned HTTP $($frontend.StatusCode)"
    }
    $frontendProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($payload.pids.frontend)"
    $frontendImage = '<unknown>'
    if ($frontendProcess) {
        if ($frontendProcess.ExecutablePath) {
            $frontendImage = $frontendProcess.ExecutablePath
        }
    }
    if (-not $frontendProcess) {
        throw "Frontend is not the packaged node binary: $frontendImage"
    }
    if (-not $frontendProcess.ExecutablePath) {
        throw "Frontend is not the packaged node binary: $frontendImage"
    }
    if ([System.IO.Path]::GetFullPath($frontendProcess.ExecutablePath) -ne [System.IO.Path]::GetFullPath($venvNode)) {
        throw "Frontend is not the packaged node binary: $frontendImage"
    }

    $stopClock = [System.Diagnostics.Stopwatch]::StartNew()
    $proc.StandardInput.Close()
    if (-not $proc.WaitForExit(30000)) {
        throw 'Runtime did not exit within 30 seconds after stdin EOF'
    }
    Write-Host "Runtime exited with code $($proc.ExitCode) after $([math]::Round($stopClock.Elapsed.TotalSeconds, 1)) seconds"
    if ($proc.ExitCode -ne 0) {
        throw "Runtime exit code was $($proc.ExitCode), expected 0"
    }
    [void]$stdoutDrain.Worker.Join(10000)
    [void]$stderrDrain.Worker.Join(10000)
    [System.IO.File]::AppendAllText($shellLog, "sidecar stopped`n", [System.Text.Encoding]::UTF8)

    if ($stdoutDrain.LogError) {
        throw "Stdout log drain failed: $($stdoutDrain.LogError)"
    }
    if ($stderrDrain.LogError) {
        throw "Stderr log drain failed: $($stderrDrain.LogError)"
    }
    if ($stdoutDrain.InvalidUtf8Lines -ne 0 -or $stderrDrain.InvalidUtf8Lines -ne 0) {
        throw "Sidecar emitted invalid UTF-8 despite PYTHONIOENCODING=utf-8:replace (stdout=$($stdoutDrain.InvalidUtf8Lines), stderr=$($stderrDrain.InvalidUtf8Lines))"
    }
    $stdoutText = [System.IO.File]::ReadAllText($stdoutLog, [System.Text.Encoding]::UTF8)
    if ($stdoutText -notmatch 'LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>') {
        throw 'Redacted desktop handshake line is missing from the drained stdout log'
    }
    $combinedLogs = $stdoutText + "`n" + [System.IO.File]::ReadAllText($stderrLog, [System.Text.Encoding]::UTF8)
    foreach ($pattern in @('UnicodeDecodeError', 'UnicodeEncodeError', 'BrokenPipeError', 'OSError: \[Errno 22\]')) {
        if ($combinedLogs -match $pattern) {
            throw "Drained logs contain decoding or broken-pipe failure pattern: $pattern"
        }
    }
    foreach ($port in @($payload.backend_port, $payload.frontend_port)) {
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
            throw "Port $port is still listening after shutdown"
        }
    }
    foreach ($processId in @($payload.launcher_pid, $payload.pids.backend, $payload.pids.frontend)) {
        if (Get-Process -Id $processId -ErrorAction SilentlyContinue) {
            throw "Process $processId survived shutdown"
        }
    }
    $prefix = Get-PathBoundaryPrefix -Root $extract
    $survivors = @(Get-CimInstance Win32_Process | Where-Object {
        try {
            $_.ExecutablePath -and [System.IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
        } catch {
            $false
        }
    })
    if ($survivors.Count -gt 0) {
        throw "Packaged processes survived shutdown: $(($survivors | ForEach-Object { "$($_.ProcessId) $($_.ExecutablePath)" }) -join '; ')"
    }
    if (Test-Path -LiteralPath (Join-Path $studyHome 'data\user\launcher.pid') -PathType Leaf) {
        throw 'launcher.pid was left behind after graceful shutdown'
    }

    Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Packaged desktop first-start smoke passed.'
    $success = $true
} catch {
    if ($null -ne $proc) {
        try {
            if (-not $proc.HasExited) {
                & taskkill /PID $proc.Id /T /F *> $null
            }
        } catch {
            Write-Host "could not stop launcher process before diagnostics: $($_.Exception.Message)"
        }
    }
    try {
        Stop-RuntimeProcesses -Root $extract
    } catch {
        Write-Host "could not sweep packaged processes before diagnostics: $($_.Exception.Message)"
    }
    if ($null -ne $stdoutDrain) {
        try { [void]$stdoutDrain.Worker.Join(5000) } catch { }
    }
    if ($null -ne $stderrDrain) {
        try { [void]$stderrDrain.Worker.Join(5000) } catch { }
    }
    Write-RedactedTail -Path (Join-Path $logs 'desktop-shell.log')
    Write-RedactedTail -Path (Join-Path $logs 'desktop-sidecar.stdout.log')
    Write-RedactedTail -Path (Join-Path $logs 'desktop-sidecar.stderr.log')
    throw
} finally {
    if ($null -ne $proc) {
        try {
            if (-not $proc.HasExited) {
                & taskkill /PID $proc.Id /T /F *> $null
            }
        } catch { }
    }
    try { Stop-RuntimeProcesses -Root $extract } catch { }
    Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue
    if ($success) {
        Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
    } else {
        Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath (Join-Path $WorkDir 'home') -Recurse -Force -ErrorAction SilentlyContinue
    }
}
