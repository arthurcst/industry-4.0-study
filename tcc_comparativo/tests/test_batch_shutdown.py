import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from utils.batch_shutdown import finish_batch


class BatchShutdownTest(unittest.TestCase):
    def test_stop_failure_never_marks_observation(self):
        marker = Mock()
        fake_fcntl = types.SimpleNamespace(LOCK_EX=1, flock=Mock())
        with patch.dict(sys.modules, {'fcntl': fake_fcntl}), patch('utils.batch_shutdown.subprocess.run', side_effect=RuntimeError('cron stop failed')):
            with self.assertRaisesRegex(RuntimeError, 'cron stop failed'):
                finish_batch(marker)
        marker.assert_not_called()
        fake_fcntl.flock.assert_not_called()

    def test_marker_follows_stop_lock_and_sentinel(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = str(Path(directory) / 'stopped')
            events = []
            fake_fcntl = types.SimpleNamespace(LOCK_EX=1, flock=lambda *args: events.append('lock'))
            def marker(approach):
                self.assertTrue(Path(sentinel).exists())
                events.append(approach)
            with patch.dict(sys.modules, {'fcntl': fake_fcntl}), patch('utils.batch_shutdown.subprocess.run', side_effect=lambda *a, **k: events.append('stop')):
                finish_batch(marker, str(Path(directory) / 'lock'), sentinel)
            self.assertEqual(events, ['stop', 'lock', 'batch'])


if __name__ == '__main__':
    unittest.main()
