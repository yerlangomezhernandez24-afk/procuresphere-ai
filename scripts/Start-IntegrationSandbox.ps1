#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidatePattern('^[a-f0-9]{12}$')][string]$Session = '061000000001',
    [ValidateRange(18100,18999)][int]$ApiPort = 18161,
    [ValidateRange(18100,18999)][int]$ErpPort = 18162,
    [ValidateRange(15100,15999)][int]$WebPort = 15261,
    [ValidateSet('All','ERP','Worker')][string]$Service='All',
    [switch]$Headless,
    [switch]$FixtureLoseAcknowledgement
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
if ($ApiPort -eq $ErpPort) { throw 'La API y el ERP requieren puertos distintos.' }
if ($FixtureLoseAcknowledgement -and ($Service -ne 'ERP' -or $env:PROCURE_PHASE61_SESSION -ne $Session)) {
    throw 'El fallo de acuse se admite solo en el ERP de la sesión de navegador aislada.'
}
$prefix = "integration-$Session"
$database = "procuresphere_test_$Session"
$profile = Join-Path $PgHome "integration/$Session"
$demo = Join-Path $profile 'accounts.json'
$vault = Join-Path $profile 'proof.dpapi'
$python = Join-Path $ProjectRoot 'backend/.venv/Scripts/python.exe'
$backend = Join-Path $ProjectRoot 'backend'
$frontend = Join-Path $ProjectRoot 'frontend'
$names = @('PROCURE_DATABASE_URL','PROCURE_MODE','PROCURE_AUTOMATION','PROCURE_AI','PROCURE_API_PORT',
    'PROCURE_ERP_PORT','PROCURE_HUB_PORT','PROCURE_INTEGRATION_VAULT','PROCURE_ERP_DB','PROCURE_ERP_FAULT','PROCURE_INTEGRATION_WORKER_FAULT')
$old=@{}
foreach ($name in $names) { $old[$name]=[Environment]::GetEnvironmentVariable($name,'Process') }
$lock=Enter-LocalLock
$started=@()
try {
    if ($Service -eq 'All') {
        foreach ($suffix in @('api','web','erp','worker','workflow')) {
            if (Get-LocalProcess "$prefix-$suffix") { throw "La sesión $Session ya tiene procesos." }
        }
        Assert-FreePort $ApiPort
        if (-not $Headless) { Assert-FreePort $WebPort }
    } elseif (Get-LocalProcess "$prefix-$($Service.ToLowerInvariant())") {
        throw "El servicio $Service ya está activo en $Session."
    }
    if ($Service -in @('All','ERP')) { Assert-FreePort $ErpPort }
    [void][IO.Directory]::CreateDirectory($profile)
    if ($Service -eq 'All') {
        Start-PostgresOwned
        Invoke-ProcureDb prepare --database $database --demo $demo
    } elseif (-not (Test-Path -LiteralPath $vault)) {
        throw 'Iniciá primero la sesión de ensayo completa.'
    }
    $env:PROCURE_DATABASE_URL=Invoke-ProcureDb url --database $database
    $env:PROCURE_MODE=''
    $env:PROCURE_AUTOMATION='1'
    $env:PROCURE_AI=''
    $env:PROCURE_API_PORT="$ApiPort"
    $env:PROCURE_ERP_PORT="$ErpPort"
    $env:PROCURE_HUB_PORT="$ApiPort"
    $env:PROCURE_INTEGRATION_VAULT=$vault
    $env:PROCURE_ERP_DB=Join-Path $profile 'erp.sqlite3'
    $env:PROCURE_ERP_FAULT=if ($FixtureLoseAcknowledgement) {'after_commit'} else {''}
    $env:PROCURE_INTEGRATION_WORKER_FAULT=''
    if (-not (Test-Path -LiteralPath $vault)) {
        Push-Location $backend
        try {
            & $python -c "import os; from pathlib import Path; from app.integration.security import create_vault; create_vault(Path(os.environ['PROCURE_INTEGRATION_VAULT']))"
        } finally { Pop-Location }
    }
    if ($Service -in @('All','ERP')) {
        $process = Start-LocalProcess "$prefix-erp" $python $backend @('-m','uvicorn','app.integration.sandbox:app',
            '--host','127.0.0.1','--port',"$ErpPort",'--no-proxy-headers','--no-access-log')
        $started += "$prefix-erp"
        Wait-LocalHealth $process "http://127.0.0.1:$ErpPort/health" "$prefix-erp"
    }
    if ($Service -eq 'All') {
        $process = Start-LocalProcess "$prefix-api" $python $backend @('-m','uvicorn','app.main:app',
            '--host','127.0.0.1','--port',"$ApiPort",'--no-proxy-headers','--no-access-log')
        $started += "$prefix-api"
        Wait-LocalHealth $process "http://127.0.0.1:$ApiPort/api/v1/health" "$prefix-api"
        if (-not $Headless) {
            $null = Start-LocalProcess "$prefix-workflow" $python $backend @('-m','app.automation.worker')
            $started += "$prefix-workflow"
        }
    }
    if ($Service -in @('All','Worker')) {
        $null = Start-LocalProcess "$prefix-worker" $python $backend @('-m','app.integration.worker')
        $started += "$prefix-worker"
    }
    if ($Service -eq 'All' -and -not $Headless) {
        $node=(Get-Command node.exe -ErrorAction Stop).Source
        $process = Start-LocalProcess "$prefix-web" $node $frontend @('node_modules/vite/bin/vite.js','--host','127.0.0.1',
            '--port',"$WebPort",'--strictPort')
        $started += "$prefix-web"
        Wait-LocalHealth $process "http://127.0.0.1:$WebPort" "$prefix-web"
        Write-Host "Candidata http://127.0.0.1:$WebPort · cuentas sintéticas en $demo"
    }
} catch {
    for ($i=$started.Count-1; $i -ge 0; $i--) { Stop-LocalProcess $started[$i] }
    throw
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
    $lock.Dispose()
}
