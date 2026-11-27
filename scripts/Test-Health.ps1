#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)][int]$ApiPort = 8107,
    [ValidateRange(1024, 65535)][int]$WebPort = 5277,
    [switch]$BackendOnly,
    [switch]$Legacy,
    [switch]$ExpectAutomation
)

$ErrorActionPreference = 'Stop'
$apiUrl = "http://127.0.0.1:$ApiPort/api/v1"
$health = Invoke-RestMethod "$apiUrl/health" -TimeoutSec 5 -NoProxy
$status = Invoke-RestMethod "$apiUrl/status" -TimeoutSec 5 -NoProxy
$expectedDb = if ($Legacy) { 'SQLite' } else { 'PostgreSQL' }
if ($Legacy -and $ExpectAutomation) { throw 'La automatización requiere PostgreSQL.' }
$expectedMode = if ($ExpectAutomation) { 'controlled_local' } else { 'design' }
if ($health.status -ne 'ok' -or $health.database -ne 'ok' -or
    $status.mode -ne $expectedMode -or $status.execution_enabled -ne [bool]$ExpectAutomation -or
    $status.database -ne $expectedDb) {
    throw 'La API devolvió un estado inesperado.'
}
if (-not $BackendOnly) {
    $client = Invoke-RestMethod "http://127.0.0.1:$WebPort/api/v1/status" -TimeoutSec 5 -NoProxy
    if ($client.version -ne $status.version -or $client.mode -ne $status.mode) { throw 'El proxy del frontend apunta a otra versión.' }
    Invoke-WebRequest "http://127.0.0.1:$WebPort/" -TimeoutSec 5 -NoProxy | Out-Null
}
$status | ConvertTo-Json

