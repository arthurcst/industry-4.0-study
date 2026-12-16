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

    def test_missing_marker_is_not_zero(self):
        with tempfile.TemporaryDirectory() as directory, patch('scripts.export_confirmation_throughput.validate'):
            with self.assertRaises(FileNotFoundError):
                export(directory, 'test')


if __name__ == '__main__':
    unittest.main()
