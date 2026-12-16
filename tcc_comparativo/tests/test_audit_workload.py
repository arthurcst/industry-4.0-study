import json
import tempfile
import unittest
from pathlib import Path
from scripts.audit_workload import audit


class WorkloadAuditTest(unittest.TestCase):
    def test_load_within_and_outside_planned_range(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'parameters.env').write_text('EXECUTION_TIME_SECONDS=60\nACTIVE_ASSET_COUNT=2\n', encoding='utf-8')
            (root / 'generation_markers.json').write_text(json.dumps({'start_ns': 0, 'end_ns': 65 * 10**9}), encoding='utf-8')

            def write_ledger(spans):
                (root / 'generation_ledger_v1.jsonl').write_text(''.join(
                    json.dumps({'type': 'event', 'data': {'location': location, 'created_mono_ns': second * 10**9}}) + '\n'
                    for location, span in spans.items() for second in span), encoding='utf-8')

            write_ledger({'a': (4, 64), 'b': (4, 64)})
            log = root / 'generator.log'
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            audit(root, 'reduzida')
            result = json.loads((root / 'workload_audit.json').read_text(encoding='utf-8'))
            self.assertEqual((result['effective_duration_seconds'], result['active_assets']), (60, 2))
            self.assertEqual(result['first_event_delay_seconds'], {'min': 4, 'max': 4})
            self.assertEqual(result['messages_per_full_minute']['counts'], [2])
            log.write_text('2200 mensagens aceitas localmente, 2200 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaises(ValueError):
                audit(root, 'reduzida')
            log.write_text('5000 mensagens aceitas localmente, 5000 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaises(ValueError):
                audit(root, 'reduzida')
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            write_ledger({'a': (4, 64), 'b': (4, 44)})
            audit(root, 'reduzida')
            write_ledger({'a': (4, 64), 'b': (4, 24)})
            with self.assertRaisesRegex(ValueError, 'intervalo ativo'):
                audit(root, 'reduzida')
            write_ledger({'a': (4, 64)})
            log.write_text('3733 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'aceitas localmente'):
                audit(root, 'reduzida')
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'ativos'):
                audit(root, 'reduzida')


if __name__ == '__main__':
    unittest.main()
