#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)][int]$Port = 18118,
    [ValidateSet('Sourcing', 'Payables')][string]$Probe = 'Sourcing'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')

$lock = Enter-LocalLock
$testDb = 'procuresphere_test_' + [Guid]::NewGuid().ToString('N').Substring(0,12)
$demo = Join-Path $PgHome "$testDb.json"
$snapshot = Join-Path $RuntimePath "$testDb-recovery.json"
$backend = Join-Path $ProjectRoot 'backend'
$python = Join-Path $backend '.venv/Scripts/python.exe'
$service = if ($Probe -eq 'Payables') { 'phase3-recovery' } else { 'phase2-recovery' }
$probeScript = if ($Probe -eq 'Payables') { 'tests/payables_recovery_probe.py' } else { 'tests/recovery_probe.py' }
$tracked = @('PROCURE_TEST_DEMO', 'PROCURE_DATABASE_URL', 'PROCURE_MODE', 'PYTHONPATH')
$previous = @{}
foreach ($key in $tracked) { $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }

function Start-RecoveryApi {
    Assert-FreePort $Port
    $process = Start-LocalProcess $service $python $backend @(
        '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$Port", '--no-proxy-headers'
    )
    Wait-LocalHealth $process "http://127.0.0.1:$Port/api/v1/health" $service
    Write-Host "API de recuperación PID $($process.Id)."
}

$created = $false
try {
    if (Get-LocalProcess $service) { throw 'Ya está operativa una API de ensayo de recuperación.' }
    Assert-FreePort $Port
    Start-PostgresOwned
    $created = $true
    Invoke-ProcureDb prepare --database $testDb --demo $demo
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_DATABASE_URL = Invoke-ProcureDb url --database $testDb
    $env:PROCURE_MODE = $null
    $env:PYTHONPATH = $backend

    Start-RecoveryApi
    & $python (Join-Path $backend $probeScript) prepare $Port $snapshot
    Stop-LocalProcess $service

    $previousPg = (Get-Content -LiteralPath (Join-Path $PgData 'postmaster.pid') -TotalCount 1)
    Stop-PostgresOwned
    Start-PostgresOwned
    $currentPg = (Get-Content -LiteralPath (Join-Path $PgData 'postmaster.pid') -TotalCount 1)
    if ($previousPg -eq $currentPg) { throw 'El PID de PostgreSQL no cambió.' }
    Write-Host "PostgreSQL reiniciado. PID anterior $previousPg. PID actual $currentPg."

    Start-RecoveryApi
    & $python (Join-Path $backend $probeScript) verify $Port $snapshot
} finally {
    try {
        Stop-LocalProcess $service
        if ($created) {
            Start-PostgresOwned
            Invoke-ProcureDb drop-test --database $testDb
        }
        foreach ($path in @($demo, $snapshot)) {
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
        }
    } finally {
        foreach ($key in $tracked) { [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process') }
        $lock.Dispose()
    }
}
