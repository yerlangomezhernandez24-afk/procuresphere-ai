#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidatePattern('^[a-f0-9]{12}$')][string]$Session = '061000000001',
    [ValidateRange(18100,18999)][int]$ApiPort = 18161,
    [ValidateRange(18100,18999)][int]$ErpPort = 18162,
    [ValidateRange(15100,15999)][int]$WebPort = 15261
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
$status=Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/v1/status" -TimeoutSec 3 -NoProxy
$erp=Invoke-RestMethod "http://127.0.0.1:$ErpPort/health" -TimeoutSec 3 -NoProxy
$web=Invoke-WebRequest "http://127.0.0.1:$WebPort" -TimeoutSec 3 -NoProxy
if ($status.version -ne '1.0.0-rc.1' -or $status.schema_version -ne '20261126_08' -or
    $erp.boundary -ne 'erp-sandbox' -or $web.StatusCode -ne 200) {
    throw 'El estado de los servicios no corresponde a la candidata.'
}
foreach ($suffix in @('api','web','erp','worker','workflow')) {
    if (-not (Get-LocalProcess "integration-$Session-$suffix")) { throw "No está activo el proceso $suffix de $Session." }
}
[pscustomobject]@{ candidate=$status.version; schema=$status.schema_version; mode=$status.mode; erp=$erp.boundary; web=$web.StatusCode }
