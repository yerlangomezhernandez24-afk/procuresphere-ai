$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimePath = Join-Path $ProjectRoot '.runtime'
$StatePath = Join-Path $RuntimePath 'processes'

function Enter-LocalLock {
    [void][IO.Directory]::CreateDirectory($StatePath)
    $path = Join-Path $StatePath 'manager.lock'
    try {
        return [IO.File]::Open($path, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw 'Ya hay una operación de arranque o detención en curso.'
    }
}

function Get-ProcessRecordPath([string]$Name) {
    Join-Path $StatePath "$Name.json"
}

function Get-LocalProcess([string]$Name) {
    $path = Get-ProcessRecordPath $Name
    if (-not (Test-Path -LiteralPath $path)) { return }
    $record = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks -eq [long]$record.ticks -and
        $process.Path -eq $record.path) {
        return $process
    }
}

function Stop-LocalProcess([string]$Name) {
    $process = Get-LocalProcess $Name
    if ($process) {
        & taskkill.exe /PID $process.Id /T /F | Out-Null
        if ($LASTEXITCODE -ne 0 -and -not $process.HasExited) {
            throw "No se pudo detener $Name (PID $($process.Id))."
        }
        Write-Host "Detenido $Name."
    }
    $path = Get-ProcessRecordPath $Name
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
}

function Assert-FreePort([int]$Port) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
    } catch {
        throw "El puerto $Port no está disponible en 127.0.0.1."
    } finally {
        $listener.Stop()
    }
}

function Start-LocalProcess([string]$Name, [string]$Executable, [string]$Directory, [string[]]$Arguments) {
    $launch = @{
        FilePath = $Executable
        ArgumentList = $Arguments
        WorkingDirectory = $Directory
        RedirectStandardOutput = Join-Path $RuntimePath "$Name.out.log"
        RedirectStandardError = Join-Path $RuntimePath "$Name.err.log"
        WindowStyle = 'Hidden'
        PassThru = $true
    }
    $process = Start-Process @launch
    try {
        @{ id = $process.Id; ticks = $process.StartTime.ToUniversalTime().Ticks.ToString()
            path = (Get-Item -LiteralPath $Executable).FullName } | ConvertTo-Json -Compress |
            Set-Content -LiteralPath (Get-ProcessRecordPath $Name)
    } catch {
        if (-not $process.HasExited) { & taskkill.exe /PID $process.Id /T /F | Out-Null }
        throw
    }
    return $process
}

function Wait-LocalHealth([Diagnostics.Process]$Process, [string]$Url, [string]$ServiceName) {
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ([DateTime]::UtcNow -lt $deadline -and -not $Process.HasExited) {
        try {
            $reply = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -SkipHttpErrorCheck -NoProxy
            if ($reply.StatusCode -eq 200) { return }
        } catch {
            # El proceso puede estar inicializando el esquema o el servidor.
        }
        Start-Sleep -Milliseconds 250
    }
    throw "No respondió $Url. Revisá .runtime/$ServiceName.err.log."
}

