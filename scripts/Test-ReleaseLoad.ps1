#requires -Version 7.3
[CmdletBinding()]
param([ValidateRange(1,60)][int]$Minutes=30,[ValidateRange(4,90)][int]$StageSeconds=12,
      [ValidateRange(18370,18399)][int]$ApiPort=18371,[ValidateRange(18100,18999)][int]$ErpPort=18372,
      [ValidateRange(15100,15999)][int]$WebPort=15371)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$tag=[Guid]::NewGuid().ToString('N').Substring(0,12)
$db="procuresphere_test_$tag"
$oldPath=$env:PYTHONPATH
$oldSession=$env:PROCURE_RELEASE_LOAD_SESSION
$oldOwner=$env:PROCURE_RELEASE_LOAD_OWNER_URL
try {
    & "$PSScriptRoot/Start-IntegrationSandbox.ps1" -Session $tag -ApiPort $ApiPort -ErpPort $ErpPort -WebPort $WebPort -Headless
    $env:PROCURE_RELEASE_LOAD_SESSION=$tag
    $env:PROCURE_RELEASE_LOAD_OWNER_URL=Invoke-ProcureDb owner-url --database $db
    $env:PYTHONPATH=(Join-Path $ProjectRoot 'backend')+[IO.Path]::PathSeparator+(Join-Path $ProjectRoot 'backend/tests')
    & (Join-Path $ProjectRoot 'backend/.venv/Scripts/python.exe') (Join-Path $PSScriptRoot 'Measure-ReleaseLoad.py') --port $ApiPort --minutes $Minutes --stage-seconds $StageSeconds
} finally {
    & "$PSScriptRoot/Stop-IntegrationSandbox.ps1" -Session $tag
    Invoke-ProcureDb drop-test --database $db
    $env:PYTHONPATH=$oldPath
    $env:PROCURE_RELEASE_LOAD_SESSION=$oldSession
    $env:PROCURE_RELEASE_LOAD_OWNER_URL=$oldOwner
}
