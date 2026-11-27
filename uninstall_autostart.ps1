#Requires -RunAsAdministrator
foreach ($t in '44 Auto Spa Server','44 Auto Spa Sync','44 Auto Spa HTTPS (Caddy)') {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $t -Confirm:$false
        Write-Host "Removed task: $t"
    }
}
Get-NetFirewallRule -DisplayName '44 Auto Spa' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Write-Host 'Auto-start and firewall rule removed. (If the server is still running, close it with Task Manager: python.exe.)'
