import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from scripts.audit_resource_coverage import audit


class ResourceCoverageTest(unittest.TestCase):
    def test_phases_gaps_and_missing_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            start = datetime(2026, 11, 4, tzinfo=timezone.utc)
            iso = lambda seconds: (start + timedelta(seconds=seconds)).isoformat()
            with self.assertRaises(ValueError):
                audit(root, 'test', diagnostic=True)
            containers = [{'name': n, 'container_id': n, 'started_at': iso(0), 'finished_at': iso(90 if n == 'sensor_generator' else 120), 'restart_count': 0} for n in ('batch_consumer', 'stream_consumer', 'sensor_generator', 'postgres', 'influxdb', 'mosquitto')]
            manifest = {'schema_version': 2, 'inventory_complete': True, 'generation_start': iso(0), 'generation_end': iso(90), 'drain_end': iso(120), 'observation_end': iso(120), 'collector_end': iso(121), 'containers': containers}
            (root / 'resource_lifecycle_test.json').write_text(json.dumps(manifest))
            (root / 'docker_stats_test.errors').write_text('')
            (root / 'docker_stats_test.events').write_text('')
            (root / 'generation_markers.json').write_text(json.dumps({'clock_id': 'test'}))
            for approach in ('batch', 'stream'):
                (root / f'observation_end_{approach}.json').write_text(json.dumps({'clock_id': 'test', 'end_ns': 1, 'wall_monotonic_before_ns': 0, 'wall_monotonic_after_ns': 1, 'wall_time_ns': int((start + timedelta(seconds=120)).timestamp() * 1e9)}))
            def write(seconds):
                with (root / 'docker_stats_test.csv').open('w', newline='') as output:
                    writer = csv.writer(output)
                    writer.writerow(['timestamp', 'container_id', 'name', 'cpu_perc', 'mem_usage', 'command_start_utc', 'command_end_utc'])
                    for second in seconds:
                        for c in containers:
                            if c['name'] == 'sensor_generator' and second > 90:
                                continue
                            writer.writerow([iso(second), c['container_id'], c['name'], '1%', '5MiB / 10GiB', iso(second), iso(second)])
            write([0, 30, 60, 90, 120])
            audit(root, 'test', diagnostic=True)
            write([0, 30, 90, 120])
            with self.assertRaises(ValueError):
                audit(root, 'test', diagnostic=True)
            write([0, 30, 60, 90, 120])
            containers[0]['restart_count'] = 1
            (root / 'resource_lifecycle_test.json').write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                audit(root, 'test', diagnostic=True)


if __name__ == '__main__':
    unittest.main()

class CoverageFailuresTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.containers = [{'name': n, 'container_id': n, 'started_at': self.iso(0), 'finished_at': self.iso(90 if n == 'sensor_generator' else 120), 'restart_count': 0} for n in ('batch_consumer', 'stream_consumer', 'sensor_generator', 'postgres', 'influxdb', 'mosquitto')]
        self.manifest = {'schema_version': 2, 'inventory_complete': True, 'generation_start': self.iso(0), 'generation_end': self.iso(90), 'drain_end': self.iso(120), 'observation_end': self.iso(120), 'collector_end': self.iso(122), 'containers': self.containers}
        self.rows = [[self.iso(t), c['container_id'], c['name'], '1%', '5MiB / 10GiB', self.iso(t), self.iso(t)] for t in (0, 30, 60, 90, 120) for c in self.containers if c['name'] != 'sensor_generator' or t <= 90]
        (self.root / 'docker_stats_test.errors').write_text('')
        (self.root / 'docker_stats_test.events').write_text('')
        (self.root / 'generation_markers.json').write_text(json.dumps({'clock_id': 'test'}))
        for approach in ('batch', 'stream'):
            (self.root / f'observation_end_{approach}.json').write_text(json.dumps({'clock_id': 'test', 'end_ns': 1, 'wall_monotonic_before_ns': 0, 'wall_monotonic_after_ns': 1, 'wall_time_ns': int((self.start + timedelta(seconds=120)).timestamp() * 1e9)}))

    def iso(self, t):
        return (self.start + timedelta(seconds=t)).isoformat()

    def run_audit(self):
        (self.root / 'resource_lifecycle_test.json').write_text(json.dumps(self.manifest))
        with (self.root / 'docker_stats_test.csv').open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['timestamp', 'container_id', 'name', 'cpu_perc', 'mem_usage', 'command_start_utc', 'command_end_utc'])
            writer.writerows(self.rows)
        audit(self.root, 'test', diagnostic=True)

    def test_missing_service(self):
        self.containers.pop()
        with self.assertRaises(ValueError): self.run_audit()

    def test_restart_and_unknown_id(self):
        self.containers[0]['restart_count'] = 1
        with self.assertRaises(ValueError): self.run_audit()
        self.containers[0]['restart_count'] = 0
        self.rows[0][1] = 'unknown'
        with self.assertRaises(ValueError): self.run_audit()

    def test_collector_error(self):
        (self.root / 'docker_stats_test.errors').write_text('docker failed')
        with self.assertRaises(ValueError): self.run_audit()

    def test_drain_gap(self):
        self.rows = [r for r in self.rows if not (r[2] == 'batch_consumer' and r[0] == self.iso(120))]
        self.manifest['drain_end'] = self.iso(121)
        self.manifest['observation_end'] = self.iso(121)
        self.containers[0]['finished_at'] = self.iso(121)
        with self.assertRaises(ValueError): self.run_audit()

    def test_short_generator_life(self):
        self.containers[2]['finished_at'] = self.iso(90)
        self.rows = [r for r in self.rows if r[2] != 'sensor_generator' or r[0] <= self.iso(90)]
        self.run_audit()

    def test_limit_and_out_of_order(self):
        self.run_audit()
        for row in self.rows:
            if row[2] == 'batch_consumer' and row[0] == self.iso(30):
                row[0] = row[5] = row[6] = self.iso(31)
        with self.assertRaises(ValueError): self.run_audit()
        self.rows.reverse()
        with self.assertRaises(ValueError): self.run_audit()

    def test_malformed(self):
        self.rows[0][3] = 'bad'
        with self.assertRaises(ValueError): self.run_audit()

    def test_consumer_lifetime_must_cover_both_phases(self):
        self.containers[0]['finished_at'] = self.iso(60)
        with self.assertRaises(ValueError): self.run_audit()
        self.containers[0]['finished_at'] = self.iso(-1)
        self.containers[0]['started_at'] = self.iso(-30)
        with self.assertRaises(ValueError): self.run_audit()

    def test_short_id_and_ambiguity(self):
        self.containers[0]['container_id'] = 'abcdef1234567890'
        for row in self.rows:
            if row[2] == 'batch_consumer': row[1] = 'abcdef123456'
        self.run_audit()
        self.containers[1]['container_id'] = 'abcdef123456ffff'
        with self.assertRaises(ValueError): self.run_audit()

    def test_shutdown_phase_and_observation_limit(self):
        self.manifest['drain_end'] = self.iso(90)
        self.run_audit()
        result = json.loads((self.root / 'resource_coverage_audit.json').read_text(encoding='utf-8'))
        self.assertTrue(any(c['phase'] == 'encerramento' for c in result['containers']))
        self.rows = [r for r in self.rows if not (r[2] == 'batch_consumer' and r[0] == self.iso(120))]
        self.manifest['observation_end'] = self.iso(121)
        self.containers[0]['finished_at'] = self.iso(121)
        with self.assertRaises(ValueError): self.run_audit()

    def test_marker_missing_or_after_observation(self):
        (self.root / 'observation_end_batch.json').write_text('{}')
        with self.assertRaises(ValueError): self.run_audit()

    def test_short_shutdown_uses_previous_sample_conditionally(self):
        self.manifest['drain_end'] = self.iso(120.1)
        for c in self.containers:
            if c['name'] != 'sensor_generator': c['finished_at'] = self.iso(120.5)
        self.run_audit()
        result = json.loads((self.root / 'resource_coverage_audit.json').read_text(encoding='utf-8'))
        phase = next(c for c in result['containers'] if c['name'] == 'batch_consumer' and c['phase'] == 'encerramento')
        self.assertEqual(phase['samples'], 0)
        self.assertTrue(phase['boundary_support'])
        self.assertEqual(result['status'], 'conditional')
        self.assertFalse(result['passed'])

    def test_different_clock_rejected(self):
        (self.root / 'generation_markers.json').write_text(json.dumps({'clock_id': 'different'}))
        with self.assertRaises(ValueError): self.run_audit()


    def test_collector_ended_before_shutdown(self):
        self.manifest['collector_end'] = self.iso(119)
        with self.assertRaises(ValueError): self.run_audit()

    def test_cli_rejects_conditional_result(self):
        import subprocess
        import sys
        self.run_audit()
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'audit_resource_coverage.py'
        process = subprocess.run([sys.executable, str(script), str(self.root), 'test'], capture_output=True, text=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn('cobertura de recursos incompleta', process.stderr)
        self.assertTrue((self.root / 'resource_coverage_audit.json').exists())

    def test_integrated_gate_uses_all_consumer_sample_pairs(self):
        self.run_audit()
        self.manifest['resource_clock_offset_limit_ms'] = 1000
        (self.root / 'resource_lifecycle_test.json').write_text(json.dumps(self.manifest))
        records = []
        for row in self.rows:
            if row[2] not in ('batch_consumer', 'stream_consumer'): continue
            t = int(datetime.fromisoformat(row[0]).timestamp() * 1e9)
            for pos, delta in (('before', -10000000), ('after', 10000000)):
                x = t + delta
                records.append({'status': 'ok', 'sample_timestamp_utc': row[0], 'container_id': row[1], 'probe_position': pos, 'host_wall_before_ns': x, 'host_wall_after_ns': x + 100, 'host_mono_before_ns': x, 'host_mono_after_ns': x + 100, 'container_wall_ns': x + 50, 'container_mono_ns': x + 50})
        path = self.root / 'docker_stats_test.clock.jsonl'
        path.write_text(''.join(json.dumps(r) + '\n' for r in records))
        audit(self.root, 'test')
        self.assertEqual(json.loads((self.root / 'resource_coverage_audit.json').read_text())['status'], 'passed_with_assumptions')
        path.write_text(''.join(json.dumps(r) + '\n' for r in records[:-1]))
        with self.assertRaises(ValueError): audit(self.root, 'test')


class ClockProbeTest(unittest.TestCase):
    def test_offsets_jumps_and_missing_bracket(self):
        from scripts.audit_resource_coverage import validate_clock_probes
        def probe(pos, base):
            return {'status': 'ok', 'sample_timestamp_utc': 't', 'container_id': 'id', 'probe_position': pos, 'host_wall_before_ns': base, 'host_wall_after_ns': base + 10, 'host_mono_before_ns': base, 'host_mono_after_ns': base + 10, 'container_wall_ns': base + 5, 'container_mono_ns': base + 5}
        a, b = probe('before', 1000), probe('after', 2000)
        key = [('t', 'id')]
        self.assertTrue(validate_clock_probes([a, b], key, 100))
        with self.assertRaises(ValueError): validate_clock_probes([b], key, 100)
        bad = dict(b, container_wall_ns=3000)
        with self.assertRaises(ValueError): validate_clock_probes([a, bad], key, 100)
        bad = dict(b, container_mono_ns=2500)
        with self.assertRaises(ValueError): validate_clock_probes([a, bad], key, 100)
        with self.assertRaises(ValueError): validate_clock_probes([a, b], key, None)

