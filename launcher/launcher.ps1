# ai-trader launcher: start, stop, restart or show the status of the services.
#   start    OpenD (if not running), broker gateway, guard, backend; opens the meeting room
#   stop     guard, backend and broker gateway (OpenD is left running)
#   restart  stop, then start
#   status   what is running
# Run through ai-trader.bat, or: powershell -File launcher\launcher.ps1 start
param([ValidateSet("start", "stop", "restart", "status")][string]$Action = "start")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$OpenD = Join-Path $env:APPDATA "moomoo_OpenD\moomoo_OpenD.exe"
$Url = "http://127.0.0.1:8000"
$Data = Join-Path $Root "data"
# Touched by the guard loop every round (guard/health.py).
$Heartbeat = Join-Path ([IO.Path]::GetTempPath()) "ai-trader-guard-heartbeat"
# numpy reserves memory for every CPU thread in each of our processes (about 380 MB
# each on 12 threads); the services do no heavy maths, so one thread is enough.
$env:OPENBLAS_NUM_THREADS = "1"

function Test-Port([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Wait-For([string]$Name, [scriptblock]$Ready, [int]$Seconds) {
    $until = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $until) {
        if (& $Ready) { Write-Host "  ${Name}: up"; return }
        Start-Sleep -Seconds 1
    }
    throw "$Name did not come up within $Seconds s; see the logs in $Data"
}

function Start-Hidden([string]$Name, [string[]]$Arguments) {
    $log = Join-Path $Data ("{0}-{1}.log" -f $Name, (Get-Date -Format "yyyyMMdd-HHmmss"))
    Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $Root `
        -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    Write-Host "  $Name started, log $log"
}

function Stop-Port([int]$Port, [string]$Name) {
    $owners = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($id in $owners) {
        & taskkill /PID $id /T /F | Out-Null
        Write-Host "  $Name stopped (pid $id)"
    }
}

# The guard has no port, so it is found by its command line. The venv python
# starts the real one as a child; only the parent, which taskkill /T needs, is
# returned.
function Get-Guard {
    $found = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
            Where-Object {
                $_.CommandLine -match '\s-m\s+guard\s*$' -and
                $_.CommandLine -like "*$Root\*"
            })
    $ids = @($found | ForEach-Object { $_.ProcessId })
    $found | Where-Object { $ids -notcontains $_.ParentProcessId }
}

function Test-Guard {
    if (-not (Get-Guard) -or -not (Test-Path $Heartbeat)) { return $false }
    ((Get-Date) - (Get-Item $Heartbeat).LastWriteTime).TotalSeconds -le 120
}

function Stop-Guard {
    foreach ($process in @(Get-Guard)) {
        & taskkill /PID $process.ProcessId /T /F | Out-Null
        Write-Host "  guard stopped (pid $($process.ProcessId))"
    }
}

function Show-Status {
    foreach ($row in @(
            @("OpenD", 11111), @("broker read-only", 8765),
            @("broker trading", 8766), @("backend", 8000))) {
        $state = if (Test-Port $row[1]) { "up" } else { "DOWN" }
        Write-Host ("  {0,-17} port {1,-6} {2}" -f $row[0], $row[1], $state)
    }
    $state = if (Test-Guard) { "up" } else { "DOWN (no automatic stops)" }
    Write-Host ("  {0,-17} {1,-11} {2}" -f "guard", "", $state)
}

function Start-All {
    New-Item -ItemType Directory -Force $Data | Out-Null
    if (-not (Test-Port 11111)) {
        if (-not (Test-Path $OpenD)) { throw "moomoo OpenD not found at $OpenD" }
        Start-Process -FilePath $OpenD
        Write-Host "  OpenD started; log in to it if it asks"
        Wait-For "OpenD" { Test-Port 11111 } 180
    }
    if (-not (Test-Port 8766)) {
        Start-Hidden "broker" @("-m", "mcp_servers.broker")
        Wait-For "broker" { (Test-Port 8765) -and (Test-Port 8766) } 60
    }
    if (-not (Test-Guard)) {
        Stop-Guard  # one that hangs would block or double the new one
        Remove-Item $Heartbeat -ErrorAction SilentlyContinue
        Start-Hidden "guard" @("-m", "guard")
        Wait-For "guard" { Test-Guard } 90
    }
    if (-not (Test-Port 8000)) {
        Start-Hidden "backend" @("-m", "backend")
        Wait-For "backend" {
            try { (Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
            catch { $false }
        } 120
    }
    Start-Process $Url
}

switch ($Action) {
    "start" { Start-All }
    "stop" { Stop-Guard; Stop-Port 8000 "backend"; Stop-Port 8766 "broker" }
    "restart" {
        Stop-Guard; Stop-Port 8000 "backend"; Stop-Port 8766 "broker"
        Start-Sleep -Seconds 2
        Start-All
    }
}
Write-Host "Status:"
Show-Status
