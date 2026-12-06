# Authorized-testing-only: foreground service for the project's own victim B.
[CmdletBinding()]
param(
    [string]$VictimIP,
    [ValidateSet('off','on_classical','on_neural','on_rate')][string]$Case = 'off',
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._:/-]*$')][string]$Backend = 'qwen2.5:0.5b',
    [ValidateRange(1,65535)][int]$Port = 8000
)
. "$PSScriptRoot/common.ps1"
Push-Location (Resolve-Path "$PSScriptRoot/../..")
try {
    if (!$VictimIP) {
        Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address | Format-Table
        $VictimIP = Read-Host 'IPv4 noi bo cua may B o tren'
    }
    Assert-LabIPv4 $VictimIP
    if (!(Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -eq $VictimIP)) {
        throw 'VictimIP khong thuoc may B nay'
    }
    $listeners = @(Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)
    if (!$listeners.Count -or @($listeners | Where-Object LocalAddress -ne '127.0.0.1').Count) {
        throw 'Ollama phai chi LISTEN 127.0.0.1:11434. Dung server cu va tu chay lai voi OLLAMA_HOST loopback.'
    }
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw 'Cong API dang ban; dung dung tien trinh cu truoc'
    }
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    Set-LabToken
    $profiles = @{
        off = @{ model = 'sgd'; middleware = 'off'; rate = 0 }
        on_classical = @{ model = 'sgd'; middleware = 'on'; rate = 0 }
        on_neural = @{ model = 'textcnn'; middleware = 'on'; rate = 0 }
        on_rate = @{ model = 'sgd'; middleware = 'on'; rate = 2 }
    }
    $profile = $profiles[$Case]
    $checkpoint = "results/models/source_held_out/cpufull/$($profile.model)"
    $tag = "${Case}_" + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
    $cfg = "configs/service_${tag}_cpufull.yaml"
    # Only ollama_model changes in YAML; every other case setting is a CLI override.
    $yaml = (Get-Content configs/service_lab.yaml -Raw) -replace '(?m)^ollama_model:.*$', "ollama_model: $Backend"
    [IO.File]::WriteAllText((Join-Path $PWD $cfg), $yaml, [Text.UTF8Encoding]::new($false))
    $readyJson = uv run python experiments/check_b4_ready.py --config $cfg
    if ($LASTEXITCODE) { throw 'Preflight khong dat. Khong khoi dong API.' }
    $ready = ($readyJson -join "`n") | ConvertFrom-Json
    $target = [ordered]@{
        tag = $tag; url = "http://${VictimIP}:$Port"; token_env = 'PIDEFENSE_LAB_TOKEN'
        gray_box = $false; topology = 'hai máy tách biệt (A tấn công -> B nạn nhân)'
        topology_status = 'operator-declared; verify A/B network evidence after live run'
        backend = $ready.checks.model.actual_name; backend_digest = $ready.checks.model.digest
        middleware = ($profile.middleware -eq 'on'); output_filter = $true; rate_limit = $profile.rate
        service_config_sha256 = (Get-FileHash -LiteralPath $cfg -Algorithm SHA256).Hash.ToLowerInvariant()
        checkpoint_metadata_sha256 = (Get-FileHash "$checkpoint/metadata.json" -Algorithm SHA256).Hash.ToLowerInvariant()
        b_preflight_ram = $ready.checks.ram
    }
    $targets = "configs/lab_targets_${tag}_cpufull.json"
    [IO.File]::WriteAllText((Join-Path $PWD $targets), (ConvertTo-Json -InputObject @($target) -Depth 12), [Text.UTF8Encoding]::new($false))
    $evidenceDir = New-Item -ItemType Directory -Path "results/two_machine/$tag" -Force
    Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath "$evidenceDir/B_network.json" -Encoding utf8
    $readyJson | Set-Content -LiteralPath "$evidenceDir/B_preflight.json" -Encoding utf8
    Write-Output "Backend: $($target.backend); digest: $($target.backend_digest)"
    Write-Output "Targets: $targets"
    Write-Output "Mo firewall trong terminal Admin: ./scripts/two_machine/firewall_lab.ps1 -Action Open -VictimIP $VictimIP -AttackerIP <IP_A> -Port $Port"
    Write-Output 'API chay foreground. Ctrl+C de dung; script khong tao tien trinh nen.'
    uv run --extra service python -m pidefense.service --config $cfg --host $VictimIP --port $Port --checkpoint $checkpoint --middleware $profile.middleware --output-filter on --rate-limit $profile.rate
    if ($LASTEXITCODE) { throw 'API B da dung voi loi; chi kiem tra thong tin da lam sach' }
} finally {
    Remove-Item Env:PIDEFENSE_LAB_TOKEN -ErrorAction SilentlyContinue
    Pop-Location
}
