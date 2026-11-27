#requires -Version 7.3
param([switch]$AuthorizeSyntheticModelRuns,[switch]$PublishSummary)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (-not $AuthorizeSyntheticModelRuns) { throw 'Autorizá explícitamente el ensayo sintético con -AuthorizeSyntheticModelRuns.' }
$root = Split-Path -Parent $PSScriptRoot
$before = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $root 'backend'
    $arguments = @((Join-Path $root 'backend/tests/phase52_benchmark.py'), '--authorize-synthetic-model-runs')
    if ($PublishSummary) { $arguments += '--export' }
    & (Join-Path $root 'backend/.venv/Scripts/python.exe') @arguments
} finally { $env:PYTHONPATH = $before }
