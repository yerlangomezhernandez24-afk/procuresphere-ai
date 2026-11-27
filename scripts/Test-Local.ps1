#requires -Version 7.3
[CmdletBinding()]
param(
    [switch]$SkipBrowser,
    [switch]$LegacyOnly,
    [switch]$SourcingOnly,
    [switch]$PayablesOnly,
    [switch]$BrowserOnly,
    [switch]$CapturePhase2,
    [switch]$CapturePhase3,
    [ValidateSet('chrome', 'msedge', 'chromium')][string]$Browser = 'chrome'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$unique = [Guid]::NewGuid().ToString('N').Substring(0,12)
$testDb = "procuresphere_test_$unique"
$e2eDb = "procuresphere_e2e_$unique"
$sourcingDb = "procuresphere_e2e_$([Guid]::NewGuid().ToString('N').Substring(0,12))"
$payablesDb = "procuresphere_e2e_$([Guid]::NewGuid().ToString('N').Substring(0,12))"
$demo = Join-Path $PgHome "qa-$unique.json"
$tracked = @('PROCURE_TEST_DATABASE_URL','PROCURE_TEST_OWNER_URL','PROCURE_TEST_DEMO',
    'PROCURE_E2E_DATABASE_URL','PROCURE_BROWSER_CHANNEL','PROCURE_PHASE2_E2E','PROCURE_PHASE2_CAPTURE',
    'PROCURE_PHASE3_E2E','PROCURE_PHASE3_CAPTURE')
$previous = @{}
foreach ($key in $tracked) { $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$created = @()
try {
    $env:PROCURE_E2E_DATABASE_URL = $null
    $env:PROCURE_PHASE2_E2E = $null
    $env:PROCURE_PHASE3_E2E = $null
    if (($SourcingOnly -or $PayablesOnly) -and ($LegacyOnly -or $SkipBrowser -or ($SourcingOnly -and $PayablesOnly))) {
        throw 'SourcingOnly y PayablesOnly son recorridos separados y requieren PostgreSQL y navegador.'
    }
    if ($BrowserOnly -and $SkipBrowser) { throw 'BrowserOnly requiere navegador.' }
    $targetedBrowser = $SourcingOnly -or $PayablesOnly
    $browserOnly = $targetedBrowser -or $BrowserOnly
    if (-not $LegacyOnly -and -not $browserOnly) {
        Start-PostgresOwned
        $created += $testDb
        Invoke-ProcureDb prepare --database $testDb --demo $demo
        $env:PROCURE_TEST_DATABASE_URL = Invoke-ProcureDb url --database $testDb
        $env:PROCURE_TEST_OWNER_URL = Invoke-ProcureDb owner-url --database $testDb
        $env:PROCURE_TEST_DEMO = $demo
    } else {
        $env:PROCURE_TEST_DATABASE_URL = $null
        $env:PROCURE_TEST_OWNER_URL = $null
        $env:PROCURE_TEST_DEMO = $null
    }

    if (-not $browserOnly) {
        Push-Location (Join-Path $ProjectRoot 'backend')
        try {
            & ./.venv/Scripts/python.exe -m pip check
            & ./.venv/Scripts/python.exe -m ruff check .
            & ./.venv/Scripts/python.exe -m pytest --strict-markers -ra --tb=short
        } finally { Pop-Location }
    }

    Push-Location (Join-Path $ProjectRoot 'frontend')
    try {
        if (-not $browserOnly) {
            npm.cmd run test
            npm.cmd run build
        }
        if (-not $SkipBrowser) {
            $env:PROCURE_BROWSER_CHANNEL = $Browser
            if (-not $targetedBrowser) { npm.cmd run test:e2e }
            if (-not $LegacyOnly -and -not $targetedBrowser) {
                $created += $e2eDb
                Invoke-ProcureDb prepare --database $e2eDb --demo $demo
                $env:PROCURE_TEST_DEMO = $demo
                $env:PROCURE_E2E_DATABASE_URL = Invoke-ProcureDb url --database $e2eDb
                npm.cmd run test:e2e
            }
            if (-not $LegacyOnly -and -not $PayablesOnly) {
                Start-PostgresOwned
                $created += $sourcingDb
                Invoke-ProcureDb prepare --database $sourcingDb --demo $demo
                $env:PROCURE_TEST_DEMO = $demo
                $env:PROCURE_E2E_DATABASE_URL = Invoke-ProcureDb url --database $sourcingDb
                $env:PROCURE_PHASE2_E2E = '1'
                if ($CapturePhase2) { $env:PROCURE_PHASE2_CAPTURE = '1' }
                npm.cmd run test:e2e
            }
            if (-not $LegacyOnly -and -not $SourcingOnly) {
                Start-PostgresOwned
                $created += $payablesDb
                Invoke-ProcureDb prepare --database $payablesDb --demo $demo
                $env:PROCURE_TEST_DEMO = $demo
                $env:PROCURE_E2E_DATABASE_URL = Invoke-ProcureDb url --database $payablesDb
                $env:PROCURE_PHASE2_E2E = $null
                $env:PROCURE_PHASE3_E2E = '1'
                if ($CapturePhase3) { $env:PROCURE_PHASE3_CAPTURE = '1' }
                npm.cmd run test:e2e
            }
        }
    } finally { Pop-Location }
} finally {
    foreach ($key in $tracked) { [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process') }
    foreach ($database in $created) { Invoke-ProcureDb drop-test --database $database }
    if (Test-Path -LiteralPath $demo) { Remove-Item -LiteralPath $demo }
}

