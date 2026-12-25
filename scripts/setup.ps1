# Prepares OmniHub on this PC: Python environment, frontend packages, UI build.
# Safe to run again; each step is skipped when it is already done.
param([switch]$Dev, [switch]$SkipFrontend)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root 'data'
New-Item -ItemType Directory -Force $data | Out-Null

function Say($m) { Write-Host "  $m" }
function Update-SessionPath {
  $env:PATH = [Environment]::GetEnvironmentVariable('PATH','Machine') + ';' + [Environment]::GetEnvironmentVariable('PATH','User') + ';' + $env:PATH
}
function Find-Python {
  $candidates = @()
  if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in '3.12','3.13','3.11','3.14') {
      try { $p = & py "-$v" -c 'import sys;print(sys.executable)' 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { $candidates += $p.Trim() } } catch {}
    }
  }
  foreach ($c in @(Get-Command python -All -ErrorAction SilentlyContinue)) { if ($c.Source -notlike '*WindowsApps*') { $candidates += $c.Source } }
  foreach ($p in $candidates) {
    try { & $p -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) and sys.maxsize > 2**32 else 1)' 2>$null; if ($LASTEXITCODE -eq 0) { return $p } } catch {}
  }
  return $null
}
function Install-Tool($id, $name) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "$name is needed and winget is not available. Install $name, then start OmniHub again." }
  $a = Read-Host "  $name is needed. Install it now with winget? (Y/n)"
  if ($a -and $a -notmatch '^[yY]') { throw "$name was not installed, so OmniHub cannot start." }
  & winget install --id $id -e --accept-source-agreements --accept-package-agreements
  Update-SessionPath
}

# --- Python ---------------------------------------------------------------
# Windows cannot load DLLs whose full path is over 260 characters. The deepest
# package path is about 130 characters, so a deep install folder needs a venv
# somewhere shorter.
$venv = Join-Path $root 'backend\.venv'
if ($venv.Length -gt 120) {
  $md5 = [Security.Cryptography.MD5]::Create()
  $h = -join ($md5.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToLower()))[0..3] | ForEach-Object { $_.ToString('x2') })
  $venv = Join-Path $env:USERPROFILE ".omnihub\venv-$h"
}
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
  $base = Find-Python
  if (-not $base) { Install-Tool 'Python.Python.3.12' 'Python 3.12'; $base = Find-Python }
  if (-not $base) { throw 'Python was installed but is not visible yet. Close this window and start OmniHub again.' }
  Say "Creating Python environment in $venv"
  & $base -m venv $venv
  if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}
$req = Join-Path $root ('backend\requirements' + $(if ($Dev) { '-dev' } else { '' }) + '.txt')
$stamp = Join-Path $venv ('omnihub-' + $(if ($Dev) { 'dev' } else { 'run' }) + '.stamp')
$want = (Get-FileHash (Join-Path $root 'backend\requirements.txt')).Hash + (Get-FileHash $req).Hash
if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $want) {
  Say 'Installing Python packages (first run takes a minute or two)'
  & $py -m pip install --disable-pip-version-check -q -r $req
  if ($LASTEXITCODE -ne 0) { throw 'Installing Python packages failed. Check your internet connection and try again.' }
  Set-Content -Path $stamp -Value $want -Encoding ascii
}
$json = @{ python = $py } | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $data 'runtime.json'), $json)

# --- English speech model --------------------------------------------------
$en = Join-Path $root 'backend\voice\en'
if (-not (Test-Path (Join-Path $en 'decoder_model_merged.ort'))) {
  Say 'Downloading the English speech model (111 MB)'
  $name = 'sherpa-onnx-moonshine-base-en-quantized-2026-02-27'
  $tar = Join-Path $data "$name.tar.bz2"
  $ProgressPreference = 'SilentlyContinue'
  Invoke-WebRequest "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$name.tar.bz2" -OutFile $tar -UseBasicParsing
  if ((Get-FileHash $tar).Hash -ne '43232c1d13013d37317163baec3135bd771a186a4356f28c889bab453bb0e891') { Remove-Item $tar; throw 'The speech model arrived damaged. Try again.' }
  & tar -xf $tar -C $data
  if ($LASTEXITCODE -ne 0) { throw 'The speech model could not be unpacked.' }
  Copy-Item (Join-Path $data "$name\*.ort") $en
  Remove-Item $tar
}

# --- Frontend -------------------------------------------------------------
if (-not $SkipFrontend) {
  $fe = Join-Path $root 'frontend'
  if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { Install-Tool 'OpenJS.NodeJS.LTS' 'Node.js' }
  if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'Node.js was installed but is not visible yet. Close this window and start OmniHub again.' }
  Push-Location $fe
  try {
    if (-not (Test-Path 'node_modules\electron\dist\electron.exe')) {
      Say 'Installing app packages (first run takes a minute or two)'
      & npm.cmd ci --no-audit --no-fund
      if ($LASTEXITCODE -ne 0) { throw 'Installing app packages failed. Check your internet connection and try again.' }
      if (-not (Test-Path 'node_modules\electron\dist\electron.exe')) { & node node_modules\electron\install.js }
    }
    $built = Get-Item 'dist\index.html' -ErrorAction SilentlyContinue
    $newest = Get-ChildItem src, index.html, vite.config.ts, public -Recurse -File | Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $built -or $newest.LastWriteTime -gt $built.LastWriteTime) {
      Say 'Building the interface'
      & npm.cmd run build --silent
      if ($LASTEXITCODE -ne 0) { throw 'Building the interface failed.' }
    }
  } finally { Pop-Location }
}
