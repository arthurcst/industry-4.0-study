import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.export_confirmation_throughput import export


class ThroughputExportTest(unittest.TestCase):
    def test_export_and_reject_incompatible_clock(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'generation_markers.json').write_text(json.dumps({'clock_id': 'c', 'start_ns': 1, 'end_ns': 1000000001}))
            for approach in ('batch', 'stream'):
                (base / f'observation_end_{approach}.json').write_text(json.dumps({'clock_id': 'c', 'end_ns': 2000000001}))
            for approach in ('batch', 'stream'):
                (base / f'latency_{approach}.csv').write_text('id,1,2,1,2,c\n')
            with patch('scripts.export_confirmation_throughput.validate'):
                export(base, 'test')
                with (base / 'confirmation_throughput_test.csv').open(newline='') as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual([r['batch_count'] for r in rows], ['1', '0'])
                self.assertEqual([r['stream_count'] for r in rows], ['1', '0'])
                self.assertEqual(sum(int(r['batch_count']) for r in rows), 1)
                self.assertEqual(sum(int(r['stream_count']) for r in rows), 1)
                (base / 'latency_batch.csv').write_text('id,1,2,1,2,c\nlate,1,2,1,2000000001,c\n')
                with self.assertRaisesRegex(ValueError, 'batch: 1 confirmações'):
                    export(base, 'edge')
                self.assertFalse((base / 'confirmation_throughput_edge.csv').exists())
                (base / 'observation_end_stream.json').write_text(json.dumps({'clock_id': 'other', 'end_ns': 2000000001}))
                with self.assertRaises(ValueError):
                    export(base, 'other')
                self.assertFalse((base / 'confirmation_throughput_other.csv').exists())

    def test_batch_cycles_record_phase_and_latency(self):
        with tempfile.TemporaryDirectory() as directory, patch('scripts.export_confirmation_throughput.validate'):
            base = Path(directory)
            second = 10**9
            (base / 'generation_markers.json').write_text(json.dumps({'clock_id': 'c', 'start_ns': second, 'end_ns': 400 * second}))
            for approach in ('batch', 'stream'):
                (base / f'observation_end_{approach}.json').write_text(json.dumps({'clock_id': 'c', 'end_ns': 700 * second}))
                (base / f'latency_{approach}.csv').write_text(''.join(
                    f'{i},1,2,{created * second},{confirmed * second},c\n'
                    for i, (created, confirmed) in enumerate([(2, 101), (90, 102), (100, 401), (390, 402)])))
            (base / 'batch.log').write_text('WARNING Processamento batch já ativo ou encerrando\n', encoding='utf-8')
            export(base, 'test')
            result = json.loads((base / 'batch_cycles_test.json').read_text(encoding='utf-8'))
            self.assertEqual((result['first_cycle_offset_s'], result['cycle_spacing_s']), (100, [300]))
            self.assertEqual((result['max_latency_s'], result['skipped_ticks']), (301, 1))
            self.assertEqual([c['count'] for c in result['cycles']], [2, 2])

    def test_missing_marker_is_not_zero(self):
        with tempfile.TemporaryDirectory() as directory, patch('scripts.export_confirmation_throughput.validate'):
            with self.assertRaises(FileNotFoundError):
                export(directory, 'test')


if __name__ == '__main__':
    unittest.main()
