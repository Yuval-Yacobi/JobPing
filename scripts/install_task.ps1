# Registers JobPing in Windows Task Scheduler: one run every 20 minutes (ADR-004).
#
# Install (run once, from the project folder):
#     powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
# Uninstall:
#     Unregister-ScheduledTask -TaskName JobPing -Confirm:$false
# See it: open "Task Scheduler" from the Start menu → Task Scheduler Library → JobPing

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot                  # the project folder
$python = Join-Path $root ".venv\Scripts\pythonw.exe"     # pythonw = no console window popping up
if (-not (Test-Path $python)) { throw "Virtual environment not found: $python" }

# What to run: "pythonw -m jobping", started inside the project folder.
$action = New-ScheduledTaskAction -Execute $python -Argument "-m jobping" -WorkingDirectory $root

# When: starting in 1 minute, then every 20 minutes.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 20)

# How:
#   StartWhenAvailable      - a run missed while the PC was asleep/off starts as soon as possible
#   MultipleInstances       - never two runs at the same time
#   ExecutionTimeLimit      - stop a run that hangs for 15 minutes
#   ...Batteries            - also run on a laptop that's not plugged in
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName "JobPing" -Force `
    -Description "Checks careers sites for new student jobs (github.com/Yuval-Yacobi/JobPing)" `
    -Action $action -Trigger $trigger -Settings $settings | Out-Null

Write-Host "JobPing task installed: first run in about 1 minute, then every 20 minutes."
