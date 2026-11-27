#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateSet('All', 'Backend', 'Frontend', 'Worker')][string]$Service = 'All',
    [switch]$StopPostgres
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
if ($StopPostgres -and $Service -in @('Frontend','Worker')) { throw 'Detené el backend antes de PostgreSQL.' }
$lock = Enter-LocalLock
try {
    if ($Service -in @('All','Backend','Worker')) { Stop-LocalProcess 'worker' }
    if ($Service -in @('All','Frontend')) { Stop-LocalProcess 'frontend' }
    if ($Service -in @('All','Backend')) { Stop-LocalProcess 'backend' }
    if ($StopPostgres) { Stop-PostgresOwned }
} finally {
    $lock.Dispose()
}

