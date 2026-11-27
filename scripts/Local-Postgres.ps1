$PgHome = if ($env:PROCURE_POSTGRES_HOME) {
    [IO.Path]::GetFullPath($env:PROCURE_POSTGRES_HOME)
} else {
    Join-Path $env:LOCALAPPDATA 'ProcureSphereAI'
}
$PgBin = Join-Path $PgHome 'pgsql/bin'
$PgData = Join-Path $PgHome 'data'
$PgConfig = Join-Path $PgHome 'pg.json'
$DemoAccounts = Join-Path $PgHome 'demo-accounts.json'
$PgArchiveName = 'postgresql-17.12-1-windows-x64-binaries.zip'
$PgArchiveDigest = 'A2CD8A774389347B70BE7748AC4A37EF43CB6EE539C5FC3E85AE264B15E4A04C'

function Install-LocalPostgres {
    if (Test-Path -LiteralPath (Join-Path $PgBin 'postgres.exe')) { return }
    [void][IO.Directory]::CreateDirectory($PgHome)
    $archive = Join-Path $PgHome $PgArchiveName
    if (-not (Test-Path -LiteralPath $archive)) {
        $partial = "$archive.download"
        Invoke-WebRequest "https://get.enterprisedb.com/postgresql/$PgArchiveName" -OutFile $partial -TimeoutSec 240
        if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $PgArchiveDigest) {
            throw 'El ZIP de PostgreSQL no coincide con el SHA-256 publicado por EDB.'
        }
        Move-Item -LiteralPath $partial -Destination $archive
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $PgArchiveDigest) {
        throw 'El ZIP guardado de PostgreSQL no coincide con el SHA-256 publicado por EDB.'
    }
    $entries = tar.exe -tf $archive
    if ($LASTEXITCODE -ne 0 -or ($entries | Where-Object { $_ -notmatch '^pgsql/' -or $_ -match '(^|/)\.\.(/|$)' })) {
        throw 'El archivo de PostgreSQL tiene una estructura inesperada.'
    }
    tar.exe -xf $archive -C $PgHome
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron extraer los binarios PostgreSQL.' }
}

function Test-PostgresRunning {
    if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION'))) { return $false }
    $PSNativeCommandUseErrorActionPreference = $false
    & (Join-Path $PgBin 'pg_ctl.exe') status -D $PgData *> $null
    return $LASTEXITCODE -eq 0
}

function Start-PostgresOwned {
    if (-not (Test-Path -LiteralPath (Join-Path $PgData 'PG_VERSION')) -or -not (Test-Path -LiteralPath $PgConfig)) {
        throw 'Inicializá el clúster de ProcureSphere con Initialize-Postgres.ps1.'
    }
    if (Test-PostgresRunning) { return }
    $launch = @{
        FilePath = Join-Path $PgBin 'pg_ctl.exe'
        ArgumentList = @('start','-w','-t','25','-D',('"' + $PgData + '"'),'-l',('"' + (Join-Path $PgHome 'postgres.log') + '"'))
        WorkingDirectory = $PgHome
        RedirectStandardOutput = Join-Path $PgHome 'pg-start.out.log'
        RedirectStandardError = Join-Path $PgHome 'pg-start.err.log'
        WindowStyle = 'Hidden'
        PassThru = $true
    }
    $process = Start-Process @launch
    if (-not $process.WaitForExit(30000) -or $process.ExitCode -ne 0 -or -not (Test-PostgresRunning)) {
        throw 'PostgreSQL no inició. Revisá postgres.log en LocalAppData/ProcureSphereAI.'
    }
}

function Stop-PostgresOwned {
    if (-not (Test-PostgresRunning)) { return }
    & (Join-Path $PgBin 'pg_ctl.exe') stop -m fast -w -t 25 -D $PgData | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL no pudo detenerse.' }
}

function Invoke-ProcureDb {
    param([Parameter(ValueFromRemainingArguments)][string[]]$Arguments)
    Push-Location (Join-Path $ProjectRoot 'backend')
    try {
        & ./.venv/Scripts/python.exe -m app.enterprise.manage @Arguments --config $PgConfig
        if ($LASTEXITCODE -ne 0) { throw 'Falló la operación local sobre PostgreSQL.' }
    } finally { Pop-Location }
}

