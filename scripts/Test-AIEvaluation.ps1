#requires -Version 7.3
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
$before = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $root 'backend'
    & (Join-Path $root 'backend/.venv/Scripts/python.exe') (Join-Path $root 'backend/tests/phase5_eval.py')
} finally {
    $env:PYTHONPATH = $before
}
