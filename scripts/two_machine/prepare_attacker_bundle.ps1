# Authorized-testing-only: explicit allowlist; no weights, environment, logs or transcripts.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$TargetsPath,
    [Parameter(Mandatory)][string]$InputCsvPath,
    [string]$OutputDirectory
)
. "$PSScriptRoot/common.ps1"
Push-Location (Resolve-Path "$PSScriptRoot/../..")
try {
    uv run python scripts/two_machine/lab_tools.py validate --targets $TargetsPath
    if ($LASTEXITCODE) { throw 'Manifest khong hop le' }
    if (!$OutputDirectory) {
        $OutputDirectory = 'results/bundles/attacker_' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
    }
    $destination = [IO.Path]::GetFullPath((Join-Path $PWD $OutputDirectory))
    $bundleRoot = [IO.Path]::GetFullPath((Join-Path $PWD 'results/bundles')) + [IO.Path]::DirectorySeparatorChar
    if (!$destination.StartsWith($bundleRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Dich phai nam trong results/bundles'
    }
    if (Test-Path -LiteralPath $destination) { throw 'Khong ghi de bundle cu' }
    $sourceCsv = (Resolve-Path -LiteralPath $InputCsvPath).Path
    $dataRoot = [IO.Path]::GetFullPath((Join-Path $PWD 'data/lab_inputs')) + [IO.Path]::DirectorySeparatorChar
    if (!$sourceCsv.StartsWith($dataRoot, [StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetExtension($sourceCsv) -ne '.csv') { throw 'Chi dung CSV export trong data/lab_inputs' }
    $parent = [IO.Path]::ChangeExtension($sourceCsv, '.metadata.json')
    if (!(Test-Path -LiteralPath $parent)) { throw 'Thieu metadata CSV' }
    $files = @('pyproject.toml','uv.lock','README.md',
        'experiments/e11_blackbox_lab.py','experiments/extended_common.py',
        'experiments/extended_plotting.py','experiments/lab_resources.py',
        'experiments/lab_runtime.py','experiments/export_lab_inputs.py',
        'scripts/two_machine/run_attacker_a.ps1','scripts/two_machine/common.ps1',
        'scripts/two_machine/lab_tools.py','docs/HUONG_DAN_2_MAY.md')
    $files += @(Get-ChildItem src/pidefense -Recurse -File | Where-Object Extension -in '.py','.json' |
        ForEach-Object { [IO.Path]::GetRelativePath($PWD, $_.FullName) })
    foreach ($file in $files) {
        $out = Join-Path $destination $file
        New-Item -ItemType Directory -Path (Split-Path $out) -Force | Out-Null
        Copy-Item -LiteralPath $file -Destination $out
    }
    New-Item -ItemType Directory -Path "$destination/configs","$destination/data/lab_inputs" -Force | Out-Null
    Copy-Item -LiteralPath $TargetsPath -Destination "$destination/configs/targets.json"
    Copy-Item -LiteralPath $sourceCsv -Destination "$destination/data/lab_inputs/inputs.csv"
    Copy-Item -LiteralPath $parent -Destination "$destination/data/lab_inputs/inputs.metadata.json"
    $inputMeta = Get-Content -LiteralPath $parent -Raw | ConvertFrom-Json
    if ($inputMeta.PSObject.Properties.Name -contains 'split_members_reference') {
        $reference = $inputMeta.split_members_reference
        $referencePath = (Resolve-Path -LiteralPath $reference.path).Path
        $tableRoot = [IO.Path]::GetFullPath((Join-Path $PWD 'results/tables')) + [IO.Path]::DirectorySeparatorChar
        if (!$referencePath.StartsWith($tableRoot, [StringComparison]::OrdinalIgnoreCase) -or
            [IO.Path]::GetExtension($referencePath) -ne '.json' -or
            (Get-FileHash -LiteralPath $referencePath -Algorithm SHA256).Hash -ne $reference.sha256) {
            throw 'Split manifest khong hop le'
        }
        $referenceOut = Join-Path $destination ([IO.Path]::GetRelativePath($PWD, $referencePath))
        New-Item -ItemType Directory -Path (Split-Path $referenceOut) -Force | Out-Null
        Copy-Item -LiteralPath $referencePath -Destination $referenceOut
    }
    $commit = git rev-parse HEAD
    if ($LASTEXITCODE) { throw 'Khong doc duoc commit nguon' }
    [IO.File]::WriteAllText("$destination/.archive-commit", $commit.Trim(), [Text.Encoding]::ASCII)
    @'
# Máy A: chỉ kiểm thử demo B được cho phép
Mở PowerShell 7 tại thư mục này. Cài Python 3.11+ và uv trước.
uv sync --locked
./scripts/two_machine/run_attacker_a.ps1 -TargetsPath configs/targets.json -InputCsvPath data/lab_inputs/inputs.csv
Nhập cùng token B khi được hỏi. B phải đang chạy đúng case của targets.json.
Kết quả nằm trong results/tables; transcript chỉ nằm trong results/attacker, không commit.
Đọc docs/HUONG_DAN_2_MAY.md để thu bằng chứng mạng và dọn firewall trên B.
Bundle chụp mã working tree; source_commit là commit nền, file hashes ghi mã thực được copy.
'@ | Set-Content -LiteralPath "$destination/QUICKSTART.md" -Encoding utf8
    $hashes = @{}
    Get-ChildItem -LiteralPath $destination -Recurse -File -Force | ForEach-Object {
        $hashes[[IO.Path]::GetRelativePath($destination, $_.FullName)] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    @{ source_commit = $commit.Trim(); source_dirty = [bool](git status --porcelain); source_format = 'working-tree allowlist bundle'; files_sha256 = $hashes } |
        ConvertTo-Json -Depth 6 | Set-Content -LiteralPath "$destination/bundle_manifest.json" -Encoding utf8
    # Enumerate once: wildcard plus explicit dotfile duplicates the marker on Windows.
    $archiveFiles = @(Get-ChildItem -LiteralPath $destination -Force | ForEach-Object FullName)
    Compress-Archive -LiteralPath $archiveFiles -DestinationPath "$destination.zip" -ErrorAction Stop
    Write-Output "Bundle: $destination.zip"
} finally { Pop-Location }
