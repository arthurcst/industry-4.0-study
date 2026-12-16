import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASH = r'C:\Program Files\Git\bin\bash.exe'

@unittest.skipUnless(os.path.exists(BASH), 'Git Bash required')
class ReplicaReadinessTest(unittest.TestCase):
    def run_cycle(self, wait, fail=False):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'scripts').mkdir()
            (root / 'run_all_experiments.sh').write_text((ROOT / 'run_all_experiments.sh').read_text(encoding='utf-8').replace('sleep 90', ': 90').replace('sleep 120', ': 120'), encoding='utf-8')
            (root / 'scripts' / 'resource_readiness.ps1').write_text(
                "param([switch]$Wait, [string]$StatusPath)\n"
                "Add-Content -LiteralPath $env:TEST_EVENTS -Value guard\n"
                "if ($env:TEST_FAIL -eq '1') { exit 1 }\n", encoding='utf-8')
            (root / 'start_experiment.sh').write_text('echo start >> "$TEST_EVENTS"\n', encoding='utf-8')
            (root / 'sleep').write_text('#!/usr/bin/env bash\nexit 0\n', encoding='utf-8')
            os.chmod(root / 'sleep', 0o755)
            events = root / 'events.txt'
            env = os.environ.copy()
            env.update(TEST_EVENTS=str(events), TEST_FAIL='1' if fail else '0',
                       EXPERIMENT_WAIT_RESOURCES='1' if wait else '0',
                       PATH=str(root) + os.pathsep + env['PATH'])
            proc = subprocess.run([BASH, str(root / 'run_all_experiments.sh'), '--workloads', 'completa', '--runs', '2'],
                                  env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
            return proc.returncode, events.read_text().splitlines() if events.exists() else [], proc.stderr

    def test_opt_in_and_count(self):
        code, events, err = self.run_cycle(True)
        self.assertEqual(code, 0, err)
        self.assertEqual(events, ['guard', 'start', 'guard', 'start'])
        code, events, err = self.run_cycle(False)
        self.assertEqual(code, 0, err)
        self.assertEqual(events, ['start', 'start'])

    def test_failure_prevents_start(self):
        code, events, _ = self.run_cycle(True, True)
        self.assertNotEqual(code, 0)
        self.assertEqual(events, ['guard'])

if __name__ == '__main__':
    unittest.main()
