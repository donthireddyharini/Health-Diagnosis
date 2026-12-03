[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogsDir = Join-Path $ProjectDir "logs"
$StartupLog = Join-Path $LogsDir "startup.log"
$FlaskPidFile = Join-Path $LogsDir "backend.pid"
$CfPidFile = Join-Path $LogsDir "cloudflared.pid"

if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
}

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $ts = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
    $line = "$ts [$Level] $Message"
    Add-Content -Path $StartupLog -Value $line -Encoding UTF8
    Write-Output $line
}

function Stop-VerifiedProcess {
    param(
        [int]$ProcessId,
        [string]$ExpectedPattern,
        [string]$Label
    )
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
    if (-not $proc) {
        Write-Log "$Label PID=$ProcessId is not running."
        return $false
    }
    if ($proc.CommandLine -and ($proc.CommandLine -match $ExpectedPattern)) {
        Stop-Process -Id $ProcessId -Force -ErrorAction Stop
        Write-Log "Stopped $Label (PID=$ProcessId)."
        return $true
    } else {
        Write-Log "Refusing to stop PID=$ProcessId ($Label): command line '$($proc.CommandLine)' did not match expected project pattern '$ExpectedPattern'." "WARN"
        return $false
    }
}

Write-Log "=== Health Diagnosis Safe Shutdown Started ==="

# 1. Stop Cloudflare Quick Tunnel processes specifically targeting localhost:5055
$stoppedCfIds = @()
if (Test-Path $CfPidFile) {
    $rawCfPid = (Get-Content $CfPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($rawCfPid -match "^\d+$") {
        if (Stop-VerifiedProcess -ProcessId ([int]$rawCfPid) -ExpectedPattern "cloudflared.*tunnel.*localhost:5055" -Label "cloudflared") {
            $stoppedCfIds += [int]$rawCfPid
        }
    }
    Remove-Item $CfPidFile -Force -ErrorAction SilentlyContinue
}

$cfProcs = Get-CimInstance Win32_Process -Filter "Name = 'cloudflared.exe'" -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -match "tunnel" -and $_.CommandLine -match "localhost:5055"
}
foreach ($p in $cfProcs) {
    if ($stoppedCfIds -notcontains [int]$p.ProcessId) {
        Stop-VerifiedProcess -ProcessId ([int]$p.ProcessId) -ExpectedPattern "localhost:5055" -Label "cloudflared" | Out-Null
    }
}

# 2. Stop Flask backend specifically running app.py for this project
$stoppedFlaskIds = @()
if (Test-Path $FlaskPidFile) {
    $rawFlaskPid = (Get-Content $FlaskPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($rawFlaskPid -match "^\d+$") {
        if (Stop-VerifiedProcess -ProcessId ([int]$rawFlaskPid) -ExpectedPattern "app\.py" -Label "Flask backend") {
            $stoppedFlaskIds += [int]$rawFlaskPid
        }
    }
    Remove-Item $FlaskPidFile -Force -ErrorAction SilentlyContinue
}

$pyProcs = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -match "app\.py"
}
foreach ($p in $pyProcs) {
    if ($stoppedFlaskIds -contains [int]$p.ProcessId) { continue }
    # Verify port 5055 ownership or project path before stopping
    $owns5055 = Get-NetTCPConnection -LocalPort 5055 -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.OwningProcess -eq $p.ProcessId }
    if ($owns5055) {
        Stop-VerifiedProcess -ProcessId ([int]$p.ProcessId) -ExpectedPattern "app\.py" -Label "Flask backend (port 5055)" | Out-Null
    }
}

Write-Log "Safe shutdown complete."
