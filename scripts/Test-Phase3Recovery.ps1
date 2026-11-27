#requires -Version 7.3
[CmdletBinding()]
param([ValidateRange(1024, 65535)][int]$Port = 18119)

$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Test-Phase2Recovery.ps1') -Port $Port -Probe Payables
