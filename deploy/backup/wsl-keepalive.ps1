# Keeps the WSL distro running with no terminal open, so its systemd timers (planethack-backup) and sshd stay up.
# WSL stops a distro a few seconds after its last wsl.exe client exits; linger and systemd do not keep it up.
# The task holds one hidden wsl.exe running `sleep infinity` in the distro, from the user's logon on, and checks
# every 5 minutes that it still runs.
#
# Run it from WSL (no admin needed; it registers a task for the Windows user that runs it):
#   cd ~/tuna-starlink-app && powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w deploy/backup/wsl-keepalive.ps1)"
# (-File, not -Command -: PowerShell reads stdin line by line and breaks the if/else blocks)
# If the task is already registered with this action it is left as it is, and it is started if it is not running.
$ErrorActionPreference = 'Stop'
$Distro = 'Ubuntu'
$name = "WSL keep-alive ($Distro)"
$user = "$env:USERDOMAIN\$env:USERNAME"
$exe = 'C:\Windows\System32\conhost.exe'
$arg = "--headless C:\Windows\System32\wsl.exe -d $Distro --exec /usr/bin/sleep infinity"

$t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($t -and $t.Actions[0].Execute -eq $exe -and $t.Actions[0].Arguments -eq $arg) {
  "already registered: $name"
} else {
  $action = New-ScheduledTaskAction -Execute $exe -Argument $arg
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
  $trigger.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)).Repetition
  $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
  $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $name -Force -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Keeps the $Distro WSL distro running so its systemd timers and sshd stay up with no terminal open." | Out-Null
  "registered: $name for $user"
}
if ((Get-ScheduledTask -TaskName $name).State -ne 'Running') { Start-ScheduledTask -TaskName $name; Start-Sleep 5 }
"state: " + (Get-ScheduledTask -TaskName $name).State
