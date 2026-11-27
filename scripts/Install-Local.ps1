#requires -Version 7.3
[CmdletBinding()]
param([switch]$InstallChromium, [switch]$InstallPostgres)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
if (Get-LocalProcess 'frontend') { throw 'Detené el frontend antes de reinstalar sus dependencias.' }
$root = $ProjectRoot
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv/Scripts/python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3.12 -m venv (Join-Path $backend '.venv')
    } else {
        python -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'
        python -m venv (Join-Path $backend '.venv')
    }
}
& $python -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'
& $python -m pip install --disable-pip-version-check -r (Join-Path $backend 'requirements.lock')
& $python -m pip check

Push-Location (Join-Path $root 'frontend')
try {
    node -e 'const [major, minor] = process.versions.node.split(".").map(Number); if (major !== 24 && (major !== 22 || minor < 12)) process.exit(1)'
    npm.cmd ci --no-fund
    if ($InstallChromium) { npx.cmd --no-install playwright install chromium }
} finally {
    Pop-Location
}

if ($InstallPostgres) { Install-LocalPostgres }
