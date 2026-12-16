"""Exporta vazão apenas após reconciliação integral e checagem dos marcos."""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from confirmation_windows import confirmation_windows
from validate_experiment import validate


def batch_cycles(pairs, start_ns):
    """Agrupa pares (confirmação, criação) do batch em ciclos do cron."""
    groups = []
    for confirmed, created in sorted(pairs):
        # shortcut: supõe ciclo sem pausa interna > 60 s; rever se o período do cron mudar
        if not groups or confirmed - groups[-1][-1][0] > 60_000_000_000:
            groups.append([])
        groups[-1].append((confirmed, created))
    cycles = [{'first_offset_s': (group[0][0] - start_ns) / 1e9, 'last_offset_s': (group[-1][0] - start_ns) / 1e9,
               'count': len(group), 'max_latency_s': max(c - o for c, o in group) / 1e9} for group in groups]
    return {'first_cycle_offset_s': cycles[0]['first_offset_s'] if cycles else None,
            'cycle_spacing_s': [b['first_offset_s'] - a['first_offset_s'] for a, b in zip(cycles, cycles[1:])],
            'max_latency_s': max((c['max_latency_s'] for c in cycles), default=None), 'cycles': cycles}


def export(metrics, label):
    metrics = Path(metrics)
    # A validação existente rejeita dados ausentes, duplicados e não reconciliados.
    validate(metrics, label)
    generation = json.loads((metrics / 'generation_markers.json').read_text(encoding='utf-8'))
    observations = [json.loads((metrics / f'observation_end_{approach}.json').read_text(encoding='utf-8'))
                    for approach in ('batch', 'stream')]
    clock = generation['clock_id']
    if not clock or any(marker['clock_id'] != clock for marker in observations):
        raise ValueError('Marcos usam relógios incompatíveis')
    observation_end = min(int(marker['end_ns']) for marker in observations)
    timestamps = {}
    batch_pairs = []
    for approach in ('batch', 'stream'):
        values = []
        with (metrics / f'latency_{approach}.csv').open(newline='', encoding='utf-8') as source:
            for row in csv.reader(source):
                if len(row) != 6 or row[5] != clock:
                    raise ValueError(f'{approach}: confirmação ou relógio inválido')
                values.append(int(row[4]))
                if approach == 'batch':
                    batch_pairs.append((int(row[4]), int(row[3])))
        outside = sum(value >= observation_end for value in values)
        if outside:
            raise ValueError(f'{approach}: {outside} confirmações no limite ou após fim da cobertura comum; exportação rejeitada')
        timestamps[approach] = values
    rows = confirmation_windows(int(generation['start_ns']), int(generation['end_ns']),
                                observation_end, timestamps)
    for approach, values in timestamps.items():
        if sum(row[approach + '_count'] for row in rows) != len(values):
            raise ValueError(f'{approach}: soma das janelas difere das confirmações reconciliadas')
    cycles = batch_cycles(batch_pairs, int(generation['start_ns']))
    log = metrics / 'batch.log'
    cycles['skipped_ticks'] = (log.read_text(encoding='utf-8', errors='replace').count('Processamento batch já ativo')
                               if log.exists() else None)
    destination = metrics / f'confirmation_throughput_{label}.csv'
    with destination.open('x', newline='', encoding='utf-8') as output:
        fields = ['phase', 'start_ns', 'end_ns', 'duration_s', 'partial',
                  'batch_count', 'batch_per_s', 'stream_count', 'stream_per_s']
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with (metrics / f'batch_cycles_{label}.json').open('x', encoding='utf-8') as output:
        json.dump(cycles, output, indent=2)
    print(f'Vazão de confirmações: {destination}')


if __name__ == '__main__':
    try:
        export(sys.argv[1], sys.argv[2])
    except Exception as exc:
        print(f'Exportação de vazão indisponível: {exc}', file=sys.stderr)
        sys.exit(1)

