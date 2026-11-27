#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateRange(1024,65535)][int]$Port = 55437,
    [string]$LegacyDatabase = '.runtime/procuresphere.sqlite3',
    [switch]$SkipLegacyImport,
    [switch]$CandidateOnly
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
$lock = Enter-LocalLock
try {
    if ((Get-LocalProcess 'backend') -or (Get-LocalProcess 'worker')) { throw 'Detené el backend y el worker antes de inicializar o importar.' }
    Install-LocalPostgres
    if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) {
        Assert-FreePort $Port
        $owner = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        $app = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        $pwfile = Join-Path $PgHome ("init-" + [Guid]::NewGuid().ToString("N") + ".tmp")
        [IO.File]::WriteAllText($pwfile, $owner, [Text.UTF8Encoding]::new($false))
        try {
            $init = @('-D',$PgData,'-U','procure_owner','--encoding','UTF8','--locale','C',
                      '--auth-host=scram-sha-256','--auth-local=scram-sha-256','--pwfile',$pwfile)
            & (Join-Path $PgBin 'initdb.exe') @init
        } finally {
            Remove-Item -LiteralPath $pwfile
        }
        Add-Content -LiteralPath (Join-Path $PgData 'postgresql.conf') -Value @(
            "listen_addresses = '127.0.0.1'"
            "port = $Port"
            "timezone = 'UTC'"
            "password_encryption = 'scram-sha-256'"
        )
        @{ port=$Port; owner_password=$owner; app_password=$app } |
            ConvertTo-Json | Set-Content -LiteralPath $PgConfig -Encoding utf8
    }
    Start-PostgresOwned
    if ($CandidateOnly) {
        Write-Host 'Clúster disponible para bases de demostración aisladas.'
        return
    }
    $options = @('prepare','--demo',$DemoAccounts)
    if (-not $SkipLegacyImport) {
        $options += @('--legacy',[IO.Path]::GetFullPath($LegacyDatabase,$ProjectRoot),
                      '--backups',(Join-Path $ProjectRoot '.runtime/backups'))
    }
    Invoke-ProcureDb @options
    Write-Host "Credenciales sintéticas disponibles en $DemoAccounts"
} finally {
    $lock.Dispose()
}

