"""Marco de cobertura do processo, no mesmo relógio das confirmações."""
import json
import os
import time
from sensors.clock_context import CLOCK_ID


def record_observation_end(approach):
    path = os.path.join(os.environ.get('EXPERIMENT_METRICS_DIR', '/app/metrics'),
                        f'observation_end_{approach}.json')
    mono_before = time.monotonic_ns()
    wall_ns = time.time_ns()
    mono_after = time.monotonic_ns()
    with open(path, 'x', encoding='utf-8') as output:
        json.dump({'clock_id': CLOCK_ID, 'end_ns': mono_after,
                   'wall_time_ns': wall_ns, 'wall_monotonic_before_ns': mono_before,
                   'wall_monotonic_after_ns': mono_after}, output)
