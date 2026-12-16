#!/usr/bin/env python3
"""Confere o volume produzido contra a carga teórica do cenário."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

RATES = {'reduzida': 62.2, 'intermediaria': 124.4, 'completa': 248.8}


def audit(metrics, label):
    metrics = Path(metrics)
    params = dict(line.split('=', 1) for line in (metrics / 'parameters.env').read_text(encoding='utf-8').splitlines() if '=' in line)
    duration = int(params['EXECUTION_TIME_SECONDS'])
    matches = re.findall(r'(\d+) mensagens aceitas localmente, (\d+) confirmadas pelo broker em \d+s', (metrics / 'generator.log').read_text(encoding='utf-8', errors='replace'))
    if not matches or duration <= 0:
        raise ValueError('volume produzido ou duração indisponível')
    accepted, produced = map(int, matches[-1])
    if accepted != produced:
        raise ValueError(f'gerador: {accepted} aceitas localmente e {produced} confirmadas pelo broker')
    nominal = RATES[label]
    markers = json.loads((metrics / 'generation_markers.json').read_text(encoding='utf-8'))
    assets, instants = {}, Counter()
    with (metrics / 'generation_ledger_v1.jsonl').open(encoding='utf-8') as ledger:
        for line in ledger:
            record = json.loads(line)
            if record['type'] != 'event':
                continue
            location, created = record['data']['location'], record['data']['created_mono_ns']
            first, last, count = assets.get(location, (created, created, 0))
            assets[location] = (min(first, created), max(last, created), count + 1)
            instants[created] += 1
    if not assets:
        raise ValueError('ledger sem eventos')
    # Primeiro ao último evento: os marcos incluem a partida das threads e reprovariam validações curtas.
    effective = (max(a[1] for a in assets.values()) - min(a[0] for a in assets.values())) / 1e9
    if effective <= 0:
        raise ValueError('duração efetiva indisponível no ledger')
    delays = [(a[0] - markers['start_ns']) / 1e9 for a in assets.values()]
    active = [(a[1] - a[0]) / 1e9 for a in assets.values()]
    # Minutos cheios contados do primeiro evento: desde o marco, o primeiro incluiria a partida das threads.
    origin = min(a[0] for a in assets.values())
    minutes = Counter()
    for created, count in instants.items():
        minutes[(created - origin) // 60_000_000_000] += count
    per_minute = [minutes[i] for i in range(int(effective // 60))]
    realized = produced / effective
    ratio = realized / nominal
    result = {'theoretical_messages_per_second': nominal, 'nominal_duration_seconds': duration,
              'messages_produced': produced, 'messages_per_nominal_second': produced / duration,
              'effective_duration_seconds': effective, 'messages_per_effective_second': realized,
              'generation_markers': markers, 'active_assets': len(assets),
              'first_event_delay_seconds': {'min': min(delays), 'max': max(delays)},
              'asset_active_seconds': {'min': min(active), 'max': max(active)},
              'messages_per_full_minute': {'counts': per_minute, 'min': min(per_minute, default=None),
                                           'max': max(per_minute, default=None)},
              'ratio_to_theoretical': ratio, 'accepted_ratio': [0.95, 1.05],
              'minimum_minute_ratio': 0.9}
    (metrics / 'workload_audit.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    if len(assets) != int(params['ACTIVE_ASSET_COUNT']):
        raise ValueError(f"ledger tem {len(assets)} ativos; esperados {params['ACTIVE_ASSET_COUNT']}")
    if min(active) < duration - 30:
        raise ValueError(f'intervalo ativo de {min(active):.1f}s em um ativo; mínimo {duration - 30}s')
    if not 0.95 <= ratio <= 1.05:
        raise ValueError(f'volume produzido equivale a {ratio:.1%} do teórico; consulte workload_audit.json')
    worst = min(per_minute, default=None)
    if worst is not None and worst < 0.9 * nominal * 60:
        raise ValueError(f'minuto {per_minute.index(worst) + 1} com {worst / (nominal * 60):.1%} da taxa teórica; mínimo 90%')
    print(f'Carga conferida: {realized:.2f} mensagens por segundo efetivo ({ratio:.1%} da taxa teórica)')


if __name__ == '__main__':
    try:
        audit(sys.argv[1], sys.argv[2])
    except Exception as exc:
        print(f'Auditoria de carga falhou: {exc}', file=sys.stderr)
        sys.exit(1)
