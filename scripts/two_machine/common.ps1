# Authorized-testing-only: only the project's owned lab machines A and B.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Set-LabToken {
    $secret = Read-Host 'Token lab chung A/B (ASCII, it nhat 32 ky tu, khong khoang trang)' -AsSecureString
    try {
        $env:PIDEFENSE_LAB_TOKEN = [Net.NetworkCredential]::new('', $secret).Password
        if ($env:PIDEFENSE_LAB_TOKEN.Length -lt 32 -or $env:PIDEFENSE_LAB_TOKEN -match '[^\x21-\x7e]') {
            throw 'Token khong hop le'
        }
    } finally { $secret.Dispose() }
}

function Assert-LabIPv4([string]$Address) {
    $parsed = $null
    if (![Net.IPAddress]::TryParse($Address, [ref]$parsed) -or
        $parsed.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { throw 'Can IPv4 noi bo' }
    $bytes = $parsed.GetAddressBytes()
    if (!(($bytes[0] -eq 10) -or ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or
        ($bytes[0] -eq 192 -and $bytes[1] -eq 168))) { throw 'Chi chap nhan IPv4 RFC1918 cua lab' }
}
