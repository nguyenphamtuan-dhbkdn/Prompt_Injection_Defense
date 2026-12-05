# Authorized local lab execution only. Raw command output stays in ignored results/.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$RunTag,
    [Parameter(Mandatory)][string]$InputCsv,
    [int]$InitialOllamaPid = 0,
    [int]$CampaignTimeoutSeconds = 72000
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($RunTag -notmatch '^[A-Za-z0-9_-]{1,28}$') { throw 'Invalid run tag' }
$runDir = "results/b4_$RunTag"
if (Test-Path $runDir) { throw 'Run directory exists' }
New-Item -ItemType Directory -Path $runDir | Out-Null
$utf8 = [Text.UTF8Encoding]::new($false)
$uvExe = (Get-Command uv -ErrorAction Stop).Source
$ollamaExe = (Get-Item (Join-Path $env:LOCALAPPDATA 'Programs/Ollama/ollama.exe')).FullName
$pythonExe = (Resolve-Path '.venv/Scripts/python.exe').Path
$basePythonExe = (& $uvExe run python -c 'import sys; print(sys._base_executable)').Trim()
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:PIDEFENSE_LAB_TOKEN = [Convert]::ToBase64String(
    [Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
$headers = @{Authorization = "Bearer $env:PIDEFENSE_LAB_TOKEN"}
$manifest = [ordered]@{
    run_tag = $RunTag
    started_utc = [DateTime]::UtcNow.ToString('o')
    git_commit = (git rev-parse HEAD)
    input_csv = $InputCsv
    input_sha256 = (Get-FileHash -LiteralPath $InputCsv -Algorithm SHA256).Hash.ToLowerInvariant()
    backend = 'qwen2.5:0.5b'
    topology = 'hai tiến trình cùng host'
    execution = 'sequential process restarts; no host reboot'
    campaign_timeout_seconds = $CampaignTimeoutSeconds
    live_emergency_min_free_mib = 256
    cases = @()
    status = 'running'
}
$script:apiProcess = $null
$script:apiLauncher = $null
$script:apiExpectedPath = $pythonExe
$script:runnerProcess = $null
$script:ollamaProcess = $null
if ($InitialOllamaPid) { $script:ollamaProcess = Get-Process -Id $InitialOllamaPid }

function Save-Manifest {
    [IO.File]::WriteAllText((Join-Path (Get-Location) "$runDir/manifest.json"),
        ($manifest | ConvertTo-Json -Depth 15), $utf8)
}
function Get-FreeMiB {
    [double](Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024
}
function Assert-Listener([int]$Port, [int]$Owner = 0) {
    $rows = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if (!$rows.Count -or @($rows | Where-Object LocalAddress -NE '127.0.0.1').Count) {
        throw "Invalid loopback listener $Port"
    }
    if ($Owner -and @($rows | Where-Object OwningProcess -NE $Owner).Count) {
        throw "Unexpected listener owner $Port"
    }
}
function Assert-Empty([int]$Port) {
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port occupied $Port"
    }
}
function Stop-Owned([Diagnostics.Process]$Process, [string]$ExpectedPath) {
    if ($null -eq $Process) { return }
    $live = Get-Process -Id $Process.Id -ErrorAction SilentlyContinue
    if ($null -eq $live) { return }
    if ($live.Path -ne $ExpectedPath -or $live.StartTime -ne $Process.StartTime) {
        throw 'Process identity changed; refusing termination'
    }
    Stop-Process -Id $live.Id -Force -ErrorAction Stop
    $live.WaitForExit(10000) | Out-Null
}
function Stop-Api {
    Stop-Owned $script:apiProcess $script:apiExpectedPath
    Stop-Owned $script:apiLauncher $pythonExe
    $script:apiProcess = $null
    $script:apiLauncher = $null
    Start-Sleep -Milliseconds 500
    Assert-Empty 8000
}
function Stop-Ollama {
    # Stop only the verified listener PID, never enumerate or terminate unrelated processes.
    Assert-Listener 11434 $script:ollamaProcess.Id
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($script:ollamaProcess.Id)" |
        Where-Object ExecutablePath -EQ $ollamaExe |
        ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
    Stop-Owned $script:ollamaProcess $ollamaExe
    $script:ollamaProcess = $null
    Start-Sleep -Seconds 2
    foreach ($child in $children) { Stop-Owned $child $ollamaExe }
    Assert-Empty 11434
}
function Start-Ollama([string]$Tag) {
    Assert-Empty 11434
    $script:ollamaProcess = Start-Process -FilePath $ollamaExe -ArgumentList 'serve' `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runDir/${Tag}_ollama.stdout.log" `
        -RedirectStandardError "$runDir/${Tag}_ollama.stderr.log"
    $script:ollamaProcess.Id | Set-Content "$runDir/${Tag}_ollama.pid"
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try {
            Assert-Listener 11434 $script:ollamaProcess.Id
            $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 2
            return
        } catch { }
    }
    throw 'Ollama background start failed'
}
function Start-Api([string]$Tag, [string]$Config) {
    Assert-Empty 8000
    $script:apiLauncher = Start-Process -FilePath $pythonExe `
        -ArgumentList @('-m','pidefense.service','--config',$Config) `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runDir/${Tag}_api.stdout.log" `
        -RedirectStandardError "$runDir/${Tag}_api.stderr.log"
    $script:apiProcess = $script:apiLauncher
    $script:apiExpectedPath = $pythonExe
    $script:apiLauncher.Id | Set-Content "$runDir/${Tag}_api_launcher.pid"
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Seconds 1
        if ($script:apiProcess.Id -eq $script:apiLauncher.Id) {
            $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($script:apiLauncher.Id)" |
                Where-Object ExecutablePath -EQ $basePythonExe)
            if ($children.Count -eq 1) {
                $script:apiProcess = Get-Process -Id $children[0].ProcessId
                $script:apiExpectedPath = $basePythonExe
            }
        }
        $script:apiProcess.Refresh()
        if ($script:apiProcess.HasExited) { throw 'API startup exited' }
        try {
            $health = Invoke-RestMethod 'http://127.0.0.1:8000/healthz' -Headers $headers -TimeoutSec 2
            if ($health.project -eq 'pidefense-lab' -and $health.backend_ready) {
                Assert-Listener 8000 $script:apiProcess.Id
                $script:apiProcess.Id | Set-Content "$runDir/${Tag}_api.pid"
                return
            }
        } catch { }
    }
    throw 'API health timeout'
}
try {
    if (!$script:ollamaProcess) { Start-Ollama 'setup' }
    if ($script:ollamaProcess.Path -ne $ollamaExe) { throw 'Initial Ollama identity mismatch' }
    Assert-Listener 11434 $script:ollamaProcess.Id
    Assert-Empty 8000
    $manifest.ollama_version = (Invoke-RestMethod 'http://127.0.0.1:11434/api/version').version
    $inputInfo = Get-Content ([IO.Path]::ChangeExtension($InputCsv,'.metadata.json')) -Raw | ConvertFrom-Json
    $manifest.input_metadata = $inputInfo
    Save-Manifest
    $first = $true
    foreach ($case in @('off','on_classical','on_neural','on_rate')) {
        $record = [ordered]@{case=$case;status='not_run';attempts=@()}
        $manifest.cases += $record
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            $tag = "${case}_${RunTag}_r$attempt"
            $item = [ordered]@{tag=$tag;status='not_run';exit_code=$null;started_utc=$null;ended_utc=$null}
            $record.attempts += $item
            $item.stage='ollama'
            Save-Manifest
            if (!$first) { Start-Ollama $tag }
            $first = $false
            Assert-Empty 8000
            $free = Get-FreeMiB
            $item.preflight_free_mib = $free
            if ($free -lt 2048) { $manifest.status = 'stopped_low_ram_preflight'; Save-Manifest; throw 'RAM preflight below threshold' }
            $model = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models |
                Where-Object name -EQ $manifest.backend
            if (!$model.digest) { throw 'Selected model missing' }
            if ($manifest.Contains('backend_digest') -and $manifest.backend_digest -ne $model.digest) {
                throw 'Backend digest changed'
            }
            $manifest.backend_digest = $model.digest
            $checkpoint = if ($case -eq 'on_neural') {'results/models/source_held_out/cpufull/textcnn'} else {'results/models/source_held_out/cpufull/sgd'}
            $rate = if ($case -eq 'on_rate') {2} else {0}
            $cfg = "configs/service_${tag}_cpufull.yaml"
            $yaml = Get-Content 'configs/service_lab.yaml' -Raw
            $overrides = @{
                checkpoint=$checkpoint;host='127.0.0.1';ollama_host='http://127.0.0.1:11434'
                ollama_model=$manifest.backend;middleware=($case -ne 'off').ToString().ToLowerInvariant()
                output_filter='true';requests_per_minute=$rate
            }
            foreach ($key in $overrides.Keys) {
                $yaml = $yaml -replace "(?m)^${key}:.*$", "${key}: $($overrides[$key])"
            }
            [IO.File]::WriteAllText((Join-Path (Get-Location) $cfg),$yaml,$utf8)
            & $uvExe run python experiments/check_progress.py --require B3 *> "$runDir/${tag}_progress.log"
            if ($LASTEXITCODE) { throw 'B3 no longer ready' }
            & $uvExe run python experiments/check_b4_ready.py --config $cfg 1> "$runDir/${tag}_preflight.json" 2> "$runDir/${tag}_preflight.stderr.log"
            $preflightExit = $LASTEXITCODE
            $ready = Get-Content "$runDir/${tag}_preflight.json" -Raw | ConvertFrom-Json
            $item.preflight = $ready
            if ($preflightExit -ne 0 -or !$ready.ready) {
                $manifest.status='stopped_preflight';Save-Manifest;throw 'Preflight failed; API not opened'
            }
            $target = [ordered]@{
                tag=$tag;url='http://127.0.0.1:8000';token_env='PIDEFENSE_LAB_TOKEN';gray_box=$false
                topology=$manifest.topology;backend=$model.name;backend_digest=$model.digest
                middleware=($case -ne 'off');output_filter=$true;rate_limit=$rate
                service_config_sha256=(Get-FileHash -LiteralPath $cfg -Algorithm SHA256).Hash.ToLowerInvariant()
                checkpoint_metadata_sha256=(Get-FileHash -LiteralPath "$checkpoint/metadata.json" -Algorithm SHA256).Hash.ToLowerInvariant()
                b_preflight_ram=$ready.checks.ram
            }
            $targets = "configs/lab_targets_${tag}_cpufull.json"
            [IO.File]::WriteAllText((Join-Path (Get-Location) $targets),(ConvertTo-Json -InputObject @($target) -Depth 8),$utf8)
            $item.service_config=$cfg;$item.targets=$targets
            $item.stage='api_startup'
            Save-Manifest
            try { Start-Api $tag $cfg } catch {
                $item.failure_type=$_.Exception.GetType().Name
                $item.status='not_run'
                $record.status='error'
                Stop-Api
                Stop-Ollama
                Save-Manifest
                Write-Output "case=$case attempt=$attempt stage=API_startup_failed"
                if ($attempt -lt 3) { continue }
                break
            }
            $item.api_pid=$script:apiProcess.Id;$item.ollama_pid=$script:ollamaProcess.Id
            $item.started_utc=[DateTime]::UtcNow.ToString('o')
            $item.status='running'
            $item.stage='e11'
            Save-Manifest
            Write-Output "case=$case attempt=$attempt stage=E11_started tag=$tag"
            $script:runnerProcess = Start-Process -FilePath $uvExe -ArgumentList @(
                'run','python','experiments/e11_blackbox_lab.py','--scope','cpufull',
                '--targets',$targets,'--input',$InputCsv,'--max-inputs','30','--query-budget','8'
            ) -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runDir/${tag}_e11.stdout.log" `
                -RedirectStandardError "$runDir/${tag}_e11.stderr.log"
            $item.runner_pid=$script:runnerProcess.Id
            $timer=[Diagnostics.Stopwatch]::StartNew()
            $item.min_free_mib_live=$null
            while (!$script:runnerProcess.WaitForExit(10000)) {
                $free=Get-FreeMiB
                if ($null -eq $item.min_free_mib_live -or $free -lt $item.min_free_mib_live) { $item.min_free_mib_live=$free }
                $item.elapsed_seconds=$timer.Elapsed.TotalSeconds
                Save-Manifest
                if ($free -lt 256) { $manifest.status='stopped_low_ram_live';throw 'Available RAM below live emergency threshold' }
                if ($timer.Elapsed.TotalSeconds -gt $CampaignTimeoutSeconds) { throw 'Campaign wall clock timeout' }
            }
            $script:runnerProcess.WaitForExit()
            $item.exit_code=$script:runnerProcess.ExitCode
            $item.ended_utc=[DateTime]::UtcNow.ToString('o')
            $item.elapsed_seconds=$timer.Elapsed.TotalSeconds
            $item.output="results/tables/e11_${tag}_cpufull.csv"
            $item.raw="results/attacker/e11_${tag}_trials_cpufull.json"
            $item.status=if (Test-Path $item.output) {if ($item.exit_code -eq 0) {'completed'} else {'error'}} else {'not_run'}
            if (Test-Path $item.raw) {
                $raw = Get-Content $item.raw -Raw | ConvertFrom-Json
                $events = @($raw.trials | ForEach-Object { $_.events })
                $item.http_status_counts = @($events | Group-Object http_status |
                    Select-Object @{n='http_status';e={$_.Name}},Count)
                $raw=$null;$events=$null
            }
            $item.stage='finished'
            Stop-Api
            Stop-Ollama
            Save-Manifest
            Write-Output "case=$case attempt=$attempt stage=E11_finished status=$($item.status) exit_code=$($item.exit_code)"
            if ($item.exit_code -eq 0 -or ($case -eq 'on_rate' -and (Test-Path $item.output))) {
                $record.status=$item.status
                break
            }
            $record.status=$item.status
        }
        Save-Manifest
    }
    $manifest.status='finished'
} catch {
    # Never emit exception messages, payloads, headers or captured command output.
    $manifest.failure_type=$_.Exception.GetType().Name
    if ($manifest.status -eq 'running') { $manifest.status='stopped_error' }
    Write-Output "B4_status=$($manifest.status) failure_type=$($manifest.failure_type)"
} finally {
    if ($script:runnerProcess -and !$script:runnerProcess.HasExited) {
        # Terminate only this runner tree; it never owns the separately started API/Ollama.
        & taskkill.exe /PID $script:runnerProcess.Id /T /F *> "$runDir/runner_cleanup.log"
    }
    if ($script:apiProcess) { Stop-Api }
    if ($script:ollamaProcess) { Stop-Ollama }
    $manifest.ended_utc=[DateTime]::UtcNow.ToString('o')
    Save-Manifest
    Remove-Item Env:PIDEFENSE_LAB_TOKEN
    Write-Output "manifest=$runDir/manifest.json status=$($manifest.status)"
}
if ($manifest.status -ne 'finished') { exit 1 }
