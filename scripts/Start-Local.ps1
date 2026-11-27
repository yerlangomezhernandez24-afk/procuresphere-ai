#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidateSet('All', 'Backend', 'Frontend', 'Worker')][string]$Service = 'All',
    [ValidateRange(1024, 65535)][int]$ApiPort = 8107,
    [ValidateRange(1024, 65535)][int]$WebPort = 5277,
    [string]$DatabasePath,
    [switch]$Legacy,
    [switch]$EnableAutomation,
    [switch]$EnableAI
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Local-Processes.ps1')
. (Join-Path $PSScriptRoot 'Local-Postgres.ps1')
if ($DatabasePath -and -not $Legacy) { throw 'DatabasePath corresponde al modo explícito de Fase 0 (-Legacy).' }
if ($ApiPort -eq $WebPort) { throw 'Los puertos de la API y la web deben ser distintos.' }
$backend = Join-Path $ProjectRoot 'backend'
$frontend = Join-Path $ProjectRoot 'frontend'
$python = Join-Path $backend '.venv/Scripts/python.exe'
$startBackend = $Service -in @('All','Backend')
$startFrontend = $Service -in @('All','Frontend')
$startWorker = ($EnableAutomation -and $startBackend) -or $Service -eq 'Worker'
if ($EnableAI -and -not $startWorker) { throw 'La observación de Ollama requiere el worker de automatización.' }
if ($Legacy -and $startWorker) { throw 'La automatización requiere PostgreSQL.' }
if ($Service -eq 'Worker' -and -not $EnableAutomation) { throw 'Para iniciar el worker, usá -EnableAutomation.' }
$apiUrl = "http://127.0.0.1:$ApiPort"
$webUrl = "http://127.0.0.1:$WebPort"
$savedDb = $env:PROCURE_DB
$savedPort = $env:PROCURE_API_PORT
$savedMode = $env:PROCURE_MODE
$savedAutomation = $env:PROCURE_AUTOMATION
$savedAI = $env:PROCURE_AI
$savedUrl = $env:PROCURE_DATABASE_URL
$lock = Enter-LocalLock
$started = @()
try {
    if ($startBackend) {
        if (Get-LocalProcess 'backend') { throw 'El backend del proyecto ya está iniciado.' }
        if (-not (Test-Path -LiteralPath $python)) { throw 'Ejecutá primero Install-Local.ps1.' }
        Assert-FreePort $ApiPort
    }
    if ($startFrontend) {
        if (Get-LocalProcess 'frontend') { throw 'El frontend del proyecto ya está iniciado.' }
        if (-not (Test-Path -LiteralPath (Join-Path $frontend 'node_modules/vite/bin/vite.js'))) {
            throw 'Ejecutá primero Install-Local.ps1.'
        }
        $node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
        Assert-FreePort $WebPort
    }
    if ($DatabasePath) { $env:PROCURE_DB = [IO.Path]::GetFullPath($DatabasePath, $ProjectRoot) }
    if ($startWorker -and (Get-LocalProcess 'worker')) { throw 'El worker del proyecto ya está iniciado.' }
    $env:PROCURE_AUTOMATION = if ($startWorker) { '1' } else { $null }
    $env:PROCURE_AI = if ($EnableAI) { '1' } else { $null }
    $env:PROCURE_API_PORT = "$ApiPort"
    if ($startBackend) {
        if ($Legacy) {
            $env:PROCURE_DATABASE_URL = $null
            $env:PROCURE_MODE = 'legacy'
        } else {
            $env:PROCURE_MODE = $null
            if (-not $env:PROCURE_DATABASE_URL) {
                Start-PostgresOwned
                $env:PROCURE_DATABASE_URL = Invoke-ProcureDb url
            }
        }
        $process = Start-LocalProcess 'backend' $python $backend @(
            '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$ApiPort", '--no-access-log', '--no-proxy-headers'
        )
        $started += 'backend'
        Wait-LocalHealth $process "$apiUrl/api/v1/health" 'backend'
        Write-Host "API disponible en $apiUrl/api/v1/status"
    }
    if ($startWorker) {
        if (-not $env:PROCURE_DATABASE_URL) {
            Start-PostgresOwned
            $env:PROCURE_DATABASE_URL = Invoke-ProcureDb url
        }
        $worker = Start-LocalProcess 'worker' $python $backend @('-m', 'app.automation.worker')
        $started += 'worker'
        Write-Host "Worker local iniciado ($($worker.Id))."
    }
    if ($startFrontend) {
        $process = Start-LocalProcess 'frontend' $node $frontend @(
            'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', "$WebPort", '--strictPort'
        )
        $started += 'frontend'
        Wait-LocalHealth $process $webUrl 'frontend'
        Write-Host "Aplicación disponible en $webUrl"
    }
} catch {
    foreach ($name in $started) { Stop-LocalProcess $name }
    throw
} finally {
    $env:PROCURE_DB = $savedDb
    $env:PROCURE_API_PORT = $savedPort
    $env:PROCURE_MODE = $savedMode
    $env:PROCURE_AUTOMATION = $savedAutomation
    $env:PROCURE_AI = $savedAI
    $env:PROCURE_DATABASE_URL = $savedUrl
    $lock.Dispose()
}

