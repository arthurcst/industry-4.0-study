#!/usr/bin/env python3
"""Audita cobertura pontual; intervalo máximo de 30 s não garante ausência de picos.

Contrato v2: resource_lifecycle_LABEL.json contém generation_start, generation_end,
drain_end e containers (name, container_id, started_at, finished_at, restart_count).
A lista deve ser um inventário completo e comprovado da execução, indicado por
inventory_complete=true. Ausência de evidência impede aprovação.
"""
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

LIMIT_SECONDS = 30


def timestamp(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timestamp sem fuso horário')
    return result


def validate_clock_probes(records, required, max_error_ns):
    """Critério configurável para associação de recursos; pressupõe ausência de saltos entre sondagens."""
    if not isinstance(max_error_ns, int) or isinstance(max_error_ns, bool) or max_error_ns <= 0:
        raise ValueError('limite de erro de relógio explícito e positivo é obrigatório')
    grouped = {}
    for r in records:
        if r.get('status') != 'ok':
            raise ValueError('sondagem de relógio falhou')
        key = (r['sample_timestamp_utc'], r['container_id'])
        position = r['probe_position']
        if position not in ('before', 'after') or position in grouped.setdefault(key, {}):
            raise ValueError('sondagem duplicada ou posição inválida')
        hw0, hw1, hm0, hm1, cw, cm = (r[k] for k in ('host_wall_before_ns', 'host_wall_after_ns', 'host_mono_before_ns', 'host_mono_after_ns', 'container_wall_ns', 'container_mono_ns'))
        if not all(isinstance(x, int) for x in (hw0, hw1, hm0, hm1, cw, cm)) or hw1 < hw0 or hm1 < hm0:
            raise ValueError('intervalo de sondagem inválido')
        if abs((hw1-hw0)-(hm1-hm0)) > max_error_ns or hm1-hm0 > max_error_ns:
            raise ValueError('salto ou duração de sondagem excessiva')
        lower, upper = cw-hw1, cw-hw0
        if max(abs(lower), abs(upper)) > max_error_ns:
            raise ValueError('offset ou incerteza excede limite')
        grouped[key][position] = r
    for key in required:
        pair = grouped.get(key, {})
        if set(pair) != {'before', 'after'}:
            raise ValueError('sondagens antes e depois da amostra são obrigatórias')
        a, b = pair['before'], pair['after']
        if b['host_mono_before_ns'] < a['host_mono_after_ns'] or b['container_mono_ns'] < a['container_mono_ns']:
            raise ValueError('ordem monotônica inválida')
        if abs((b['container_wall_ns']-a['container_wall_ns'])-(b['container_mono_ns']-a['container_mono_ns'])) > max_error_ns:
            raise ValueError('salto de relógio no container')
        if abs((b['host_wall_before_ns']-a['host_wall_after_ns'])-(b['host_mono_before_ns']-a['host_mono_after_ns'])) > max_error_ns:
            raise ValueError('salto de relógio no host')
    return True


def audit(metrics, label, diagnostic=False):
    metrics = Path(metrics)
    result = {'schema_version': 2, 'max_gap_limit_seconds': LIMIT_SECONDS,
              'interpretation': 'Amostras pontuais; não estima uso entre amostras.',
              'containers': [], 'errors': []}
    errors = result['errors']
    try:
        manifest = json.loads((metrics / f'resource_lifecycle_{label}.json').read_text(encoding='utf-8'))
        if manifest.get('schema_version') != 2 or manifest.get('inventory_complete') is not True:
            raise ValueError('inventário de ciclo de vida ausente, incompleto ou de versão incompatível')
        start, end, drain, observed = (timestamp(manifest[k]) for k in ('generation_start', 'generation_end', 'drain_end', 'observation_end'))
        collector_end = timestamp(manifest['collector_end'])
        if collector_end < observed or collector_end < drain:
            raise ValueError('coletor encerrou antes da observação ou da drenagem')
        if not start < end <= drain or observed < end:
            raise ValueError('janelas de geração e drenagem inválidas')
        generation = json.loads((metrics / 'generation_markers.json').read_text(encoding='utf-8'))
        clock_id = generation.get('clock_id')
        if not clock_id:
            raise ValueError('relógio do gerador ausente')
        markers = {}
        for approach in ('batch', 'stream'):
            marker = json.loads((metrics / f'observation_end_{approach}.json').read_text(encoding='utf-8'))
            if marker.get('clock_id') != clock_id or not isinstance(marker.get('end_ns'), int):
                raise ValueError(f'marco {approach} inválido')
            before, after, wall = (marker[k] for k in ('wall_monotonic_before_ns', 'wall_monotonic_after_ns', 'wall_time_ns'))
            if not all(isinstance(x, int) for x in (before, after, wall)) or not before <= after == marker['end_ns']:
                raise ValueError(f'marco {approach}: intervalo de relógio inválido')
            markers[approach] = datetime.fromtimestamp(wall / 1_000_000_000, timezone.utc)
            result.setdefault('clock_limitations', []).append(f'{approach}: associação UTC depende da sincronização não demonstrada entre host e container; intervalo monotônico {after - before} ns')
            if not end <= markers[approach] or (markers[approach] - observed).total_seconds() > LIMIT_SECONDS:
                raise ValueError(f'marco {approach} fora da observação')
        event_file = metrics / f'docker_stats_{label}.events'
        if not event_file.exists():
            raise ValueError('eventos de coleta ausentes')
        result['collector_events'] = event_file.read_text(encoding='utf-8').splitlines()
        containers = manifest['containers']
        if not containers or len({c['container_id'] for c in containers}) != len(containers):
            raise ValueError('inventário vazio ou com IDs duplicados')
        for required in ('sensor_generator', 'batch_consumer', 'stream_consumer', 'postgres', 'influxdb', 'mosquitto'):
            if not any(c['name'] == required for c in containers):
                errors.append(f'container obrigatório ausente: {required}')
        error_file = metrics / f'docker_stats_{label}.errors'
        if not error_file.exists() or error_file.read_text(encoding='utf-8').strip():
            errors.append('arquivo de erros ausente ou contém falhas de coleta')
        rows = {}
        clock_required = set()
        sample_bounds = {}
        with (metrics / f'docker_stats_{label}.csv').open(newline='', encoding='utf-8') as source:
            reader = csv.DictReader(source)
            required = {'timestamp', 'container_id', 'name', 'cpu_perc', 'mem_usage', 'command_start_utc', 'command_end_utc'}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError('CSV sem campos obrigatórios da coleta versionada')
            for row in reader:
                t = timestamp(row['timestamp'])
                call_start, call_end = timestamp(row['command_start_utc']), timestamp(row['command_end_utc'])
                if t != call_start or call_end < call_start:
                    raise ValueError('intervalo de chamada inválido')
                if not re.fullmatch(r'\d+(?:\.\d+)?%', row['cpu_perc'].strip()) or not re.fullmatch(r'\d+(?:\.\d+)?(?:B|KiB|MiB|GiB|TiB)', row['mem_usage'].split('/')[0].strip(), re.I):
                    raise ValueError('métrica de CPU ou memória inválida')
                matches = [c['container_id'] for c in containers if row['container_id'] and (c['container_id'].startswith(row['container_id']) or row['container_id'].startswith(c['container_id']))]
                if len(matches) != 1:
                    raise ValueError('ID de container desconhecido ou ambíguo')
                entries = rows.setdefault(matches[0], [])
                if entries and t <= entries[-1][0]:
                    raise ValueError('timestamps duplicados ou fora de ordem')
                entries.append((t, row['name']))
                if row['name'] in ('batch_consumer', 'stream_consumer'):
                    key = (row['command_start_utc'], matches[0])
                    clock_required.add(key)
                    sample_bounds[key] = (call_start, call_end)
        for c in containers:
            name, cid = c['name'], c['container_id']
            if not cid or not isinstance(c['restart_count'], int) or c['restart_count'] < 0:
                raise ValueError('identidade ou contagem de reinícios inválida')
            if c['restart_count']:
                errors.append(f'{name}: reinícios detectados')
            life_start = timestamp(c['started_at'])
            life_end = timestamp(c['finished_at']) if c['finished_at'] else observed
            if c['finished_at'] and life_end > collector_end:
                raise ValueError(f'{name}: coletor encerrou antes da parada')
            if (life_end - observed).total_seconds() > LIMIT_SECONDS:
                raise ValueError(f'{name}: fim da vida distante da observação')
            if name in ('batch_consumer', 'stream_consumer'):
                marker = markers[name.split('_')[0]]
                if marker > life_end:
                    errors.append(f'{name}: marco após fim da vida')
            if life_end < life_start:
                raise ValueError(f'{name}: vida inválida')
            if name in ('batch_consumer', 'stream_consumer', 'postgres', 'influxdb', 'mosquitto') and (life_start > start or life_end < drain):
                errors.append(f'{name}: vida não cobre geração e drenagem')
            if name == 'sensor_generator' and (life_start > start or life_end < end):
                errors.append(f'{name}: vida não cobre geração')
            for phase, a, b in (('geracao', start, end), ('drenagem', end, drain), ('encerramento', drain, life_end)):
                if name == 'sensor_generator' and phase != 'geracao':
                    continue
                a, b = max(a, life_start), min(b, life_end)
                if b <= a:
                    continue
                all_times = sorted(t for t, n in rows.get(cid, []) if n == name and life_start <= t <= life_end)
                times = [t for t in all_times if a <= t <= b]
                if not times and phase == 'encerramento':
                    previous = [t for t in all_times if t < a]
                    if previous and (b - previous[-1]).total_seconds() <= LIMIT_SECONDS:
                        times = [previous[-1]]
                gaps = ([ max(0, (times[0] - a).total_seconds()), (b - times[-1]).total_seconds() ] + [(y-x).total_seconds() for x, y in zip(times, times[1:])]) if times else []
                info = {'name': name, 'container_id': cid, 'phase': phase, 'samples': sum(a <= t <= b for t in times), 'boundary_support': bool(times and times[0] < a), 'max_gap_seconds': max(gaps) if gaps else None}
                result['containers'].append(info)
                if not times or max(gaps) > LIMIT_SECONDS:
                    errors.append(f'{name}: cobertura incompleta na {phase}')
        if not diagnostic:
            limit_ms = manifest['resource_clock_offset_limit_ms']
            if not isinstance(limit_ms, int) or isinstance(limit_ms, bool) or limit_ms <= 0:
                raise ValueError('limite de relógio inválido')
            records = [json.loads(line) for line in (metrics / f'docker_stats_{label}.clock.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
            validate_clock_probes(records, clock_required, limit_ms * 1_000_000)
            for key in clock_required:
                pair = {r['probe_position']: r for r in records if (r['sample_timestamp_utc'], r['container_id']) == key}
                begin, finish = sample_bounds[key]
                if pair['before']['host_wall_after_ns'] > int(begin.timestamp() * 1e9) + 1000 or pair['after']['host_wall_before_ns'] < int(finish.timestamp() * 1e9) - 1000:
                    raise ValueError('sondagens não delimitam chamada stats')
            if not clock_required:
                raise ValueError('nenhuma amostra de consumidor com sondagens')
            result['clock_evidence'] = {'limit_ms': limit_ms, 'pairs': len(clock_required), 'assumptions': 'Ausência de saltos entre sondagens; sondagens perturbam o experimento e não demonstram sincronismo contínuo.', 'scope': 'associação de recursos, não latência nem throughput', 'probe_overhead': manifest.get('probe_overhead')}
        if any(cid not in {c['container_id'] for c in containers} for cid in rows):
            errors.append('CSV contém container ausente do inventário')
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        errors.append(str(exc))
    result['passed'] = not errors and not diagnostic
    result['status'] = 'failed' if errors else ('conditional' if diagnostic else 'passed_with_assumptions')
    result['clock_synchronization'] = 'inconclusive' if errors or diagnostic else 'bounded_at_probes'
    (metrics / 'resource_coverage_audit.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    if errors:
        raise ValueError('cobertura de recursos incompleta; consulte resource_coverage_audit.json')


if __name__ == '__main__':
    try:
        audit(sys.argv[1], sys.argv[2])
    except Exception as exc:
        print(f'Auditoria de recursos falhou: {exc}', file=sys.stderr)
        sys.exit(1)
