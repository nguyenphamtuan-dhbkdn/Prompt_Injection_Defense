# Authorized-testing-only: permit one owned lab peer to reach this project's victim API.
[CmdletBinding()]
param(
    [ValidateSet('Open', 'Close')][string]$Action = 'Open',
    [string]$VictimIP = '172.20.10.3',
    [string]$AttackerIP = '172.20.10.4'
)
. "$PSScriptRoot/two_machine/common.ps1"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script in PowerShell as Administrator.'
}
$ruleName = 'PI-Defense-Victim-172.20.10.4-8000'
if ($Action -eq 'Close') {
    Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Write-Output 'Victim LAN firewall rule removed.'
    return
}
Assert-LabIPv4 $VictimIP
Assert-LabIPv4 $AttackerIP
if ($VictimIP -eq $AttackerIP) { throw 'A and B must have different addresses.' }
$adapter = @(Get-NetIPAddress -IPAddress $VictimIP -AddressFamily IPv4 -ErrorAction Stop)
if ($adapter.Count -ne 1 -or $adapter[0].InterfaceAlias -ne 'Wi-Fi') {
    throw 'VictimIP must belong to this machine Wi-Fi adapter.'
}
if (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue) {
    throw 'Rule already exists; inspect it before changing.'
}
# Keep the current Windows network profile; constrain both endpoints and interface instead.
New-NetFirewallRule -Name $ruleName -DisplayName 'PI-Defense victim API from one lab PC' `
    -Direction Inbound -Action Allow -Enabled True -Protocol TCP `
    -LocalAddress $VictimIP -LocalPort 8000 -RemoteAddress $AttackerIP `
    -InterfaceAlias 'Wi-Fi' -Profile Any -ErrorAction Stop | Out-Null
Write-Output "Allowed TCP 8000 from $AttackerIP to $VictimIP on Wi-Fi only."
