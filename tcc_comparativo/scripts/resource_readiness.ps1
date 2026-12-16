param([switch]$Wait, [string]$StatusPath)
function Test-ResourceReadiness([double]$AvailableMB, [double]$CommitHeadroomMB, [double]$CpuPercent) {
    return $AvailableMB -ge 512 -and $CommitHeadroomMB -ge 6144 -and $CpuPercent -le 50
}

function Write-ExperimentStatus([string]$Path, [string]$Message) {
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try { Set-Content -LiteralPath $Path -Value $Message -ErrorAction Stop; return }
        catch { if ($attempt -lt 5) { Start-Sleep -Milliseconds 300 } }
    }
    Write-Warning "Não foi possível atualizar o estado em $Path; veja o log do processo."
}


function Wait-ResourceReadiness([string]$StatusPath) {
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    $stable = 0
    while ($timer.Elapsed.TotalMinutes -lt 30) {
        $memory = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
        $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
        $headroom = ($memory.CommitLimit - $memory.CommittedBytes) / 1MB
        if (Test-ResourceReadiness $memory.AvailableMBytes $headroom $cpu.LoadPercentage) { $stable++ } else { $stable = 0 }
        $message = "$(Get-Date -Format o) Aguardando recursos: CPU=$($cpu.LoadPercentage)% disponivel=$($memory.AvailableMBytes)MB margem_virtual=$([math]::Round($headroom))MB amostras_estaveis=$stable/3"
        if ($StatusPath) { Write-ExperimentStatus $StatusPath $message }
        Write-Output $message
        if ($stable -ge 3) { return }
        Start-Sleep -Seconds 15
    }
    throw 'Execucao nao iniciada: recursos permaneceram abaixo dos limites por 30 minutos.'
}

if ($Wait) { $ErrorActionPreference = 'Stop'; Wait-ResourceReadiness $StatusPath }
