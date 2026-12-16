"""Sondagens delimitadas pelos relógios do host; não provam sincronismo contínuo."""
import json
import subprocess
import sys
import time

path, sample_timestamp_utc, probe_position, *pairs = sys.argv[1:]
with open(path, 'a', encoding='utf-8') as out:
    for pair in pairs:
        service, container_id = pair.split('=', 1)
        before_mono = time.monotonic_ns()
        before_wall = time.time_ns()
        try:
            result = subprocess.run(['docker', 'exec', container_id, 'python', '-c',
                'import json,time; print(json.dumps({"wall_ns":time.time_ns(),"mono_ns":time.monotonic_ns()}))'],
                capture_output=True, text=True, timeout=15, check=True)
            sample = json.loads(result.stdout)
            status = 'ok'
            error = None
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            sample = {}
            status = 'error'
            error = type(exc).__name__
        after_wall = time.time_ns()
        after_mono = time.monotonic_ns()
        record = {'sample_timestamp_utc': sample_timestamp_utc, 'probe_position': probe_position, 'service': service, 'container_id': container_id, 'status': status,
                  'host_wall_before_ns': before_wall, 'host_wall_after_ns': after_wall,
                  'host_mono_before_ns': before_mono, 'host_mono_after_ns': after_mono,
                  'duration_ns': after_mono - before_mono,
                  'container_wall_ns': sample.get('wall_ns'), 'container_mono_ns': sample.get('mono_ns'),
                  'error': error}
        if status == 'ok':
            record['offset_lower_ns'] = sample['wall_ns'] - after_wall
            record['offset_upper_ns'] = sample['wall_ns'] - before_wall
        out.write(json.dumps(record) + '\n')
