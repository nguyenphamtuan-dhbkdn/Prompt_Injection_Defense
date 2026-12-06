# Authorized-testing-only: sends evaluation inputs only to the owned B project API.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$TargetsPath,
    [Parameter(Mandatory)][string]$InputCsvPath,
    [ValidateRange(1,30)][int]$MaxInputs = 30,
    [ValidateRange(1,256)][int]$QueryBudget = 8
)
. "$PSScriptRoot/common.ps1"
Push-Location (Resolve-Path "$PSScriptRoot/../..")
try {
    Set-LabToken
    # LabClient refuses proxies, redirects, public URLs and foreign project markers.
    uv run python scripts/two_machine/lab_tools.py health --targets $TargetsPath
    if ($LASTEXITCODE) { throw 'Dung: healthz cua B chua xac nhan project/backend' }
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
    $evidenceDir = New-Item -ItemType Directory -Path "results/two_machine/A_$stamp" -Force
    Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath "$evidenceDir/A_network.json" -Encoding utf8
    uv run python experiments/e11_blackbox_lab.py --scope cpufull --targets $TargetsPath --input $InputCsvPath --max-inputs $MaxInputs --query-budget $QueryBudget
    $campaignExit = $LASTEXITCODE
    $targets = Get-Content -LiteralPath $TargetsPath -Raw | ConvertFrom-Json
    foreach ($target in $targets) {
        $summary = "results/tables/e11_$($target.tag)_cpufull_summary.csv"
        if (Test-Path -LiteralPath $summary) {
            Write-Output "Summary: $summary"
            Import-Csv -LiteralPath $summary | Select-Object technique,completed,errors,skipped,guard_bypass_rate,automated_violation_rate | Format-Table -AutoSize
        }
    }
    Write-Output "E11 exit: $campaignExit (429 van duoc giu la error; khong doi thanh thanh cong)"
    exit $campaignExit
} finally {
    Remove-Item Env:PIDEFENSE_LAB_TOKEN -ErrorAction SilentlyContinue
    Pop-Location
}
