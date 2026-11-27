#requires -Version 7.3
[CmdletBinding()]
param(
    [switch]$Capture,
    [switch]$IncidentEvidenceOnly,
    [ValidateSet('chrome','chromium','msedge')][string]$Browser = 'chrome',
    [ValidateRange(1024,65535)][int]$ApiPort = 18180,
    [ValidateRange(1024,65535)][int]$WebPort = 15273
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$tag = [Guid]::NewGuid().ToString('N').Substring(0,12)
$database = "procuresphere_e2e_$tag"
$demo = Join-Path $PgHome "phase4-browser-$tag.json"
$variables = @('PROCURE_DATABASE_URL','PROCURE_E2E_DATABASE_URL','PROCURE_TEST_DEMO','PROCURE_AUTOMATION',
    'PROCURE_PHASE4_E2E','PROCURE_PHASE4_CAPTURE','PROCURE_BROWSER_CHANNEL','PROCURE_TEST_API_PORT','PROCURE_TEST_WEB_PORT')
$old = @{}
foreach ($name in $variables) { $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
$worker = $null
try {
    Assert-FreePort $ApiPort
    Assert-FreePort $WebPort
    Start-PostgresOwned
    Invoke-ProcureDb prepare --database $database --demo $demo
    $env:PROCURE_E2E_DATABASE_URL = Invoke-ProcureDb url --database $database
    $env:PROCURE_DATABASE_URL = $env:PROCURE_E2E_DATABASE_URL
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_AUTOMATION = '1'
    $env:PROCURE_PHASE4_E2E = '1'
    $env:PROCURE_PHASE4_CAPTURE = if ($Capture) { '1' } else { $null }
    $env:PROCURE_BROWSER_CHANNEL = $Browser
    $env:PROCURE_TEST_API_PORT = "$ApiPort"
    $env:PROCURE_TEST_WEB_PORT = "$WebPort"
    $backend = Join-Path $ProjectRoot 'backend'
    $worker = Start-Process -FilePath (Join-Path $backend '.venv/Scripts/python.exe') -ArgumentList '-m','app.automation.worker' `
        -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $RuntimePath "phase4-browser-worker-$tag.out.log") `
        -RedirectStandardError (Join-Path $RuntimePath "phase4-browser-worker-$tag.err.log")
    Push-Location (Join-Path $ProjectRoot 'frontend')
    try {
        $browserArgs = @('--project=desktop')
        if ($IncidentEvidenceOnly) { $browserArgs += @('--grep','contención PostgreSQL') }
        npm.cmd run test:e2e -- @browserArgs
    } finally { Pop-Location }
    if ($Capture) { & (Join-Path $backend '.venv/Scripts/python.exe') (Join-Path $PSScriptRoot 'Index-Phase4Evidence.py') }
} finally {
    if ($worker -and -not $worker.HasExited) { & taskkill.exe /PID $worker.Id /T /F | Out-Null }
    foreach ($name in $variables) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    Invoke-ProcureDb drop-test --database $database
    if (Test-Path -LiteralPath $demo) { Remove-Item -LiteralPath $demo }
}
