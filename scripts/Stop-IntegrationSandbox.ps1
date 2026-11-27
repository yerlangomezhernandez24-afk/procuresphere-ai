#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidatePattern('^[a-f0-9]{12}$')][string]$Session = '061000000001',
    [ValidateSet('All','ERP','Worker')][string]$Service = 'All'
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
$lock=Enter-LocalLock
try {
    $suffixes = if ($Service -eq 'All') { @('web','worker','workflow','api','erp') } else { @($Service.ToLowerInvariant()) }
    foreach ($suffix in $suffixes) { Stop-LocalProcess "integration-$Session-$suffix" }
} finally { $lock.Dispose() }
