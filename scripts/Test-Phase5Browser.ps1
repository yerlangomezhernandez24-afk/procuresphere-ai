#requires -Version 7.3
[CmdletBinding()]
param(
    [switch]$Capture,
    [switch]$Reliability,
    [switch]$Governance,
    [switch]$Analytics,
    [switch]$WithoutModel,
    [ValidateSet('chrome','chromium','msedge')][string]$Browser = 'chrome',
    [ValidateRange(1024,65535)][int]$ApiPort = 18186,
    [ValidateRange(1024,65535)][int]$WebPort = 15276
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$tag = [Guid]::NewGuid().ToString('N').Substring(0,12)
$database = "procuresphere_e2e_$tag"
$demo = Join-Path $PgHome "phase5-browser-$tag.json"
$variables = @('PROCURE_DATABASE_URL','PROCURE_E2E_DATABASE_URL','PROCURE_EVAL_OWNER_URL','PROCURE_TEST_DEMO','PROCURE_AUTOMATION','PROCURE_AI',
    'PROCURE_PHASE5_E2E','PROCURE_PHASE51_E2E','PROCURE_PHASE52_E2E','PROCURE_PHASE6_E2E','PROCURE_PHASE5_CAPTURE','PROCURE_BROWSER_CHANNEL',
    'PROCURE_TEST_API_PORT','PROCURE_TEST_WEB_PORT')
$old = @{}
foreach ($name in $variables) { $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
$worker = $null
try {
    if ((@($Reliability,$Governance,$Analytics) | Where-Object { $_ }).Count -gt 1) { throw 'Elegí un recorrido de prueba.' }
    Assert-FreePort $ApiPort
    Assert-FreePort $WebPort
    Start-PostgresOwned
    Invoke-ProcureDb prepare --database $database --demo $demo
    $env:PROCURE_E2E_DATABASE_URL = Invoke-ProcureDb url --database $database
    $env:PROCURE_DATABASE_URL = $env:PROCURE_E2E_DATABASE_URL
    $env:PROCURE_EVAL_OWNER_URL = Invoke-ProcureDb owner-url --database $database
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_AUTOMATION = '1'
    $env:PROCURE_AI = if ($WithoutModel -or $Analytics) { $null } else { '1' }
    $env:PROCURE_PHASE5_E2E = '1'
    $env:PROCURE_PHASE51_E2E = if ($Reliability) { '1' } else { $null }
    $env:PROCURE_PHASE52_E2E = if ($Governance) { '1' } else { $null }
    $env:PROCURE_PHASE6_E2E = if ($Analytics) { '1' } else { $null }
    $env:PROCURE_PHASE5_CAPTURE = if ($Capture) { '1' } else { $null }
    $env:PROCURE_BROWSER_CHANNEL = $Browser
    $env:PROCURE_TEST_API_PORT = "$ApiPort"
    $env:PROCURE_TEST_WEB_PORT = "$WebPort"
    $backend = Join-Path $ProjectRoot 'backend'
    if (-not $Reliability) {
        $worker = Start-Process -FilePath (Join-Path $backend '.venv/Scripts/python.exe') -ArgumentList '-m','app.automation.worker' `
        -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $RuntimePath "phase5-browser-worker-$tag.out.log") `
        -RedirectStandardError (Join-Path $RuntimePath "phase5-browser-worker-$tag.err.log")
    }
    Push-Location (Join-Path $ProjectRoot 'frontend')
    try {
        $browserArgs = @('--project=desktop')
        npm.cmd run test:e2e -- @browserArgs
    } finally { Pop-Location }
} finally {
    if ($worker -and -not $worker.HasExited) { & taskkill.exe /PID $worker.Id /T /F | Out-Null }
    foreach ($name in $variables) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    Invoke-ProcureDb drop-test --database $database
    if (Test-Path -LiteralPath $demo) { Remove-Item -LiteralPath $demo }
}

