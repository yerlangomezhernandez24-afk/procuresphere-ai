#requires -Version 7.3
[CmdletBinding()]
param(
    [switch]$Capture,
    [switch]$Accessibility,
    [ValidateSet('chrome','chromium','msedge')][string]$Browser='chrome',
    [ValidateRange(18100,18999)][int]$ApiPort=18261,
    [ValidateRange(18100,18999)][int]$ErpPort=18262,
    [ValidateRange(15100,15999)][int]$WebPort=15262
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
if ($Accessibility -and -not (Test-Path -LiteralPath ([string]$env:PROCURE_AXE_SCRIPT) -PathType Leaf)) {
    throw 'PROCURE_AXE_SCRIPT debe apuntar a axe.min.js.'
}
$tag=[Guid]::NewGuid().ToString('N').Substring(0,12)
$settings=@('PROCURE_PHASE61_E2E','PROCURE_PHASE61_CAPTURE','PROCURE_PHASE61_SESSION','PROCURE_TEST_DEMO',
    'PROCURE_TEST_WEB_PORT','PROCURE_TEST_API_PORT','PROCURE_ERP_TEST_PORT','PROCURE_BROWSER_CHANNEL')
$old=@{}
foreach ($name in $settings) { $old[$name]=[Environment]::GetEnvironmentVariable($name,'Process') }
try {
    & "$PSScriptRoot/Start-IntegrationSandbox.ps1" -Session $tag -ApiPort $ApiPort -ErpPort $ErpPort -WebPort $WebPort
    $env:PROCURE_PHASE61_E2E='1'
    $env:PROCURE_PHASE61_CAPTURE=if ($Capture) {'1'} else {''}
    $env:PROCURE_PHASE61_SESSION=$tag
    $env:PROCURE_TEST_DEMO=Join-Path $PgHome "integration/$tag/accounts.json"
    $env:PROCURE_TEST_WEB_PORT="$WebPort"
    $env:PROCURE_TEST_API_PORT="$ApiPort"
    $env:PROCURE_ERP_TEST_PORT="$ErpPort"
    $env:PROCURE_BROWSER_CHANNEL=$Browser
    Push-Location (Join-Path $ProjectRoot 'frontend')
    try {
        $browserArguments = @('--project=desktop')
        if ($Accessibility) { $browserArguments += @('--grep','@accessibility') }
        npm.cmd run test:e2e -- @browserArguments
    }
    finally { Pop-Location }
} finally {
    & "$PSScriptRoot/Stop-IntegrationSandbox.ps1" -Session $tag
    foreach ($name in $settings) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    Invoke-ProcureDb drop-test --database "procuresphere_test_$tag"
}
