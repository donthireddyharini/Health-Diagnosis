[CmdletBinding()]
param(
    [string]$TaskName = "HealthDiagnosisBackendStartup"
)

$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$StartupScript = Join-Path $ProjectDir "scripts\start_health_backend.ps1"

if (-not (Test-Path $StartupScript)) {
    throw "Startup script not found at $StartupScript"
}

$psExe = (Get-Command powershell.exe).Source
$argString = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartupScript`""

$action = New-ScheduledTaskAction -Execute $psExe -Argument $argString -WorkingDirectory $ProjectDir
$userId = if ($env:USERDOMAIN) { "$($env:USERDOMAIN)\$($env:USERNAME)" } else { $env:USERNAME }

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $userId
# Delay slightly after user logon so network/Wi-Fi is initialized before cloudflared connects
$trigger.Delay = "PT15S"

$principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 2 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Automatically starts Health Diagnosis Flask backend (port 5055) and Cloudflare Quick Tunnel at Windows user login." `
    -Force | Out-Null

Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName, State, @{N='Author';E={$_.Author}}, @{N='Principal';E={$_.Principal.UserId}} | Format-List
Get-ScheduledTaskInfo -TaskName $TaskName | Format-List
