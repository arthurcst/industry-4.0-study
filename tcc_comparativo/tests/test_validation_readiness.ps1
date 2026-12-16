$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$temp = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path (Join-Path $temp 'scripts'), (Join-Path $temp 'logs') -Force | Out-Null
try {
    $controller = Get-Content (Join-Path $root 'scripts/run_validated_cycle.ps1') -Raw
    $controller = $controller.Replace('& $bash start_experiment.sh $profile --seed 20261101', 'Add-Content -LiteralPath $env:TEST_EVENTS -Value start; $global:LASTEXITCODE = 0')
    $controller = $controller.Replace('& $bash run_all_experiments.sh --workloads completa --start-run $PrimeiraReplica', '$global:LASTEXITCODE = 0')
    $controller = $controller.Replace('& $bash run_all_experiments.sh', '$global:LASTEXITCODE = 0')
    Set-Content (Join-Path $temp 'scripts/run_validated_cycle.ps1') $controller
    $mock = 'function Write-ExperimentStatus([string]$Path, [string]$Message) {}' + "`n" + 'function Wait-ResourceReadiness([string]$Path) { Add-Content -LiteralPath $env:TEST_EVENTS -Value guard; if ($env:TEST_FAIL_GUARD -eq "1") { throw "timeout simulado" } }'
    Set-Content (Join-Path $temp 'scripts/resource_readiness.ps1') $mock
    $env:TEST_EVENTS = Join-Path $temp 'events.txt'
    $manifest = Join-Path $temp 'manifest.json'
    Set-Content $manifest '{}'
    & powershell.exe -NoProfile -File (Join-Path $temp 'scripts/run_validated_cycle.ps1') -NovaSerie -SeriesId serie_test -ManifestPath $manifest -AguardarRecursos
    if ($LASTEXITCODE -ne 0 -or ((Get-Content $env:TEST_EVENTS) -join ',') -ne 'guard,start,guard,start,guard,start') { throw 'Quantidade ou ordem das guardas incorreta' }
    Remove-Item $env:TEST_EVENTS
    & powershell.exe -NoProfile -File (Join-Path $temp 'scripts/run_validated_cycle.ps1') -NovaSerie -SeriesId serie_test -ManifestPath $manifest
    if ($LASTEXITCODE -ne 0 -or ((Get-Content $env:TEST_EVENTS) -join ',') -ne 'start,start,start') { throw 'Guarda chamada sem opção' }
    Remove-Item $env:TEST_EVENTS
    $env:TEST_FAIL_GUARD = '1'
    $ErrorActionPreference = 'Continue'
    & powershell.exe -NoProfile -File (Join-Path $temp 'scripts/run_validated_cycle.ps1') -NovaSerie -SeriesId serie_test -ManifestPath $manifest -AguardarRecursos 2>$null
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -eq 0 -or ((Get-Content $env:TEST_EVENTS) -join ',') -ne 'guard') { throw 'Falha na guarda não interrompeu validação' }
    Write-Output 'Três validações, opt-in e interrupção verificados'
} finally {
    Remove-Item Env:TEST_EVENTS, Env:TEST_FAIL_GUARD -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $temp -Recurse -Force
}


