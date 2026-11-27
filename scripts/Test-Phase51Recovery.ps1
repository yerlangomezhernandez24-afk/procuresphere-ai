#requires -Version 7.3
[CmdletBinding()]
param([ValidateRange(1024,65535)][int]$ApiPort = 18188)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
Assert-FreePort $ApiPort
$tag = [Guid]::NewGuid().ToString('N').Substring(0,12)
$database = "procuresphere_test_$tag"
$demo = Join-Path $PgHome "phase51-recovery-$tag.json"
$evidenceDir = Join-Path $RuntimePath "phase51-recovery-$tag"
[void][IO.Directory]::CreateDirectory($evidenceDir)
$names = @('PYTHONPATH','PROCURE_PHASE4_RECOVERY_DIR','PROCURE_PHASE4_RECOVERY_PORT','PROCURE_AUTOMATION','PROCURE_AI',
           'PROCURE_DATABASE_URL','PROCURE_TEST_DEMO','PROCURE_TEST_OWNER_URL')
$old = @{}
foreach ($name in $names) { $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
try {
    Invoke-ProcureDb prepare --database $database --demo $demo
    $env:PROCURE_DATABASE_URL = Invoke-ProcureDb url --database $database
    $env:PROCURE_TEST_OWNER_URL = Invoke-ProcureDb owner-url --database $database
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_PHASE4_RECOVERY_DIR = $evidenceDir
    $env:PROCURE_PHASE4_RECOVERY_PORT = "$ApiPort"
    $env:PROCURE_AUTOMATION = '1'
    $env:PROCURE_AI = '1'
    $env:PYTHONPATH = Join-Path $ProjectRoot 'backend'
    Push-Location $env:PYTHONPATH
    try { ./.venv/Scripts/python.exe tests/phase51_recovery.py } finally { Pop-Location }
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    Invoke-ProcureDb drop-test --database $database
    if (Test-Path -LiteralPath $demo) { Remove-Item -LiteralPath $demo }
}
