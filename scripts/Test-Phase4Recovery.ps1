#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateRange(1024,65535)][int]$PostgresPort=55441,
    [ValidateRange(1024,65535)][int]$ApiPort=18184,
    [switch]$CapacityOnly
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
Assert-FreePort $PostgresPort
Assert-FreePort $ApiPort
$tag = [Guid]::NewGuid().ToString('N').Substring(0,12)
$folder = Join-Path $PgHome "phase4-recovery-$tag"
$cluster = Join-Path $folder 'data'
[void][IO.Directory]::CreateDirectory($folder)
$temporary = Join-Path $folder 'bootstrap.tmp'
$demo = Join-Path $folder 'demo.json'
$config = Join-Path $folder 'pg.json'
$owner = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
$app = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
$names = @('PYTHONPATH','PROCURE_PHASE4_RECOVERY_DIR','PROCURE_PHASE4_RECOVERY_PORT','PROCURE_PHASE4_PG_CTL',
    'PROCURE_AUTOMATION','PROCURE_DATABASE_URL','PROCURE_TEST_OWNER_URL','PROCURE_TEST_DEMO')
$old = @{}
foreach ($name in $names) { $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
$python = Join-Path $ProjectRoot 'backend/.venv/Scripts/python.exe'
$database = "procuresphere_test_$tag"
$passed = $false
try {
    if (-not (Test-Path -LiteralPath $pgCtl)) { throw 'Instalá primero PostgreSQL local del proyecto.' }
    [IO.File]::WriteAllText($temporary,$owner)
    try {
        & (Join-Path $PgBin 'initdb.exe') -D $cluster -U procure_owner --encoding UTF8 --locale C `
            --auth-host=scram-sha-256 --auth-local=scram-sha-256 --pwfile=$temporary | Out-Null
    } finally { Remove-Item -LiteralPath $temporary }
    Add-Content -LiteralPath (Join-Path $cluster 'postgresql.conf') -Value @(
        "listen_addresses = '127.0.0.1'", "port = $PostgresPort", "timezone = 'UTC'", "max_connections = 32"
    )
    $pgLog = Join-Path $folder 'postgres.log'
    $launch = Start-Process -FilePath $pgCtl -ArgumentList @('start','-w','-t','25','-D',('"'+$cluster+'"'),'-l',('"'+$pgLog+'"')) `
        -WorkingDirectory $folder -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $folder 'pg-start.out.log') `
        -RedirectStandardError (Join-Path $folder 'pg-start.err.log')
    if (-not $launch.WaitForExit(30000) -or $launch.ExitCode -ne 0) { throw 'No arrancó el clúster del ensayo.' }
    @{ port=$PostgresPort; owner_password=$owner; app_password=$app } | ConvertTo-Json | Set-Content -LiteralPath $config -Encoding utf8
    $env:PYTHONPATH = Join-Path $ProjectRoot 'backend'
    & $python -m app.enterprise.manage prepare --config $config --database $database --demo $demo
    $env:PROCURE_DATABASE_URL = & $python -m app.enterprise.manage url --config $config --database $database
    $env:PROCURE_TEST_OWNER_URL = & $python -m app.enterprise.manage owner-url --config $config --database $database
    $env:PROCURE_TEST_DEMO = $demo
    $env:PROCURE_PHASE4_RECOVERY_DIR = $folder
    $env:PROCURE_PHASE4_RECOVERY_PORT = "$ApiPort"
    $env:PROCURE_PHASE4_PG_CTL = $pgCtl
    $env:PROCURE_AUTOMATION = '1'
    $machine = Get-CimInstance Win32_ComputerSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    Write-Host ("Equipo: {0}, {1} hilos, {2:N1} GiB RAM." -f $cpu.Name, $machine.NumberOfLogicalProcessors, ($machine.TotalPhysicalMemory / 1GB))
    Push-Location (Join-Path $ProjectRoot 'backend')
    try {
        $recoveryArgs = @('tests/phase4_recovery.py')
        if ($CapacityOnly) { $recoveryArgs += '--capacity-only' }
        & $python @recoveryArgs
    } finally { Pop-Location }
    $passed = $true
} finally {
    if (Test-Path -LiteralPath (Join-Path $cluster 'postmaster.pid')) { & $pgCtl -D $cluster -w -t 25 stop -m fast }
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    foreach ($secret in @($temporary,$demo,$config)) { if (Test-Path -LiteralPath $secret) { Remove-Item -LiteralPath $secret } }
    if ($passed) {
        $resolved = (Resolve-Path -LiteralPath $folder).Path
        $root = (Resolve-Path -LiteralPath $PgHome).Path
        if ([IO.Path]::GetDirectoryName($resolved) -eq $root -and [IO.Path]::GetFileName($resolved) -eq "phase4-recovery-$tag") {
            Remove-Item -LiteralPath $resolved -Recurse
        }
    } else { Write-Host "Registros de diagnóstico del ensayo: $folder" }
}
