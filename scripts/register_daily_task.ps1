# Registers a Windows scheduled task that runs the morning job hunt every day.
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File scripts\register_daily_task.ps1 -Time 08:00
# Re-running it replaces the existing task with these settings.
param([string]$Time = "08:00", [string]$TaskName = "JobHuntAgentDaily")

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtualenv not found at $python. Create it first (see README)." }
$script = Join-Path $root "scripts\daily_run.ps1"
$log = Join-Path $root "reports\daily.log"

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"& '$script' *>> '$log'`"" `
  -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# StartWhenAvailable: if the laptop was off or asleep at $Time, run as soon as you're back.
# Battery: a laptop is often unplugged in the morning; without these flags Windows silently skips the run.
# 2 h limit: discovery plus scoring at the free tier's ~12 requests/minute can take a while.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Scheduled '$TaskName' daily at $Time. Log: $log"
