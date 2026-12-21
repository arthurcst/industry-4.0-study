import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CollectorRetryTest(unittest.TestCase):
    def test_transient_docker_failure_does_not_end_collection(self):
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else "bash"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "bin").mkdir()
            shutil.copy(Path(__file__).resolve().parents[1] / "scripts/collect_docker_stats.sh", root / "scripts")
            fake = root / "bin/docker"
            fake.write_bytes(b"""#!/usr/bin/env bash
if [[ "$1" == compose ]]; then echo fake-id; exit 0; fi
if [[ "$1" == inspect ]]; then
  if [[ "$3" == *State.Running* ]]; then echo true; else echo postgres; fi
  exit 0
fi
if [[ "$1" == stats ]]; then
  if [[ ! -f docker_retried ]]; then touch docker_retried; exit 126; fi
  touch metrics/docker_stats_test.stop
  echo 'fake-id,postgres,1%,1MiB / 10GiB,1%,0B / 0B,0B / 0B,1'
  exit 0
fi
exit 1
""")
            fake.chmod(0o755)
            env = os.environ.copy()
            env.update({"PATH": str(root / "bin") + os.pathsep + env["PATH"],
                        "EXPERIMENT_LABEL": "test", "METRICS_HOST": "./metrics", "COLLECT_INTERVAL": "0.2"})
            result = subprocess.run([bash, str(root / "scripts/collect_docker_stats.sh")], cwd=root,
                                    env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
            metrics = root / "metrics"
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("tentativa 1/3", result.stderr)
            self.assertIn("fake-id,postgres", (metrics / "docker_stats_test.csv").read_text())
            self.assertEqual((metrics / "docker_stats_test.errors").read_text(), "")
            self.assertIn("stats_attempt_failed", (metrics / "docker_stats_test.events").read_text())

    def run_probe_failure(self, running):
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else "bash"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "bin").mkdir()
            for name in ("collect_docker_stats.sh", "probe_resource_clock.py"):
                shutil.copy(Path(__file__).resolve().parents[1] / "scripts" / name, root / "scripts")
            fake = root / "bin/docker"
            fake.write_text(f"""#!/usr/bin/env bash
if [[ "$1" == compose ]]; then echo abc123; exit 0; fi
if [[ "$1" == inspect ]]; then
  if [[ "$3" == *State.Running* ]]; then echo {running}; else echo stream-consumer; fi
  exit 0
fi
if [[ "$1" == exec ]]; then
  if [[ -f metrics/docker_stats_test.stop ]]; then exit 1; fi
  echo '{{"wall_ns": 1, "mono_ns": 1}}'; exit 0
fi
if [[ "$1" == stats ]]; then
  touch metrics/docker_stats_test.stop
  echo 'abc123,stream_consumer,1%,1MiB / 10GiB,1%,0B / 0B,0B / 0B,1'
  exit 0
fi
exit 1
""")
            fake.chmod(0o755)
            env = os.environ.copy()
            env.update({"PATH": str(root / "bin") + os.pathsep + env["PATH"], "RESOURCE_CLOCK_PYTHON": sys.executable,
                        "EXPERIMENT_LABEL": "test", "METRICS_HOST": "./metrics", "COLLECT_INTERVAL": "0.2"})
            result = subprocess.run([bash, str(root / "scripts/collect_docker_stats.sh")], cwd=root,
                                    env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)
            metrics = root / "metrics"
            return tuple((metrics / f"docker_stats_test.{ext}").read_text() for ext in ("csv", "clock.jsonl", "events"))

    @unittest.skipIf(os.name == "nt", "sondagem falsa usa bash do Linux")
    def test_probe_failure_on_proven_stop_drops_sample(self):
        csv, clock, events = self.run_probe_failure("false")
        self.assertNotIn("abc123", csv)
        self.assertEqual(clock, "")
        self.assertIn("probe_after_stopped", events)

    @unittest.skipIf(os.name == "nt", "sondagem falsa usa bash do Linux")
    def test_probe_failure_on_running_container_is_kept(self):
        csv, clock, events = self.run_probe_failure("true")
        self.assertIn("abc123", csv)
        self.assertIn('"status": "error"', clock)
        self.assertNotIn("_stopped", events)


if __name__ == "__main__":
    unittest.main()
