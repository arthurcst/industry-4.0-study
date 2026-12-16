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

            write_ledger({'a': (4, 63), 'b': (4, 63)})
            log = root / 'generator.log'
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            audit(root, 'reduzida')
            result = json.loads((root / 'workload_audit.json').read_text(encoding='utf-8'))
            self.assertEqual((result['effective_duration_seconds'], result['active_assets']), (59, 2))
            self.assertEqual(result['first_event_delay_seconds'], {'min': 4, 'max': 4})
            self.assertEqual(result['messages_per_full_minute']['counts'], [])
            log.write_text('2200 mensagens aceitas localmente, 2200 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaises(ValueError):
                audit(root, 'reduzida')
            log.write_text('5000 mensagens aceitas localmente, 5000 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaises(ValueError):
                audit(root, 'reduzida')
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            write_ledger({'a': (4, 63), 'b': (4, 43)})
            audit(root, 'reduzida')
            write_ledger({'a': (4, 63), 'b': (4, 23)})
            with self.assertRaisesRegex(ValueError, 'intervalo ativo'):
                audit(root, 'reduzida')
            write_ledger({'a': (4, 63)})
            log.write_text('3733 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'aceitas localmente'):
                audit(root, 'reduzida')
            log.write_text('3732 mensagens aceitas localmente, 3732 confirmadas pelo broker em 62s', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'ativos'):
                audit(root, 'reduzida')

    def test_one_slow_minute_rejects_a_run_that_passes_on_average(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'parameters.env').write_text('EXECUTION_TIME_SECONDS=600\nACTIVE_ASSET_COUNT=1\n', encoding='utf-8')
            (root / 'generation_markers.json').write_text(json.dumps({'start_ns': 0, 'end_ns': 601 * 10**9}), encoding='utf-8')

            def run(slow_rate):
                times = [s * 10**9 + i for s in range(600) for i in range(slow_rate if 60 <= s < 120 else 63)]
                times.append(600 * 10**9)
                (root / 'generation_ledger_v1.jsonl').write_text(''.join(
                    json.dumps({'type': 'event', 'data': {'location': 'a', 'created_mono_ns': t}}) + '\n' for t in times), encoding='utf-8')
                (root / 'generator.log').write_text(
                    f'{len(times)} mensagens aceitas localmente, {len(times)} confirmadas pelo broker em 601s', encoding='utf-8')
                audit(root, 'reduzida')

            run(57)
            with self.assertRaisesRegex(ValueError, 'minuto 2'):
                run(50)


if __name__ == '__main__':
    unittest.main()
