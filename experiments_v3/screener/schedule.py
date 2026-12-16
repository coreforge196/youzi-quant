"""Manage this project's Windows task under the current user. No elevation or stored password."""
from pathlib import Path
import os,subprocess,sys
BASE=Path(__file__).resolve().parent
SCRIPT=r"""
$ErrorActionPreference = 'Stop'
$name = 'YouziLab_AfterClose_1830_v3'
$root = $env:YOUZI_SCREEN_DIR
$file = Join-Path $root 'screen.py'
$old = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($old -and $old.Actions.WorkingDirectory -ne $root) { throw 'Another folder has this task name. Remove the older registration from that folder first.' }
if ($env:YOUZI_ACTION -eq 'remove') {
  if ($old) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
  Write-Output 'Schedule removed. No data deleted.'
  exit 0
}
if ($old) { Write-Output 'Already installed.'; exit 0 }
$arg = '-X utf8 "' + $file + '" --scheduled'
$action = New-ScheduledTaskAction -Execute $env:YOUZI_PYTHON -Argument $arg -WorkingDirectory $root
$minute = [DateTimeOffset]::Parse('2026-01-01T18:30:00+08:00').LocalDateTime.Minute
$first = (Get-Date).Date.AddMinutes($minute)
$trigger = New-ScheduledTaskTrigger -Once -At $first -RepetitionInterval (New-TimeSpan -Hours 1)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$owner = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$opts = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $owner -Settings $opts -Description 'YouziLab research screen. Beijing 18:30 plus retries and morning catch-up.' | Out-Null
Write-Output 'Schedule installed. No broker connection.'
"""
if __name__=='__main__':
    if os.name!='nt' or sys.argv[1:] not in (['install'],['remove']):sys.exit('Windows only: schedule.py install or remove')
    exe=Path(sys.executable).with_name('pythonw.exe')
    env=dict(os.environ,YOUZI_PYTHON=str(exe if exe.exists() else sys.executable),YOUZI_SCREEN_DIR=str(BASE),YOUZI_ACTION=sys.argv[1])
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',SCRIPT],check=True,env=env)
