# Authorized-testing-only: launch this project's local victim API, never an external target.
[CmdletBinding()]
param(
    [string]$VictimIP = '127.0.0.1',
    [ValidateSet('on', 'off')][string]$Middleware = 'on',
    [ValidateRange(1,65535)][int]$Port = 8000,
    [switch]$Restart,
    [switch]$Verify,
    [switch]$NoWeb,
    [switch]$RememberWebToken,
    [switch]$ManageWeb,
    [switch]$Cascade,
    [switch]$Hardening,
    [string]$LabClientIP
)
. "$PSScriptRoot/two_machine/common.ps1"
$backendProcess = $null
$serverProcess = $null
$verificationProcess = $null
$stdoutReader = $null

function Write-VictimRequestLines {
    param([IO.StreamReader]$Reader)
    # Peek may cache EOF; reset it before reading data appended since the last poll.
    $Reader.DiscardBufferedData()
    while ($Reader.Peek() -ge 0) {
        $line = $Reader.ReadLine()
        if ($line -and $line.StartsWith('[VICTIM] ')) { Write-Host $line }
    }
}

function Stop-OwnedVictimListener {
    param([int]$OwnerId, [string]$ExpectedPython)
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $OwnerId"
    if (!$owner) { return }
    $knownVenv = $owner.ExecutablePath -eq $ExpectedPython
    if (!$knownVenv) {
        # Windows venv python.exe can redirect to a base interpreter child process.
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($owner.ParentProcessId)"
        $knownVenv = $parent -and $parent.ExecutablePath -eq $ExpectedPython -and `
            $parent.CommandLine -and $parent.CommandLine.Contains('pidefense.service')
    }
    if (!$knownVenv -or !$owner.CommandLine -or !$owner.CommandLine.Contains('pidefense.service')) {
        throw 'Port belongs to an unrecognized process; it was not stopped.'
    }
    Stop-Process -Id $OwnerId -ErrorAction Stop
}

function Set-VictimWebToken {
    param([string]$CredentialPath, [switch]$Remember)

    $secret = $null
    try {
        if ($Remember -or (!$env:PIDEFENSE_WEB_TOKEN -and !(Test-Path -LiteralPath $CredentialPath))) {
            $secret = Read-Host 'Token Web Chat (ASCII, it nhat 32 ky tu, khac token Pentest)' -AsSecureString
        } elseif (!$env:PIDEFENSE_WEB_TOKEN) {
            try {
                $secret = ConvertTo-SecureString -String ([IO.File]::ReadAllText($CredentialPath))
            } catch {
                throw 'Cannot read the saved Web Chat token. Use -RememberWebToken to replace it.'
            }
        }
        $value = if ($null -ne $secret) { [Net.NetworkCredential]::new('', $secret).Password }
                 else { $env:PIDEFENSE_WEB_TOKEN }
        if (!$value -or $value.Length -lt 32 -or $value -cmatch '[^\x21-\x7e]' -or
            $value -ceq $env:PIDEFENSE_LAB_TOKEN) {
            throw 'Token Web Chat khong hop le hoac trung token Pentest.'
        }
        if ($Remember) {
            $null = [IO.Directory]::CreateDirectory((Split-Path -Parent $CredentialPath))
            $temp = "$CredentialPath.$([guid]::NewGuid().ToString('N')).tmp"
            try {
                # On Windows, the keyless cmdlet uses DPAPI for the current user.
                [IO.File]::WriteAllText($temp, (ConvertFrom-SecureString -SecureString $secret))
                if ([IO.File]::Exists($CredentialPath)) {
                    [IO.File]::Replace($temp, $CredentialPath, [NullString]::Value)
                } else {
                    [IO.File]::Move($temp, $CredentialPath)
                }
            } finally {
                Remove-Item -LiteralPath $temp -ErrorAction SilentlyContinue
            }
        }
        $env:PIDEFENSE_WEB_TOKEN = $value
    } finally {
        if ($null -ne $secret) { $secret.Dispose() }
    }
}

Push-Location (Resolve-Path "$PSScriptRoot/..")
try {
    $accountEnvironment = (Test-Path Env:PIDEFENSE_SUPER_ADMIN_USERNAME) -or `
        (Test-Path Env:PIDEFENSE_SUPER_ADMIN_PASSWORD)
    if ($accountEnvironment -and !$NoWeb -and !$RememberWebToken -and $Middleware -eq 'on') {
        $ManageWeb = $true
    }
    $accountWeb = $ManageWeb -and $accountEnvironment
    if ($accountWeb -and (!$env:PIDEFENSE_SUPER_ADMIN_USERNAME -or !$env:PIDEFENSE_SUPER_ADMIN_PASSWORD)) {
        throw 'Set both PIDEFENSE_SUPER_ADMIN_USERNAME and PIDEFENSE_SUPER_ADMIN_PASSWORD.'
    }
    $cascadePolicy = 'results/tables/cascade_policy.json'
    $candidateRoot = 'results/web_chat_hardening/run'
    $candidateModel = "$candidateRoot/model.env"
    $enabledModel = 'results/victim/hardening.enabled'
    $useHardening = $Hardening -or (
        $Middleware -eq 'on' -and !$Cascade -and (Test-Path -LiteralPath $enabledModel -PathType Leaf)
    )
    if ($Hardening -and ($Middleware -ne 'on' -or $Cascade)) {
        throw '-Hardening requires middleware on and its own calibrated policy.'
    }
    if ($useHardening -and !(Test-Path -LiteralPath $candidateModel -PathType Leaf)) {
        throw 'Hardening checkpoint is missing. Run the bilingual hardening experiment first.'
    }
    $candidateCascade = "$candidateRoot/cascade.json"
    if ($useHardening) {
        if (!$Hardening) {
            $testGate = "$candidateRoot/test_gate.json"
            $gate = Get-Content -Raw -LiteralPath $testGate | ConvertFrom-Json
            $gateHash = (Get-FileHash -LiteralPath $testGate -Algorithm SHA256).Hash
            if (!$gate.passed -or $gateHash -ne (Get-Content -Raw -LiteralPath $enabledModel).Trim()) {
                throw 'The active hardening profile differs from its successful held-out gate.'
            }
        }
        $hardeningLock = Get-Content -Raw -LiteralPath "$candidateRoot/validation_lock.json" |
            ConvertFrom-Json
        $useCandidateCascade = $hardeningLock.selected.policy.margin -gt 0
        if ($useCandidateCascade -and !(Test-Path -LiteralPath $candidateCascade -PathType Leaf)) {
            throw 'The locked hardening candidate requires its calibrated review policy.'
        }
    }
    if ($Cascade -and ($Middleware -ne 'on' -or !(Test-Path -LiteralPath $cascadePolicy -PathType Leaf))) {
        throw '-Cascade requires middleware on and a calibrated results/tables/cascade_policy.json.'
    }
    if ($VictimIP -notin @('127.0.0.1', '0.0.0.0')) { Assert-LabIPv4 $VictimIP }
    if ($LabClientIP) {
        Assert-LabIPv4 $LabClientIP
        if ([Net.IPAddress]::Parse($LabClientIP).ToString() -ne $LabClientIP) {
            throw 'Use a dotted-decimal LabClientIP.'
        }
        if ($VictimIP -in @('127.0.0.1', '0.0.0.0', $LabClientIP)) {
            throw '-LabClientIP requires a distinct private VictimIP.'
        }
    }
    if ($Verify -and ($VictimIP -notin @('127.0.0.1', '0.0.0.0') -or $Middleware -ne 'on')) {
        throw '-Verify requires loopback access and middleware on.'
    }
    if ($RememberWebToken -and ($NoWeb -or $Middleware -eq 'off')) {
        throw '-RememberWebToken requires Web Chat to be enabled.'
    }
    if ($ManageWeb -and ($NoWeb -or $Middleware -eq 'off' -or $RememberWebToken)) {
        throw '-ManageWeb requires protected Web Chat.'
    }
    if ($VictimIP -ne '0.0.0.0' -and !(Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -eq $VictimIP)) {
        throw 'VictimIP does not belong to this machine.'
    }
    $apiListeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($apiListeners.Count -and !$Restart) { throw 'API port is already in use; pass -Restart for this project API.' }
    $uvCommand = Get-Command uv -ErrorAction SilentlyContinue
    $uvPath = if ($uvCommand) { $uvCommand.Source } else { Join-Path $env:USERPROFILE '.local/bin/uv.exe' }
    $ollamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
    $ollamaPath = if ($ollamaCommand) { $ollamaCommand.Source }
                  else { Join-Path $env:LOCALAPPDATA 'Programs/Ollama/ollama.exe' }
    if (!(Test-Path -LiteralPath $ollamaPath) -or !(Test-Path -LiteralPath $uvPath)) {
        throw 'Install Ollama and uv first.'
    }
    $config = 'configs/service_victim.yaml'
    if (!(Test-Path -LiteralPath $config)) { throw 'Victim configuration is missing.' }
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    $listeners = @(Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)
    if (@($listeners | Where-Object LocalAddress -ne '127.0.0.1').Count) {
        throw 'Ollama must listen only on 127.0.0.1:11434.'
    }
    if (!$listeners.Count) {
        $backendProcess = Start-Process -FilePath $ollamaPath -ArgumentList 'serve' -WindowStyle Hidden -PassThru
    }
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $tags = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2
            $ready = @($tags.models | Where-Object name -eq 'qwen2.5:0.5b').Count -gt 0
            break
        } catch { Start-Sleep -Seconds 1 }
    }
    if (!$ready) { throw 'Local qwen2.5:0.5b is missing or Ollama is unavailable.' }
    if ($LabClientIP) {
        Remove-Item Env:PIDEFENSE_LAB_TOKEN -ErrorAction SilentlyContinue
    } elseif (!$env:PIDEFENSE_LAB_TOKEN) {
        if ($accountWeb) {
            $bytes = New-Object byte[] 32
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
            $env:PIDEFENSE_LAB_TOKEN = [BitConverter]::ToString($bytes).Replace('-', '')
        } else {
            Set-LabToken
        }
    }
    if ($NoWeb -or $Middleware -eq 'off') {
        Remove-Item Env:PIDEFENSE_WEB_TOKEN -ErrorAction SilentlyContinue
    } else {
        if ($ManageWeb -and !$accountWeb) {
            if (!$env:PIDEFENSE_WEB_ADMIN_TOKEN) {
                $adminCredential = 'results/victim/web-admin.dpapi'
                if (Test-Path -LiteralPath $adminCredential -PathType Leaf) {
                    $secret = ConvertTo-SecureString -String (
                        [IO.File]::ReadAllText((Resolve-Path -LiteralPath $adminCredential))
                    )
                } else {
                    $secret = Read-Host 'Token quan tri Web Chat (ASCII, it nhat 32 ky tu)' -AsSecureString
                }
                try {
                    $env:PIDEFENSE_WEB_ADMIN_TOKEN = [Net.NetworkCredential]::new('', $secret).Password
                } finally {
                    $secret.Dispose()
                }
            }
            $adminToken = $env:PIDEFENSE_WEB_ADMIN_TOKEN
            if (!$adminToken -or $adminToken.Length -lt 32 -or
                $adminToken -cmatch '[^\x21-\x7e]' -or $adminToken -ceq $env:PIDEFENSE_LAB_TOKEN) {
                throw 'Token quan tri phai la ASCII, it nhat 32 ky tu va khac token Pentest.'
            }
            $adminToken = $null
        } elseif (!$accountWeb) {
            $credentialPath = Join-Path $env:LOCALAPPDATA 'PI-Defense/web-token.dpapi'
            Set-VictimWebToken -CredentialPath $credentialPath -Remember:$RememberWebToken
        }
        $openHost = if ($VictimIP -eq '0.0.0.0') { '127.0.0.1' } else { $VictimIP }
        Write-Output "Web Chat: http://${openHost}:$Port/"
        if ($ManageWeb) { Write-Output "Quan tri Web Chat: http://${openHost}:$Port/admin" }
    }
    foreach ($ownerId in @($apiListeners | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $expectedPython = Join-Path $PWD '.venv\Scripts\python.exe'
        Stop-OwnedVictimListener -OwnerId $ownerId -ExpectedPython $expectedPython
    }
    Write-Output "Victim API bind: ${VictimIP}:$Port; middleware=$Middleware; backend=qwen2.5:0.5b"
    Write-Output 'ML checkpoint: selected at startup from verified results or VICTIM_MODEL_NAME / VICTIM_MODEL_PATH.'
    Write-Output 'Keep this terminal open. Ctrl+C stops the API. Only use a private lab network.'
    $pythonPath = Join-Path $PWD '.venv/Scripts/python.exe'
    $serverArgs = @('-u', '-m', 'pidefense.service', '--config', $config, '--host', $VictimIP, '--port', $Port, '--middleware', $Middleware)
    if ($ManageWeb) { $serverArgs += '--managed-web' }
    if ($LabClientIP) { $serverArgs += @('--lab-client-ip', $LabClientIP) }
    $localModel = 'results/victim/model.env'
    $modelArgs = @()
    if ($useHardening) {
        $modelArgs = @('--env-file', $candidateModel)
        if ($useCandidateCascade) {
            $serverArgs += @('--cascade-policy', $candidateCascade)
        }
    } elseif ($Middleware -eq 'on' -and !$Cascade -and (Test-Path -LiteralPath $localModel -PathType Leaf)) {
        $modelArgs = @('--env-file', $localModel)
    }
    $serverArgs += $modelArgs
    if ($Cascade) { $serverArgs += @('--cascade-policy', $cascadePolicy) }
    if ($VictimIP -eq '0.0.0.0') { $serverArgs += '--allow-wildcard' }
    $null = New-Item -ItemType Directory -Path 'results/victim' -Force
    $serverProcess = Start-Process -FilePath $pythonPath -WorkingDirectory $PWD.Path -ArgumentList $serverArgs `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput 'results/victim/server.stdout.log' `
        -RedirectStandardError 'results/victim/server.stderr.log'
    $stdoutPath = Join-Path $PWD 'results/victim/server.stdout.log'
    $stdoutStream = [IO.File]::Open($stdoutPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    $stdoutReader = [IO.StreamReader]::new($stdoutStream)
    if ($Verify) {
        $verificationArgs = @('-u', 'experiments/check_victim_install.py', '--existing', '--port', $Port, '--output', 'results/victim/live_verification.json')
        $verificationArgs += $modelArgs
        if ($ManageWeb) { $verificationArgs += '--managed-web' }
        $verificationProcess = Start-Process -FilePath $pythonPath -WorkingDirectory $PWD.Path -ArgumentList $verificationArgs `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput 'results/victim/verification.stdout.log' `
            -RedirectStandardError 'results/victim/verification.stderr.log'
    }
    $verificationReported = $false
    Write-Output 'Request summaries appear below as [VICTIM]; request bodies and tokens are never printed.'
    while (!$serverProcess.HasExited) {
        Write-VictimRequestLines -Reader $stdoutReader
        if ($verificationProcess -and !$verificationReported -and $verificationProcess.HasExited) {
            $verificationProcess.WaitForExit()
            if ($verificationProcess.ExitCode) { throw 'Live verification failed; inspect results/victim/live_verification.json.' }
            Write-Output 'Live verification passed; response JSON is in results/victim/live_verification.json.'
            $verificationReported = $true
        }
        Start-Sleep -Milliseconds 100
        $serverProcess.Refresh()
        if ($verificationProcess) { $verificationProcess.Refresh() }
    }
    $serverProcess.WaitForExit()
    Write-VictimRequestLines -Reader $stdoutReader
    if ($serverProcess.ExitCode) { throw 'Victim API exited with an error; inspect sanitized server stderr under results/victim.' }
} finally {
    Remove-Item Env:PIDEFENSE_LAB_TOKEN -ErrorAction SilentlyContinue
    Remove-Item Env:PIDEFENSE_WEB_TOKEN -ErrorAction SilentlyContinue
    if ($ManageWeb) { Remove-Item Env:PIDEFENSE_WEB_ADMIN_TOKEN -ErrorAction SilentlyContinue }
    if ($stdoutReader) { $stdoutReader.Dispose() }
    if ($verificationProcess -and !$verificationProcess.HasExited) { Stop-Process -Id $verificationProcess.Id -ErrorAction SilentlyContinue }
    if ($serverProcess) {
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($serverProcess.Id)" -ErrorAction SilentlyContinue)
        foreach ($child in $children) {
            if ($child.CommandLine -and $child.CommandLine.Contains('pidefense.service')) {
                Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            }
        }
        if (!$serverProcess.HasExited) { Stop-Process -Id $serverProcess.Id -ErrorAction SilentlyContinue }
    }
    if ($backendProcess -and !$backendProcess.HasExited) { $backendProcess.Kill() }
    Pop-Location
}
