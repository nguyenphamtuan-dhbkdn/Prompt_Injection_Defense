# Authorized-testing-only: run manually as Administrator, on B, on an isolated Private lab.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Open','Close')][string]$Action,
    [string]$VictimIP,
    [string]$AttackerIP,
    [ValidateRange(1,65535)][int]$Port = 8000
)
. "$PSScriptRoot/common.ps1"
$ruleName = "PI-Defense-Owned-Lab-$Port"
if ($Action -eq 'Close') {
    Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
} else {
    Assert-LabIPv4 $VictimIP
    Assert-LabIPv4 $AttackerIP
    if ($VictimIP -eq $AttackerIP -or $Port -eq 11434) { throw 'Sai IP A/B hoac cong Ollama' }
    $adapter = Get-NetIPAddress -IPAddress $VictimIP -AddressFamily IPv4
    if ((Get-NetConnectionProfile -InterfaceIndex $adapter.InterfaceIndex).NetworkCategory -ne 'Private') {
        throw 'Chi mo rule tren adapter Private cua lab; kiem tra mang va profile truoc'
    }
    if (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue) { throw 'Rule da co' }
    New-NetFirewallRule -Name $ruleName -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -LocalAddress $VictimIP -RemoteAddress $AttackerIP -Profile Private | Out-Null
}
