# Copy the current Windows user's protected local administrator token without printing it.
[CmdletBinding()]
param()

$path = Join-Path (Resolve-Path "$PSScriptRoot/..") 'results/victim/web-admin.dpapi'
if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
    throw 'No saved administrator token. Use the token entered when starting managed Web Chat.'
}

$secret = ConvertTo-SecureString -String ([IO.File]::ReadAllText($path)) -ErrorAction Stop
try {
    $credential = [Net.NetworkCredential]::new('', $secret)
    Set-Clipboard -Value $credential.Password
    Write-Output 'Da sao chep token. Dan vao trang quan tri Web Chat tren localhost.'
} finally {
    $credential = $null
    $secret.Dispose()
}
