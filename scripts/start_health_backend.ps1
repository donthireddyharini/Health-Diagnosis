[CmdletBinding()]
param(
    [int]$FlaskTimeoutSeconds = 60,
    [int]$TunnelTimeoutSeconds = 45,
    [switch]$NoNotification
)

$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogsDir = Join-Path $ProjectDir "logs"
$StartupLog = Join-Path $LogsDir "startup.log"
$FlaskOutLog = Join-Path $LogsDir "flask_stdout.log"
$FlaskErrLog = Join-Path $LogsDir "flask_stderr.log"
$FlaskPidFile = Join-Path $LogsDir "backend.pid"
$CfOutLog = Join-Path $LogsDir "cloudflared_stdout.log"
$CfErrLog = Join-Path $LogsDir "cloudflared_stderr.log"
$CfPidFile = Join-Path $LogsDir "cloudflared.pid"
$UrlOutputFile = Join-Path $ProjectDir "current_cloudflare_url.txt"
$LockFile = Join-Path $LogsDir "startup.lock"

$TargetPort = 5055
$LocalHealthUrl = "http://127.0.0.1:$TargetPort/api/health"

if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
}

function Write-Log {
    param(
        [string]$Message,
        [ValidateSet("INFO", "WARN", "ERROR")]
        [string]$Level = "INFO"
    )
    $ts = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
    $line = "$ts [$Level] $Message"
    Add-Content -Path $StartupLog -Value $line -Encoding UTF8
    Write-Output $line
}

function Read-SharedText {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return "" }
    $fs = $null
    $sr = $null
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $sr = New-Object System.IO.StreamReader($fs, [System.Text.Encoding]::UTF8, $true)
        return $sr.ReadToEnd()
    } catch {
        return ""
    } finally {
        if ($sr) { $sr.Dispose() }
        if ($fs) { $fs.Dispose() }
    }
}

function Resolve-PythonExe {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $candidates = @(
        "C:\Users\donth_\AppData\Local\Programs\Python\Python313\python.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe")
    )
    foreach ($p in $candidates) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    throw "Python executable not found on PATH or standard install locations."
}

function Resolve-CloudflaredExe {
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $candidates = @(
        "C:\Program Files (x86)\cloudflared\cloudflared.exe",
        "C:\Program Files\cloudflared\cloudflared.exe",
        (Join-Path $env:LOCALAPPDATA "cloudflared\cloudflared.exe")
    )
    foreach ($p in $candidates) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    throw "cloudflared.exe not found on PATH or standard install locations."
}

function Test-Http200 {
    param([string]$Url, [int]$TimeoutSec = 5)
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Get-ListeningPidOnPort {
    param([int]$Port)
    try {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop | Select-Object -First 1
        if ($conn) { return [int]$conn.OwningProcess }
    } catch {
        $lines = netstat -ano | Select-String "LISTENING" | Select-String ":$Port\s+"
        foreach ($m in $lines) {
            $parts = ($m.Line -replace "\s+", " ").Trim().Split(" ")
            if ($parts.Length -ge 5) {
                return [int]$parts[-1]
            }
        }
    }
    return $null
}

function Get-ProcessCmdLine {
    param([int]$ProcessId)
    try {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
        return $p.CommandLine
    } catch {
        return $null
    }
}

function Get-ExistingTunnelProcesses {
    try {
        return Get-CimInstance Win32_Process -Filter "Name = 'cloudflared.exe'" -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -match "tunnel" -and $_.CommandLine -match "localhost:5055"
        }
    } catch {
        return @()
    }
}

function Get-QuickTunnelUrlFromMetrics {
    foreach ($mPort in 20241..20248) {
        try {
            $r = Invoke-RestMethod -Uri "http://127.0.0.1:$mPort/quicktunnel" -TimeoutSec 2 -ErrorAction Stop
            if ($r -and $r.hostname) {
                return ("https://" + $r.hostname.Trim())
            }
        } catch {
        }
    }
    return $null
}

function Save-CurrentTunnelUrl {
    param([string]$TunnelUrl)
    $cleanTunnel = $TunnelUrl.Trim().TrimEnd("/")
    $apiUrl = "$cleanTunnel/api"
    $ts = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
    $content = @(
        "TUNNEL_URL=$cleanTunnel"
        "API_URL=$apiUrl"
        "UPDATED_AT=$ts"
    ) -join [Environment]::NewLine
    [System.IO.File]::WriteAllText($UrlOutputFile, $content + [Environment]::NewLine, [System.Text.Encoding]::UTF8)
    return $apiUrl
}

function Show-TunnelToast {
    param([string]$TunnelUrl, [string]$ApiUrl)
    if ($NoNotification) { return }
    if (-not [Environment]::UserInteractive) { return }
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        Add-Type -AssemblyName System.Drawing -ErrorAction Stop
        $icon = New-Object System.Windows.Forms.NotifyIcon
        $icon.Icon = [System.Drawing.SystemIcons]::Information
        $icon.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Info
        $icon.BalloonTipTitle = "Health Diagnosis Backend Active"
        $icon.BalloonTipText = "Tunnel: $TunnelUrl`nAPI: $ApiUrl`nSaved to current_cloudflare_url.txt"
        $icon.Visible = $true
        $icon.ShowBalloonTip(6000)
        Start-Sleep -Milliseconds 1500
        $icon.Dispose()
    } catch {
        Write-Log "Desktop notification skipped: $($_.Exception.Message)" "WARN"
    }
}

# Single-instance startup mutex/lock to avoid race conditions if triggered multiple times at login
$lockStream = $null
try {
    $lockStream = [System.IO.File]::Open($LockFile, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
} catch {
    Write-Log "Another startup instance is already running; exiting cleanly." "WARN"
    exit 0
}

try {
    Write-Log "=== Health Diagnosis Startup Automation Started ==="

    $pythonExe = Resolve-PythonExe
    $cloudflaredExe = Resolve-CloudflaredExe
    Write-Log "Verified binaries: python=$pythonExe | cloudflared=$cloudflaredExe"

    # ── Step 1: Ensure Flask Backend on port 5055 ────────────────────────────────
    $flaskPid = $null
    $existingPortPid = Get-ListeningPidOnPort -Port $TargetPort
    if ($existingPortPid) {
        $cmdLine = Get-ProcessCmdLine -ProcessId $existingPortPid
        if ((Test-Http200 -Url $LocalHealthUrl -TimeoutSec 5) -or ($cmdLine -and $cmdLine -like "*app.py*")) {
            $flaskPid = $existingPortPid
            Set-Content -Path $FlaskPidFile -Value $flaskPid -Encoding ASCII
            Write-Log "Flask backend is already running on port $TargetPort (PID=$flaskPid). Skipping duplicate start."
        } else {
            Write-Log "Port $TargetPort is occupied by an unrelated process (PID=$existingPortPid, Cmd='$cmdLine'). Aborting without stopping it." "ERROR"
            exit 1
        }
    } else {
        Write-Log "Starting Flask backend on port $TargetPort (SKIP_MODEL_PRELOAD=1)..."
        $prevPort = $env:PORT
        $prevSkip = $env:SKIP_MODEL_PRELOAD
        try {
            $env:PORT = "$TargetPort"
            $env:SKIP_MODEL_PRELOAD = "1"
            $flaskProc = Start-Process -FilePath $pythonExe `
                -ArgumentList @("-u", "app.py") `
                -WorkingDirectory $ProjectDir `
                -WindowStyle Hidden `
                -RedirectStandardOutput $FlaskOutLog `
                -RedirectStandardError $FlaskErrLog `
                -PassThru
        } finally {
            if ($null -eq $prevPort) { Remove-Item Env:PORT -ErrorAction SilentlyContinue } else { $env:PORT = $prevPort }
            if ($null -eq $prevSkip) { Remove-Item Env:SKIP_MODEL_PRELOAD -ErrorAction SilentlyContinue } else { $env:SKIP_MODEL_PRELOAD = $prevSkip }
        }

        $flaskPid = $flaskProc.Id
        Set-Content -Path $FlaskPidFile -Value $flaskPid -Encoding ASCII
        Write-Log "Spawned Flask process PID=$flaskPid; waiting for $LocalHealthUrl..."

        $deadline = (Get-Date).AddSeconds($FlaskTimeoutSeconds)
        $flaskReady = $false
        while ((Get-Date) -lt $deadline) {
            if ($flaskProc.HasExited) {
                Write-Log "Flask process PID=$flaskPid exited early with code $($flaskProc.ExitCode). Check logs/flask_stderr.log." "ERROR"
                exit 1
            }
            if (Test-Http200 -Url $LocalHealthUrl -TimeoutSec 3) {
                $flaskReady = $true
                break
            }
            Start-Sleep -Milliseconds 750
        }

        if (-not $flaskReady) {
            Write-Log "Timed out waiting for Flask /api/health on port $TargetPort after ${FlaskTimeoutSeconds}s." "ERROR"
            exit 1
        }
        Write-Log "Flask /api/health responded HTTP 200 OK (PID=$flaskPid)."
    }

    # ── Step 2: Ensure Cloudflare Quick Tunnel connected to localhost:5055 ──────
    $tunnelUrl = $null
    $existingCf = @(Get-ExistingTunnelProcesses)
    if ($existingCf.Count -gt 0) {
        $cfPid = [int]$existingCf[0].ProcessId
        Set-Content -Path $CfPidFile -Value $cfPid -Encoding ASCII
        $existingUrl = Get-QuickTunnelUrlFromMetrics
        if ($existingUrl -and (Test-Http200 -Url "$existingUrl/api/health" -TimeoutSec 8)) {
            $tunnelUrl = $existingUrl
            Write-Log "Cloudflare tunnel already running and healthy (PID=$cfPid): $tunnelUrl"
        } elseif ($existingUrl) {
            Write-Log "Cloudflare process PID=$cfPid exists ($existingUrl) but public /api/health failed. Please run stop_health_backend.ps1 to recycle stale tunnel; not killing existing process automatically." "WARN"
            exit 1
        } else {
            Write-Log "Cloudflare process PID=$cfPid already running on localhost:$TargetPort; metrics endpoint unreachable. Skipping duplicate launch." "WARN"
            exit 0
        }
    } else {
        Write-Log "Starting Cloudflare Quick Tunnel -> http://localhost:$TargetPort..."
        $cfProc = Start-Process -FilePath $cloudflaredExe `
            -ArgumentList @("tunnel", "--url", "http://localhost:$TargetPort") `
            -WorkingDirectory $ProjectDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $CfOutLog `
            -RedirectStandardError $CfErrLog `
            -PassThru

        Set-Content -Path $CfPidFile -Value $cfProc.Id -Encoding ASCII
        Write-Log "Spawned cloudflared process PID=$($cfProc.Id); waiting for trycloudflare URL..."

        $cfDeadline = (Get-Date).AddSeconds($TunnelTimeoutSeconds)
        while ((Get-Date) -lt $cfDeadline) {
            if ($cfProc.HasExited) {
                Write-Log "cloudflared exited prematurely with code $($cfProc.ExitCode). Check logs/cloudflared_stderr.log." "ERROR"
                exit 1
            }

            $errText = Read-SharedText -Path $CfErrLog
            $outText = Read-SharedText -Path $CfOutLog
            $combined = "$errText`n$outText"
            $urlMatches = [regex]::Matches($combined, "https://[a-z0-9-]+\.trycloudflare\.com")
            if ($urlMatches.Count -gt 0) {
                $tunnelUrl = $urlMatches[$urlMatches.Count - 1].Value
                break
            }

            $metricsUrl = Get-QuickTunnelUrlFromMetrics
            if ($metricsUrl) {
                $tunnelUrl = $metricsUrl
                break
            }
            Start-Sleep -Milliseconds 750
        }

        if (-not $tunnelUrl) {
            Write-Log "Failed to capture trycloudflare.com URL within ${TunnelTimeoutSeconds}s. Check logs/cloudflared_stderr.log." "ERROR"
            exit 1
        }

        Write-Log "Captured Quick Tunnel URL: $tunnelUrl. Waiting for public /api/health..."
        $pubReady = $false
        $pubDeadline = (Get-Date).AddSeconds(30)
        while ((Get-Date) -lt $pubDeadline) {
            if (Test-Http200 -Url "$tunnelUrl/api/health" -TimeoutSec 6) {
                $pubReady = $true
                break
            }
            Start-Sleep -Seconds 2
        }

        if (-not $pubReady) {
            Write-Log "Public tunnel $tunnelUrl/api/health did not return HTTP 200 within 30s." "ERROR"
            exit 1
        }
    }

    $apiUrl = Save-CurrentTunnelUrl -TunnelUrl $tunnelUrl
    Write-Log "PUBLIC TUNNEL READY -> Tunnel: $tunnelUrl | API: $apiUrl"
    Write-Log "Saved active URL to $UrlOutputFile"
    Show-TunnelToast -TunnelUrl $tunnelUrl -ApiUrl $apiUrl
    Write-Log "Startup complete. Both Flask and cloudflared remain running independently."
    exit 0
} finally {
    if ($lockStream) {
        $lockStream.Dispose()
    }
    Remove-Item $LockFile -Force -ErrorAction SilentlyContinue
}
