$ErrorActionPreference = 'Stop'
$source = Get-Content (Join-Path $PSScriptRoot '../scripts/resource_readiness.ps1') -Raw
$source = $source.Replace('$timer.Elapsed.TotalMinutes -lt 30', '$script:checks++ -lt 2')
Invoke-Expression $source
$script:checks = 0
function Get-CimInstance([string]$ClassName) {
    if ($ClassName -eq 'Win32_Processor') { return [pscustomobject]@{ LoadPercentage = 100 } }
    return [pscustomobject]@{ CommitLimit = 0; CommittedBytes = 0; AvailableMBytes = 0 }
}
function Start-Sleep { }
$failed = $false
try { Wait-ResourceReadiness '' | Out-Null } catch { $failed = $_.ToString() -match '30 minutos' }
if (-not $failed -or $script:checks -ne 3) { throw 'Timeout simulado não interrompeu espera' }
Write-Output 'Timeout simulado verificado'
