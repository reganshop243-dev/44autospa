<#
 Makes 44 Auto Spa start by itself when this computer boots (even if nobody signs in),
 restart itself if it ever stops, and opens the firewall port for the shop network only.

 Run once:  right-click PowerShell -> "Run as administrator", then
     cd <this folder>
     powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
 Options:   -Port 8000   -WithCaddy   (also start Caddy for HTTPS; see SECURITY.md)
            -AsSystem    run as the built-in SYSTEM account (used automatically if your Windows login has no password)
 Remove:    .\uninstall_autostart.ps1
#>
#Requires -RunAsAdministrator
param([int]$Port = 8000, [switch]$WithCaddy, [switch]$AsSystem)
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path "$dir\.venv\Scripts\python.exe")) {
    throw "Cannot find $dir\.venv\Scripts\python.exe. Create the virtual environment first (see README.md)."
}

# Who runs the server? A normal Windows account needs a password. If the account has none (or -AsSystem is used),
# the built-in SYSTEM account runs it instead - it can read your project and Python in your user folder.
$useSystem = $AsSystem
if (-not $useSystem) {
    $cred = Get-Credential -UserName "$env:USERDOMAIN\$env:USERNAME" -Message 'Windows password of the account that will run the server. Leave the password EMPTY if this account has no password.'
    if (-not $cred -or [string]::IsNullOrEmpty($cred.GetNetworkCredential().Password)) {
        Write-Host 'No Windows password given: the server will run as the built-in SYSTEM account instead.'
        $useSystem = $true
    }
}

function Register-SpaTask($name, $exe, $arguments, $delay) {
    $action   = New-ScheduledTaskAction -Execute $exe -Argument $arguments -WorkingDirectory $dir
    $trigger  = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = $delay
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
                -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) `
                -MultipleInstances IgnoreNew
    if ($useSystem) {
        $principal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\SYSTEM' -LogonType ServiceAccount -RunLevel Highest
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    } else {
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
            -User $cred.UserName -Password $cred.GetNetworkCredential().Password -RunLevel Highest -Force | Out-Null
    }
    Write-Host "Registered task: $name"
}

Register-SpaTask '44 Auto Spa Server' 'cmd.exe' "/c `"`"$dir\start_server_background.bat`"`"" 'PT30S'
Register-SpaTask '44 Auto Spa Sync' 'cmd.exe' "/c `"`"$dir\start_sync_background.bat`"`"" 'PT40S'

if ($WithCaddy) {
    $caddy = (Get-Command caddy.exe -ErrorAction SilentlyContinue).Source
    if (-not $caddy) { throw 'caddy.exe was not found in PATH. Install Caddy first (see SECURITY.md).' }
    if (-not (Test-Path "$dir\Caddyfile")) { throw "Copy Caddyfile.example to Caddyfile and edit it first." }
    Register-SpaTask '44 Auto Spa HTTPS (Caddy)' $caddy "run --config `"$dir\Caddyfile`"" 'PT45S'
    $Port = 443
}

# Firewall: allow the port on the Private network profile only (not Public).
$rule = '44 Auto Spa'
Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private | Out-Null
Write-Host "Firewall: TCP $Port allowed on the Private network profile."

Start-ScheduledTask -TaskName '44 Auto Spa Server'
if ($WithCaddy) { Start-ScheduledTask -TaskName '44 Auto Spa HTTPS (Caddy)' }
Write-Host ''
Write-Host 'Done. The server is starting now and will start automatically every time this computer boots.'
Write-Host "Check progress in $dir\logs\server.log"
Write-Host 'Make sure the shop network is set to "Private" in Windows (Settings > Network) or the firewall rule will not apply.'
