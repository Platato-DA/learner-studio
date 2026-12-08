# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
#requires -Version 5.1
[CmdletBinding()]
param(
  [string]$RuntimeDir = "",
  [string]$OutputDir = "",
  [string]$VersionLabel = "",
  [string]$TauriVersion = "",
  [string]$UpdaterPubkey = "",
  [string[]]$UpdaterEndpoints = @(),
  [string]$ReleasesUrl = "",
  [switch]$RebuildRuntime
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Fail([string]$Message) {
  throw $Message
}

function Require-Command([string]$Name) {
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
    Fail "required command not found: $Name"
  }
}

function Write-Sha256Sidecar([string]$Path) {
  $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
  $name = Split-Path -Leaf $Path
  [System.IO.File]::WriteAllText("$Path.sha256", "$hash  $name`n", [System.Text.UTF8Encoding]::new($false))
}

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ([string]::IsNullOrWhiteSpace($VersionLabel)) { $VersionLabel = '0.9.0b1' }
if ([string]::IsNullOrWhiteSpace($TauriVersion)) { $TauriVersion = '0.9.0-beta.1' }
if (-not [string]::IsNullOrWhiteSpace($UpdaterPubkey) -and $UpdaterEndpoints.Count -eq 0) {
  Fail '--updater-pubkey requires at least one updater endpoint'
}
if ([string]::IsNullOrWhiteSpace($UpdaterPubkey) -and $UpdaterEndpoints.Count -gt 0) {
  Fail 'updater endpoints require --updater-pubkey'
}
foreach ($Endpoint in $UpdaterEndpoints) {
  if (([System.Uri]$Endpoint).Scheme -ne 'https') { Fail "updater endpoint must use https: $Endpoint" }
}
if (-not [string]::IsNullOrWhiteSpace($ReleasesUrl) -and ([System.Uri]$ReleasesUrl).Scheme -ne 'https') {
  Fail 'releases URL must use https'
}
if ([string]::IsNullOrWhiteSpace($RuntimeDir)) { $RuntimeDir = Join-Path $Root 'dist/runtime/windows-x64' }
if ([string]::IsNullOrWhiteSpace($OutputDir)) { $OutputDir = Join-Path $Root 'dist/desktop/windows-x64' }
$RuntimeDir = [System.IO.Path]::GetFullPath($RuntimeDir)
$OutputDir = [System.IO.Path]::GetFullPath($OutputDir)

if ($env:OS -ne 'Windows_NT') { Fail 'Windows packaging must run on Windows' }
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne [System.Runtime.InteropServices.Architecture]::X64) {
  Fail 'windows-x64 packaging requires an x64 Windows host'
}
Require-Command python
Require-Command cargo
& cargo tauri --version *> $null
if ($LASTEXITCODE -ne 0) { Fail 'cargo-tauri is required (cargo install tauri-cli --locked)' }

if ($RebuildRuntime -or -not (Test-Path (Join-Path $RuntimeDir 'runtime.json'))) {
  if (Test-Path $RuntimeDir) { Remove-Item -LiteralPath $RuntimeDir -Recurse -Force }
  & python (Join-Path $Root 'scripts/build_desktop_runtime.py') --platform windows-x64 --output $RuntimeDir
  if ($LASTEXITCODE -ne 0) { Fail 'offline runtime build failed' }
}

$ManifestPath = Join-Path $RuntimeDir 'runtime.json'
if (-not (Test-Path $ManifestPath)) { Fail "missing runtime manifest: $ManifestPath" }
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
if ($Manifest.platform -ne 'windows-x64') { Fail 'runtime manifest is not for windows-x64' }
if ($Manifest.app_version -ne $VersionLabel) { Fail "runtime version $($Manifest.app_version) does not match $VersionLabel" }
foreach ($Relative in @('python/python.exe', 'venv/Scripts/python.exe', 'venv/Scripts/node.exe', 'node/node.exe', 'node/LICENSE')) {
  if (-not (Test-Path (Join-Path $RuntimeDir ($Relative -replace '/', [System.IO.Path]::DirectorySeparatorChar)))) {
    Fail "runtime is incomplete: missing $Relative"
  }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$Scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('learner-studio-windows-package-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $Scratch | Out-Null
try {
  $MergeConfig = Join-Path $Scratch 'tauri-merge.json'
  $MergePayload = @{
    version = $TauriVersion
    bundle = @{
      resources = @{
        $RuntimeDir = 'runtime'
      }
    }
  }
  $UpdaterConfig = @{}
  if ($UpdaterEndpoints.Count -gt 0) {
    $UpdaterConfig['endpoints'] = $UpdaterEndpoints
    $UpdaterConfig['pubkey'] = $UpdaterPubkey
    $UpdaterConfig['requireSignedVersion'] = $true
  }
  if (-not [string]::IsNullOrWhiteSpace($ReleasesUrl)) {
    $UpdaterConfig['releasesUrl'] = $ReleasesUrl
  }
  if ($UpdaterConfig.Count -gt 0) {
    $MergePayload['plugins'] = @{ updater = $UpdaterConfig }
  }
  [System.IO.File]::WriteAllText($MergeConfig, ($MergePayload | ConvertTo-Json -Depth 4 -Compress), [System.Text.UTF8Encoding]::new($false))

  $CargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' }
  $RustupHome = if ($env:RUSTUP_HOME) { $env:RUSTUP_HOME } else { Join-Path $env:USERPROFILE '.rustup' }
  $RemapFlags = @(
    "--remap-path-prefix=$Root=/learner-studio",
    "--remap-path-prefix=$env:USERPROFILE=/builder",
    "--remap-path-prefix=$CargoHome=/cargo",
    "--remap-path-prefix=$RustupHome=/rustup",
    "--remap-path-prefix=$env:TEMP=/tmp"
  ) -join ' '
  $env:RUSTFLAGS = (($env:RUSTFLAGS, $RemapFlags) | Where-Object { $_ }) -join ' '

  Push-Location (Join-Path $Root 'apps/desktop/src-tauri')
  try {
    & cargo tauri build --target x86_64-pc-windows-msvc --bundles nsis --ci --config $MergeConfig
    if ($LASTEXITCODE -ne 0) { Fail 'cargo tauri build failed' }
  } finally {
    Pop-Location
  }

  $BundleDir = Join-Path $Root 'apps/desktop/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis'
  $Nsis = Get-ChildItem -LiteralPath $BundleDir -Filter '*x64-setup.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $Nsis) { Fail "Tauri did not produce an x64 NSIS installer in $BundleDir" }
  $Exe = Join-Path $Root 'apps/desktop/src-tauri/target/x86_64-pc-windows-msvc/release/learner-studio.exe'
  if (-not (Test-Path $Exe)) { Fail "Tauri did not produce $Exe" }

  $InstallerOut = Join-Path $OutputDir "Learner-Studio-$VersionLabel-windows-x64-setup.exe"
  Copy-Item -LiteralPath $Nsis.FullName -Destination $InstallerOut -Force

  $PortableRoot = Join-Path $Scratch 'portable/Learner Studio'
  New-Item -ItemType Directory -Force -Path $PortableRoot | Out-Null
  Copy-Item -LiteralPath $Exe -Destination (Join-Path $PortableRoot 'learner-studio.exe')
  Copy-Item -LiteralPath $RuntimeDir -Destination (Join-Path $PortableRoot 'runtime') -Recurse
  $ZipOut = Join-Path $OutputDir "Learner-Studio-$VersionLabel-windows-x64-portable.zip"
  if (Test-Path $ZipOut) { Remove-Item -LiteralPath $ZipOut -Force }

  $UserName = Split-Path -Leaf $env:USERPROFILE
  $UserProfileForward = $env:USERPROFILE.Replace('\', '/')
  $RootForward = $Root.Replace('\', '/')
  $ScratchForward = $Scratch.Replace('\', '/')
  $Tokens = @(
    $env:USERPROFILE,
    $UserProfileForward,
    "Users/$UserName",
    "Users\$UserName",
    $Root,
    $RootForward,
    $Scratch,
    $ScratchForward,
    'file:///private/',
    'file:///var/folders/',
    'file:///tmp/',
    'file:///C:'
  ) | Where-Object { $_ }
  $TempTrimmed = if ($env:TEMP) { $env:TEMP.TrimEnd('\', '/') } else { '' }
  $GenericTempDirs = @('', 'C:', 'C:\', 'C:/', 'C:\Windows\Temp', 'C:/Windows/Temp', '/tmp', '/private/tmp', '/var/tmp')
  if ($GenericTempDirs -notcontains $TempTrimmed) {
    $Tokens += $env:TEMP
    $Tokens += $env:TEMP.Replace('\', '/')
  }
  $Hits = New-Object System.Collections.Generic.List[string]
  foreach ($ScanRoot in @($PortableRoot, $Exe)) {
    foreach ($File in Get-ChildItem -LiteralPath $ScanRoot -Recurse -File -ErrorAction SilentlyContinue) {
      $Normalized = $File.FullName.Replace('\', '/')
      $Marker = '/site-packages/'
      $MarkerIndex = $Normalized.IndexOf($Marker)
      $SkipThirdPartyNative = $false
      if ($MarkerIndex -ge 0) {
        $Relative = $Normalized.Substring($MarkerIndex + $Marker.Length)
        $TopLevel = ($Relative -split '/')[0]
        $IsOwnedPackage = $TopLevel.StartsWith('deeptutor') -or $TopLevel.StartsWith('learner_studio')
        if (-not $IsOwnedPackage) {
          $IsSbom = $Relative -match '\.dist-info/sboms/'
          $IsNative = @('.so', '.pyd', '.dll') -contains $File.Extension.ToLowerInvariant()
          $SkipThirdPartyNative = $IsSbom -or $IsNative
        }
      }
      if ($SkipThirdPartyNative) { continue }
      $Bytes = [System.IO.File]::ReadAllBytes($File.FullName)
      $Text = [System.Text.Encoding]::ASCII.GetString($Bytes)
      foreach ($Token in $Tokens) {
        if ($Text.Contains($Token)) { $Hits.Add("$($File.FullName) contains $Token") }
      }
    }
  }
  if ($Hits.Count -gt 0) { Fail ("local path leak in Windows package:`n" + ($Hits | Select-Object -First 20 | Out-String)) }
  Write-Host 'Windows package local-path scan: 0 findings'
  Compress-Archive -Path (Join-Path $Scratch 'portable/*') -DestinationPath $ZipOut -CompressionLevel Optimal

  foreach ($Artifact in @($InstallerOut, $ZipOut)) { Write-Sha256Sidecar $Artifact }
  Write-Host "artifacts written to $OutputDir"
  Get-Item $InstallerOut, $ZipOut, "$InstallerOut.sha256", "$ZipOut.sha256" | Select-Object FullName, Length
} finally {
  if (Test-Path $Scratch) { Remove-Item -LiteralPath $Scratch -Recurse -Force -ErrorAction SilentlyContinue }
}
