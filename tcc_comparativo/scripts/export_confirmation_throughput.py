"""Exporta vazão apenas após reconciliação integral e checagem dos marcos."""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from confirmation_windows import confirmation_windows
from validate_experiment import validate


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
    for approach in ('batch', 'stream'):
        values = []
        with (metrics / f'latency_{approach}.csv').open(newline='', encoding='utf-8') as source:
            for row in csv.reader(source):
                if len(row) != 6 or row[5] != clock:
                    raise ValueError(f'{approach}: confirmação ou relógio inválido')
                values.append(int(row[4]))
        outside = sum(value >= observation_end for value in values)
        if outside:
            raise ValueError(f'{approach}: {outside} confirmações no limite ou após fim da cobertura comum; exportação rejeitada')
        timestamps[approach] = values
    rows = confirmation_windows(int(generation['start_ns']), int(generation['end_ns']),
                                observation_end, timestamps)
    for approach, values in timestamps.items():
        if sum(row[approach + '_count'] for row in rows) != len(values):
            raise ValueError(f'{approach}: soma das janelas difere das confirmações reconciliadas')
    destination = metrics / f'confirmation_throughput_{label}.csv'
    with destination.open('x', newline='', encoding='utf-8') as output:
        fields = ['phase', 'start_ns', 'end_ns', 'duration_s', 'partial',
                  'batch_count', 'batch_per_s', 'stream_count', 'stream_per_s']
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f'Vazão de confirmações: {destination}')


if __name__ == '__main__':
    try:
        export(sys.argv[1], sys.argv[2])
    except Exception as exc:
        print(f'Exportação de vazão indisponível: {exc}', file=sys.stderr)
        sys.exit(1)

