#!/usr/bin/env python3
"""Recursos do host Linux: equivalente de resource_readiness.ps1 e do snapshot do manifesto.

A margem virtual do Windows (CommitLimit - CommittedBytes) não tem equivalente direto: com
vm.overcommit_memory=0 o Linux não impõe CommitLimit e Committed_AS pode passar dele. Aqui a
margem é MemAvailable + SwapFree, o que ainda pode ser alocado sem OOM.
"""
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

MIN_AVAILABLE_MB = 512
MIN_HEADROOM_MB = 6144
MAX_CPU_PERCENT = 50


def parse_meminfo(text):
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(':')
        values[key] = int(rest.split()[0])  # kB
    return {'available_mb': values['MemAvailable'] // 1024,
            'committed_bytes': values['Committed_AS'] * 1024,
            'commit_limit_bytes': values['CommitLimit'] * 1024,
            'swap_free_mb': values['SwapFree'] // 1024,
            'headroom_mb': (values['MemAvailable'] + values['SwapFree']) // 1024}


def cpu_times():
    fields = [int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
    return sum(fields), fields[3] + fields[4]  # total, idle + iowait


def sample():
    total0, idle0 = cpu_times()
    time.sleep(1)  # LoadPercentage do Windows também é média de ~1 s
    total1, idle1 = cpu_times()
    host = parse_meminfo(Path('/proc/meminfo').read_text())
    host['cpu_percent'] = round(100 * (1 - (idle1 - idle0) / max(total1 - total0, 1)))
    return host


def ready(host):
    return (host['available_mb'] >= MIN_AVAILABLE_MB and host['headroom_mb'] >= MIN_HEADROOM_MB
            and host['cpu_percent'] <= MAX_CPU_PERCENT)


def write_status(path, message):
    if not path:
        return
    try:
        Path(path).write_text(message + '\n', encoding='utf-8')
    except OSError:
        print(f'Não foi possível atualizar o estado em {path}; veja o log do processo.', file=sys.stderr)


def wait(status_path=None, minutes=30):
    deadline = time.monotonic() + minutes * 60
    stable = 0
    while time.monotonic() < deadline:
        host = sample()
        stable = stable + 1 if ready(host) else 0
        message = (f"{datetime.now().astimezone().isoformat()} Aguardando recursos: CPU={host['cpu_percent']}% "
                   f"disponivel={host['available_mb']}MB margem_virtual={host['headroom_mb']}MB amostras_estaveis={stable}/3")
        write_status(status_path, message)
        print(message, flush=True)
        if stable >= 3:
            return
        time.sleep(15)
    raise RuntimeError('Execucao nao iniciada: recursos permaneceram abaixo dos limites por 30 minutos.')


if __name__ == '__main__':
    try:
        if sys.argv[1:2] == ['wait']:
            wait(sys.argv[2] if len(sys.argv) > 2 else None)
        elif sys.argv[1:2] == ['sample']:
            host = sample()
            host['timestamp_utc'] = datetime.now(timezone.utc).isoformat()
            print(host)
        else:
            raise ValueError('Uso: host_resources.py {wait [status]|sample}')
    except Exception as exc:
        print(f'Erro nos recursos do host: {exc}', file=sys.stderr)
        sys.exit(1)
