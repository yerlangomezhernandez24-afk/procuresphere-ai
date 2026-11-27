#requires -Version 7.3
param([ValidateSet('development','regression','acceptance')][string]$Set = 'acceptance')
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
$before = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $root 'backend'
    & (Join-Path $root 'backend/.venv/Scripts/python.exe') (Join-Path $root 'backend/tests/phase51_eval.py') --set $Set
} finally {
    $env:PYTHONPATH = $before
}
