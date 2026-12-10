# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PortableZip,
    [string]$WorkDir = '',
    [string]$EvidenceDir = '',
    [string]$Channel = 'msedge'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') {
    throw 'This packaged browser E2E smoke must run on Windows.'
}
if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    $runnerTemp = [System.Environment]::GetEnvironmentVariable('RUNNER_TEMP')
    $tempRoot = if ([string]::IsNullOrWhiteSpace($runnerTemp)) {
        [System.IO.Path]::GetTempPath()
    } else {
        $runnerTemp
    }
    $WorkDir = Join-Path $tempRoot 'desktop-packaged-e2e'
}
if ([string]::IsNullOrWhiteSpace($EvidenceDir)) {
    $runnerTemp = [System.Environment]::GetEnvironmentVariable('RUNNER_TEMP')
    $tempRoot = if ([string]::IsNullOrWhiteSpace($runnerTemp)) {
        [System.IO.Path]::GetTempPath()
    } else {
        $runnerTemp
    }
    $EvidenceDir = Join-Path $tempRoot 'desktop-packaged-e2e-evidence'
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


function Protect-SecretText {
    param([string]$Text, [string]$Token = '')
    if ($null -eq $Text) {
        return ''
    }
    $redacted = $Text
    if (-not [string]::IsNullOrWhiteSpace($Token)) {
        $redacted = $redacted.Replace($Token, '<redacted-token>')
    }
    $redacted = [regex]::Replace($redacted, 'LEARNER_STUDIO_DESKTOP_READY\s+\{[^\r\n]*\}', 'LEARNER_STUDIO_DESKTOP_READY <redacted>')
    $redacted = [regex]::Replace($redacted, '(?i)(token=)(?:''[^''\r\n]*''?|"[^"\r\n]*"?|[^&\s"'']+)', '$1<redacted>')
    return $redacted
}

function Get-UrlQueryValue {
    param([System.Uri]$Uri, [string]$Name)
    foreach ($part in $Uri.Query.TrimStart('?') -split '&') {
        $equals = $part.IndexOf('=')
        if ($equals -gt 0 -and $part.Substring(0, $equals) -eq $Name) {
            return [System.Uri]::UnescapeDataString($part.Substring($equals + 1))
        }
    }
    return ''
}

function Write-TestMaterials {
    param([string]$Directory)
    New-Item -ItemType Directory -Force -Path $Directory | Out-Null
    # Valid one-page PDF with an extractable Helvetica text layer. The Chinese
    # path and filename exercise the legacy encoding boundary; the text marker
    # stays ASCII so the assertion does not depend on a PDF font CMap. Build the
    # xref table here instead of embedding a base64 fixture in source control.
    $pdfText = 'Learner Studio smoke PDF page one has readable text.'
    $pdfContent = "BT /F1 16 Tf 72 720 Td ($pdfText) Tj ET`n"
    $pdfBytes = [System.Collections.Generic.List[byte]]::new()
    $addAscii = {
        param([string]$Text)
        $pdfBytes.AddRange([System.Text.Encoding]::ASCII.GetBytes($Text))
    }
    & $addAscii "%PDF-1.4`n"
    $streamObject = '<< /Length ' + $pdfContent.Length + " >>`nstream`n" + $pdfContent + 'endstream'
    $pdfObjects = @(
        '<< /Type /Catalog /Pages 2 0 R >>'
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>'
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>'
        $streamObject
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'
    )
    if ($pdfObjects.Count -ne 5) {
        throw 'Test PDF object count changed; expected exactly 5 objects.'
    }
    $pdfOffsets = @()
    for ($index = 0; $index -lt $pdfObjects.Count; $index++) {
        $pdfOffsets += $pdfBytes.Count
        & $addAscii "$($index + 1) 0 obj`n$($pdfObjects[$index])`nendobj`n"
    }
    $xrefOffset = $pdfBytes.Count
    & $addAscii "xref`n0 $($pdfObjects.Count + 1)`n"
    & $addAscii "0000000000 65535 f `n"
    foreach ($offset in $pdfOffsets) {
        & $addAscii (('{0:D10} 00000 n ' -f $offset) + "`n")
    }
    & $addAscii "trailer`n<< /Size $($pdfObjects.Count + 1) /Root 1 0 R >>`nstartxref`n$xrefOffset`n%%EOF`n"
    [System.IO.File]::WriteAllBytes((Join-Path $Directory '现场 读取.pdf'), $pdfBytes.ToArray())
    $markdown = (@(
        '# Windows 打包冒烟课件笔记',
        '',
        '这是一份用于真实读取验证的课程笔记。MARKDOWN_SMOKE_MARKER 必须保持可读。',
        '',
        '- 中文空格路径可以保存原件。',
        '- 断网与刷新后仍应回读同一份资料。'
    ) -join "`n") + "`n"
    [System.IO.File]::WriteAllText((Join-Path $Directory '课程 笔记.md'), $markdown, [System.Text.UTF8Encoding]::new($false))
}

function Test-EvidenceRedaction {
    param([string]$Directory, [string]$Token = '')
    $findings = @()
    if (-not (Test-Path -LiteralPath $Directory -PathType Container)) {
        return @('evidence directory is missing')
    }
    $textExtensions = @('.log', '.json', '.txt')
    $files = @(Get-ChildItem -LiteralPath $Directory -File -Recurse -ErrorAction SilentlyContinue | Where-Object {
        $textExtensions -contains $_.Extension.ToLowerInvariant()
    })
    foreach ($file in $files) {
        $text = [System.IO.File]::ReadAllText($file.FullName, [System.Text.Encoding]::UTF8)
        if (-not [string]::IsNullOrWhiteSpace($Token) -and $text.Contains($Token)) {
            $findings += "$($file.FullName): exact bootstrap token"
        }
        foreach ($match in [regex]::Matches($text, '(?i)token=([^&\s"'']+)')) {
            $value = $match.Groups[1].Value
            if ($value -notmatch '^(?:<redacted>|<redacted-token>|%3Credacted%3E|%3Credacted-token%3E)') {
                $findings += "$($file.FullName): unredacted token query"
            }
        }
    }
    return $findings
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
$studyHome = Join-Path $WorkDir '学习 测试\Learner Studio'
$materialsDir = Join-Path $WorkDir '学习 资料'
$readyFile = Join-Path $WorkDir 'ready.json'
$proc = $null
$stdoutDrain = $null
$stderrDrain = $null
$payload = $null
$bootstrapToken = ''
$e2eErrorMessage = $null
$hadPrimaryFailure = $false

try {
    $workPrefix = Get-PathBoundaryPrefix -Root $WorkDir
    if ([System.IO.Path]::GetFullPath($EvidenceDir).StartsWith($workPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'EvidenceDir must be outside WorkDir so cleanup can never delete browser evidence.'
    }
    if (Test-Path -LiteralPath $WorkDir) {
        Remove-Item -LiteralPath $WorkDir -Recurse -Force
    }
    if (Test-Path -LiteralPath $EvidenceDir) {
        Remove-Item -LiteralPath $EvidenceDir -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $extract, $logs, $EvidenceDir, $materialsDir | Out-Null
    Write-TestMaterials -Directory $materialsDir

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

    $pdfPath = Join-Path $materialsDir '现场 读取.pdf'
    $pdfSelfCheck = @'
import sys
import fitz

path = sys.argv[1]
doc = fitz.open(path)
try:
    if len(doc) != 1:
        raise RuntimeError(f"expected one page, got {len(doc)}")
    text = doc[0].get_text()
    if 'Learner Studio smoke PDF page one has readable text.' not in text:
        raise RuntimeError('expected smoke text is missing')
finally:
    doc.close()
'@
    $pdfSelfCheckOutput = $pdfSelfCheck | & $venvPython - $pdfPath 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        if (-not [string]::IsNullOrWhiteSpace($pdfSelfCheckOutput)) {
            Write-Host $pdfSelfCheckOutput
        }
        throw 'Generated smoke PDF failed PyMuPDF self-check'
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
    $bootstrapToken = Get-UrlQueryValue -Uri $bootstrap -Name 'token'
    if ($bootstrapToken.Length -lt 32) {
        throw 'ready.bootstrap_url carries no usable bootstrap token'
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


    $repoRoot = Split-Path -Parent $PSScriptRoot
    $e2eScript = Join-Path $PSScriptRoot 'smoke_windows_packaged_e2e.mjs'
    $webNodeModules = Join-Path $repoRoot 'web\node_modules'
    if (-not (Test-Path -LiteralPath $e2eScript -PathType Leaf)) {
        throw "Packaged browser E2E script is missing: $e2eScript"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $webNodeModules '@playwright\test\package.json') -PathType Leaf)) {
        throw 'web/node_modules/@playwright/test is missing; run the locked frontend dependency installation before this smoke.'
    }
    $nodeCommand = @(Get-Command node -CommandType Application -ErrorAction SilentlyContinue) | Select-Object -First 1
    $nodeExe = if ($nodeCommand) { $nodeCommand.Source } else { $venvNode }
    # Authentication reaches Node only through the transient ready file. Keep
    # URLs and tokens out of the process command line; non-secret directories
    # travel in the child process environment instead.
    $nodeArguments = @($e2eScript, '--ready-file', $readyFile)

    $hadNodePath = Test-Path Env:NODE_PATH
    $previousNodePath = if ($hadNodePath) { $env:NODE_PATH } else { '' }
    $e2eEnvironmentNames = @(
        'LEARNER_STUDIO_E2E_EVIDENCE_DIR',
        'LEARNER_STUDIO_E2E_MATERIALS_DIR',
        'LEARNER_STUDIO_E2E_CHANNEL'
    )
    $e2eEnvironmentBackup = @{}
    foreach ($name in $e2eEnvironmentNames) {
        $present = Test-Path "Env:$name"
        $e2eEnvironmentBackup[$name] = @{
            Present = $present
            Value = if ($present) { [System.Environment]::GetEnvironmentVariable($name, 'Process') } else { '' }
        }
    }
    $previousNativePreference = Get-Variable -Name PSNativeCommandUseErrorActionPreference -ValueOnly -ErrorAction SilentlyContinue
    $e2eExitCode = 1
    $e2eRawOutput = @()
    try {
        $PSNativeCommandUseErrorActionPreference = $false
        $env:NODE_PATH = if ($previousNodePath) {
            $webNodeModules + [System.IO.Path]::PathSeparator + $previousNodePath
        } else {
            $webNodeModules
        }
        $env:LEARNER_STUDIO_E2E_EVIDENCE_DIR = $EvidenceDir
        $env:LEARNER_STUDIO_E2E_MATERIALS_DIR = $materialsDir
        $env:LEARNER_STUDIO_E2E_CHANNEL = $Channel
        $e2eRawOutput = @(& $nodeExe @nodeArguments 2>&1)
        $e2eExitCode = $LASTEXITCODE
    } catch {
        $e2eRawOutput = @($_)
        $e2eExitCode = 1
    } finally {
        $PSNativeCommandUseErrorActionPreference = $previousNativePreference
        if ($hadNodePath) {
            $env:NODE_PATH = $previousNodePath
        } else {
            Remove-Item Env:NODE_PATH -ErrorAction SilentlyContinue
        }
        foreach ($name in $e2eEnvironmentNames) {
            if ($e2eEnvironmentBackup[$name].Present) {
                [System.Environment]::SetEnvironmentVariable($name, $e2eEnvironmentBackup[$name].Value, 'Process')
            } else {
                [System.Environment]::SetEnvironmentVariable($name, $null, 'Process')
            }
        }
    }
    $e2eOutputText = (($e2eRawOutput | ForEach-Object {
        if ($_ -is [System.Management.Automation.ErrorRecord]) {
            $_.Exception.Message
        } else {
            [string]$_
        }
    }) -join "`n")
    $e2eOutputText = Protect-SecretText -Text $e2eOutputText -Token $bootstrapToken
    $e2eOutputPath = Join-Path $EvidenceDir 'packaged-e2e-output.log'
    [System.IO.File]::WriteAllText($e2eOutputPath, $e2eOutputText + "`n", [System.Text.UTF8Encoding]::new($false))
    if ($e2eOutputText.Trim()) {
        Write-Host $e2eOutputText
    }
    if ($e2eExitCode -ne 0) {
        $e2eErrorMessage = "Packaged browser E2E exited with code $e2eExitCode"
    } else {
        $requiredEvidence = @(
            'e2e-summary.json',
            '01-workspace.png',
            '02-upload-zh-path.png',
            '03-original-preview.png',
            '04-task-date.png',
            '05-offline-recovery.png'
        )
        foreach ($name in $requiredEvidence) {
            $evidenceFile = Join-Path $EvidenceDir $name
            if (-not (Test-Path -LiteralPath $evidenceFile -PathType Leaf) -or (Get-Item -LiteralPath $evidenceFile).Length -le 0) {
                $e2eErrorMessage = "Packaged browser E2E evidence is missing or empty: $name"
            }
        }
        if (-not $e2eErrorMessage) {
            try {
                $e2eSummary = Get-Content -LiteralPath (Join-Path $EvidenceDir 'e2e-summary.json') -Raw -Encoding utf8 | ConvertFrom-Json
                $passedSteps = @($e2eSummary.steps | Where-Object { $_.status -eq 'passed' })
                if (-not $e2eSummary.ok -or $passedSteps.Count -ne 5 -or @($e2eSummary.errors).Count -ne 0) {
                    $e2eErrorMessage = 'Packaged browser E2E summary does not record five clean passed steps'
                }
            } catch {
                $e2eErrorMessage = "Packaged browser E2E summary is unreadable: $($_.Exception.Message)"
            }
        }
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

    if ($e2eErrorMessage) {
        throw $e2eErrorMessage
    }

    Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Packaged browser E2E smoke passed.'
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
    Write-RedactedTail -Path (Join-Path $EvidenceDir 'packaged-e2e-output.log')
    Write-RedactedTail -Path (Join-Path $EvidenceDir 'e2e-summary.json')
    $hadPrimaryFailure = $true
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
    $evidenceError = $null
    try {
        New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
        if (Test-Path -LiteralPath $logs -PathType Container) {
            foreach ($logFile in @(Get-ChildItem -LiteralPath $logs -File -ErrorAction SilentlyContinue)) {
                Copy-Item -LiteralPath $logFile.FullName -Destination (Join-Path $EvidenceDir $logFile.Name) -Force
            }
        }
        $redactionFindings = @(Test-EvidenceRedaction -Directory $EvidenceDir -Token $bootstrapToken)
        if ($redactionFindings.Count -gt 0) {
            throw "Evidence redaction scan found $($redactionFindings.Count) leak(s): $($redactionFindings -join '; ')"
        }
    } catch {
        $evidenceError = $_
    }
    if ($null -ne $evidenceError) {
        $message = Protect-SecretText -Text "Evidence collection or redaction failed: $($evidenceError.Exception.Message)" -Token $bootstrapToken
        Write-Host $message
        if (-not $hadPrimaryFailure) {
            throw $message
        }
    }
    Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $WorkDir '学习 测试') -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $materialsDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $logs -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
}
