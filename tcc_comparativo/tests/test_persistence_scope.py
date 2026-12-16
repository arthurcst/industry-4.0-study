import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import persistence_scope as scope


class ScopeTest(unittest.TestCase):
    def test_stages_and_missing_preflight(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            params = root / 'parameters.env'
            params.write_text('parameters')
            ledger = root / 'ledger'
            ledger.write_bytes(b'fixture')
            env = {'PG_TABLE': 'sensor_data_reduzida_20261216123456', 'INFLUXDB_BUCKET': 'iot_stream_reduzida_20261216123456', 'EXPERIMENT_LABEL': 'reduzida'}
            common = ['scope', '--dir', dirname, '--run-id', 'experimento_reduzida_2026_12_16_12_34_56', '--parameters', str(params)]
            def run(stage, extra=()):
                with patch.object(sys, 'argv', common[:1] + [stage] + common[1:] + list(extra)):
                    scope.main()
            with patch.dict(os.environ, env), patch.object(scope, 'destinations_absent') as absent, patch.object(scope, 'query_pg', side_effect=lambda _: iter([])), patch.object(scope, 'influx_empty', return_value=True), patch.object(scope, 'validate_ledger'):
                with self.assertRaises(FileNotFoundError):
                    run('empty')
                run('absent')
                absent.assert_called_once()
                run('empty')
                with self.assertRaises(ValueError):
                    run('final', ['--ledger', str(ledger), '--generator-exit', '1'])
                run('final', ['--ledger', str(ledger), '--generator-exit', '0'])
                proof = json.loads((root / 'persistence_scope.json').read_text())
                self.assertTrue(proof['pg_empty_before'])
                self.assertEqual(proof['ledger_sha256'], scope.digest(ledger))
                with self.assertRaises(FileExistsError):
                    run('absent')
