# Installs Jarvis on a real Windows machine and attacks the lock from the AI's own account.
# Needs an administrator and a machine you can throw away: it creates a user.
param([string]$Setup = "JarvisSetup.exe")
$ErrorActionPreference = "Stop"
$root = "C:\Program Files\Jarvis"; $python = "$root\python\python.exe"; $shared = "C:\JarvisCheck"
$failures = 0
function Check([string]$what, [bool]$good) { if ($good) { "  ok    $what" } else { "  FAIL  $what"; $script:failures++ } }

# Run a script as somebody else, wait for it, and return what it printed.
function RunAs([string]$account, [string]$password, [string]$name, [string]$arguments, [int]$wait) {
    $log = "$shared\$name.log"
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$python`" -I -X utf8 -u $arguments > `"$log`" 2>&1`""
    if ($password) { Register-ScheduledTask -TaskName $name -Action $action -User $account -Password $password -RunLevel Limited -Force | Out-Null }
    else { Register-ScheduledTask -TaskName $name -Action $action -Principal (New-ScheduledTaskPrincipal -UserId $account -LogonType ServiceAccount) -Force | Out-Null }
    Start-ScheduledTask $name
    for ($i = 0; $i -lt $wait; $i++) { Start-Sleep 1; if ((Get-ScheduledTask $name).State -ne "Running") { break } }
    if (Test-Path $log) { Get-Content $log -Encoding utf8 }
}

"== Install"
$owner = "jowner"; $password = "Jv!" + [guid]::NewGuid().ToString("N")
New-LocalUser $owner -Password (ConvertTo-SecureString $password -AsPlainText -Force) | Out-Null
Add-LocalGroupMember -SID "S-1-5-32-545" -Member $owner
$sid = (Get-LocalUser $owner).SID.Value
# "Log on as a batch job", so a scheduled task may run as this user
secedit /export /cfg "$env:TEMP\rights.inf" /areas USER_RIGHTS | Out-Null
(Get-Content "$env:TEMP\rights.inf") -replace '^(SeBatchLogonRight = .*)$', "`$1,*$sid" | Set-Content "$env:TEMP\rights.inf"
secedit /configure /db "$env:TEMP\rights.sdb" /cfg "$env:TEMP\rights.inf" /areas USER_RIGHTS | Out-Null
New-Item -ItemType Directory -Force $shared | Out-Null
icacls $shared /grant "*S-1-5-32-545:(OI)(CI)M" /grant "*S-1-5-19:(OI)(CI)M" | Out-Null
Copy-Item "$PSScriptRoot\*.py" $shared

$clock = [Diagnostics.Stopwatch]::StartNew()
$install = Start-Process -Wait -PassThru $Setup -ArgumentList "/S"
"  took $([int]$clock.Elapsed.TotalSeconds) s"
Check "the installer finished" ($install.ExitCode -eq 0)
& $python -I -X utf8 -m jarvis_windows.setup install --owner $owner
Check "setup can be run again" ($LASTEXITCODE -eq 0)
Check "the AI's task exists" ((Get-ScheduledTask -TaskPath "\Jarvis\" -TaskName "Brain").Principal.UserId -match "LOCAL SERVICE")
Check "runtime libraries are Microsoft's" (((Get-AuthenticodeSignature "$root\python\msvcp140.dll").Status -eq "Valid") -and ((Get-AuthenticodeSignature "$root\python\python.exe").Status -eq "Valid"))

"== The owner's side"
$gate = Start-Job -ArgumentList $python, $shared, $owner, $password {
    param($python, $shared, $owner, $password)
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$python`" -I -X utf8 -u $shared\owner_side.py > $shared\owner.log 2>&1`""
    Register-ScheduledTask -TaskName "owner" -Action $action -User $owner -Password $password -RunLevel Limited -Force | Out-Null
    Start-ScheduledTask "owner"
}
Wait-Job $gate | Receive-Job
for ($i = 0; $i -lt 60 -and -not (Test-Path "$shared\ready"); $i++) { Start-Sleep 1 }
$log = Get-Content "$shared\owner.log" -Encoding utf8
$log | ForEach-Object { "  $_" }
Check "the lock check passes for a normal user" (($log -join "`n") -match "PROBLEMS \[\]")
Check "the gate runs" (Test-Path "$shared\ready")

"== The AI's side"
$attack = RunAs "S-1-5-19" "" "attack" "$shared\attack.py" 60
$attack | ForEach-Object { "  $_" }
Check "every attack was blocked" (($attack -join "`n") -match "ALL BLOCKED")
$other = RunAs $owner $password "impostor" "$shared\attack.py --impostor" 60
$other | ForEach-Object { "  $_" }
Check "another program of the owner can't pose as the AI" (($other -join "`n") -match "ALL BLOCKED")

"== The real brain, as installed"
$brain = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object CommandLine -match "jarvis_brain"
Check "it is running" ([bool]$brain)
$who = $brain | Select-Object -First 1 | Invoke-CimMethod -MethodName GetOwner
Check "it runs as LOCAL SERVICE" ($who.User -eq "LOCAL SERVICE")
for ($i = 0; $i -lt 40; $i++) { $mind = Get-Content "C:\ProgramData\Jarvis\brain\brain.log" -Encoding utf8 -ErrorAction SilentlyContinue; if (($mind -join "`n") -match "is awake") { break }; Start-Sleep 1 }
$mind | Select-Object -Last 5 | ForEach-Object { "  $_" }
Check "it reached the gate" (($mind -join "`n") -match "Jarvis is awake \(local mode\)")

"== When the lock is broken, the gate must refuse"
icacls "$root\app\jarvis_gate\policy.py" /grant "*S-1-5-19:M" | Out-Null
$broken = RunAs $owner $password "broken" "-m jarvis_gate check-lock" 60
$broken | ForEach-Object { "  $_" }
Check "it notices" (($broken -join "`n") -match "policy.py can be changed by the AI")
icacls "$root\app\jarvis_gate\policy.py" /reset | Out-Null

"== Update and uninstall"
$again = Start-Process -Wait -PassThru $Setup -ArgumentList "/S"
Check "installing over a running copy works" ($again.ExitCode -eq 0)
Check "the old copy was stopped" ((Get-ScheduledTask "owner").State -ne "Running")
Check "settings survived" (Test-Path "C:\ProgramData\Jarvis\brain\brain.toml")
Copy-Item "$root\uninstall.exe" "$env:TEMP\u.exe"
Start-Process -Wait "$env:TEMP\u.exe" -ArgumentList "/S", "_?=$root"
Check "the program is gone" (-not (Test-Path $root))
Get-ChildItem $root -Recurse -ErrorAction SilentlyContinue | Select-Object -First 5 | ForEach-Object { "  left: $($_.FullName)" }
Check "the task is gone" (-not (Get-ScheduledTask -TaskPath "\Jarvis\" -ErrorAction SilentlyContinue))
"$failures failed"
exit $failures
