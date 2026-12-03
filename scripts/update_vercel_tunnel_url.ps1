[CmdletBinding()]
param(
    [switch]$Yes
)

$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$UrlFile = Join-Path $ProjectDir "current_cloudflare_url.txt"

if (-not (Test-Path $UrlFile)) {
    throw "URL file not found: $UrlFile. Start the backend and Cloudflare tunnel first."
}

$rawLines = Get-Content $UrlFile -ErrorAction Stop | Where-Object { $_.Trim() -ne "" }
$tunnelUrl = $null
$apiUrl = $null
foreach ($line in $rawLines) {
    if ($line -match "^TUNNEL_URL=(.+)$") {
        $tunnelUrl = $Matches[1].Trim().TrimEnd("/")
    } elseif ($line -match "^API_URL=(.+)$") {
        $apiUrl = $Matches[1].Trim().TrimEnd("/")
    } elseif (-not $tunnelUrl -and $line -match "^https://[a-z0-9-]+\.trycloudflare\.com") {
        $tunnelUrl = $line.Trim().TrimEnd("/")
    }
}

if (-not $apiUrl -and $tunnelUrl) {
    $apiUrl = "$tunnelUrl/api"
}
if (-not $apiUrl) {
    throw "Could not parse a valid Cloudflare URL from $UrlFile."
}

Write-Host "Checking live tunnel health: $apiUrl/health" -ForegroundColor Cyan
try {
    $healthResp = Invoke-WebRequest -Uri "$apiUrl/health" -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
    if ($healthResp.StatusCode -ne 200) {
        throw "Unexpected HTTP status $($healthResp.StatusCode)"
    }
    Write-Host "Tunnel health OK (HTTP 200)." -ForegroundColor Green
} catch {
    throw "Live tunnel $apiUrl/health is unreachable ($($_.Exception.Message)). Will not update Vercel to a broken URL."
}

$vercelCmd = Get-Command vercel -ErrorAction SilentlyContinue
if (-not $vercelCmd) {
    throw "Vercel CLI is not installed or not on PATH."
}

function Invoke-VercelSafe {
    param([string[]]$CliArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & vercel @CliArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    return [pscustomobject]@{
        ExitCode = $code
        Output   = $output
    }
}

Push-Location $ProjectDir
try {
    $whoRes = Invoke-VercelSafe -CliArgs @("whoami")
    if ($whoRes.ExitCode -ne 0) {
        throw "Vercel CLI is not authenticated. Run 'vercel login' first."
    }
    $accountName = ($whoRes.Output | ForEach-Object { "$_".Trim() } | Where-Object { $_ -and $_ -notmatch "^Vercel CLI" } | Select-Object -Last 1)
    Write-Host "Authenticated Vercel account: $accountName"

    # Inspect current REACT_APP_API_URL without exposing other secrets
    $tmpPull = Join-Path $ProjectDir ".vercel.check.tmp"
    $existingApiUrl = $null
    try {
        $null = Invoke-VercelSafe -CliArgs @("env", "pull", "--environment=production", $tmpPull)
        if (Test-Path $tmpPull) {
            $matchLine = Get-Content $tmpPull | Where-Object { $_ -match "^REACT_APP_API_URL=" } | Select-Object -First 1
            if ($matchLine -match '^REACT_APP_API_URL="?(.*?)"?$') {
                $existingApiUrl = $Matches[1]
            }
        }
    } finally {
        if (Test-Path $tmpPull) { Remove-Item $tmpPull -Force -ErrorAction SilentlyContinue }
    }

    Write-Host ""
    Write-Host "Current Vercel Production REACT_APP_API_URL : $existingApiUrl"
    Write-Host "New Backend API URL                         : $apiUrl"
    Write-Host ""

    if (-not $Yes) {
        $confirm = Read-Host "Update Vercel Production REACT_APP_API_URL and redeploy existing project? (y/N)"
        if ($confirm -notin @("y", "Y", "yes", "YES")) {
            Write-Host "Cancelled. No changes made to Vercel." -ForegroundColor Yellow
            exit 0
        }
    }

    if ($existingApiUrl -ne $apiUrl) {
        Write-Host "Updating REACT_APP_API_URL in Vercel Production..."
        $updRes = Invoke-VercelSafe -CliArgs @("env", "update", "REACT_APP_API_URL", "production", "--value", $apiUrl, "--yes", "--non-interactive")
        if ($updRes.ExitCode -ne 0) {
            # Fallback to add if variable did not exist yet
            $addRes = Invoke-VercelSafe -CliArgs @("env", "add", "REACT_APP_API_URL", "production", "--value", $apiUrl, "--yes", "--non-interactive")
            if ($addRes.ExitCode -ne 0) {
                throw "Failed updating REACT_APP_API_URL: $($updRes.Output -join "`n") $($addRes.Output -join "`n")"
            }
        }
        Write-Host "Updated REACT_APP_API_URL cleanly." -ForegroundColor Green
    } else {
        Write-Host "REACT_APP_API_URL already matches $apiUrl; proceeding to redeploy." -ForegroundColor Cyan
    }

    Write-Host "Triggering Vercel production deployment (existing linked project)..."
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & vercel deploy --prod --yes --non-interactive
        $depCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($depCode -ne 0) {
        throw "Vercel production deployment failed with exit code $depCode."
    }
} finally {
    Pop-Location
}
