#requires -Version 7.3
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$tag = [Guid]::NewGuid().ToString('N').Substring(0,12)
$database = "procuresphere_test_$tag"
$demo = Join-Path $PgHome "phase61-test-$tag.json"
$names = @('PROCURE_TEST_DATABASE_URL','PROCURE_TEST_OWNER_URL','PROCURE_TEST_DEMO','PROCURE_INTEGRATION_REAL','PROCURE_AI')
$previous = @{}
foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
try {
    Start-PostgresOwned
    Invoke-ProcureDb prepare --database $database --demo $demo
    $env:PROCURE_TEST_DATABASE_URL = Invoke-ProcureDb url --database $database
    $env:PROCURE_TEST_OWNER_URL = Invoke-ProcureDb owner-url --database $database
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_INTEGRATION_REAL = '1'
    $env:PROCURE_AI = ''
    Push-Location (Join-Path $ProjectRoot 'backend')
    try { & ./.venv/Scripts/python.exe -m pytest tests/test_phase61_integration.py -q -s --tb=short -ra }
    finally { Pop-Location }
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$previous[$name],'Process') }
    Invoke-ProcureDb drop-test --database $database
    if (Test-Path -LiteralPath $demo) { Remove-Item -LiteralPath $demo }
}
