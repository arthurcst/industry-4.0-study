import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from utils.run_ledger import RunLedger


class LedgerTest(unittest.TestCase):
    def test_concurrency_and_exclusive_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger'
            ledger = RunLedger(path)
            def emit(i):
                ledger.write({'type': 'event', 'data': {'id': str(i)}})
                ledger.write({'type': 'result', 'id': str(i), 'local_rc': 0})
            threads = [threading.Thread(target=emit, args=(i,)) for i in range(40)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
            ledger.finish()
            lines = path.read_bytes().splitlines(keepends=True)
            footer = json.loads(lines[-1])
            self.assertEqual((footer['events'], footer['results']), (40, 40))
            self.assertEqual(footer['sha256'], hashlib.sha256(b''.join(lines[:-1])).hexdigest())
            with self.assertRaises(FileExistsError): RunLedger(path)

    def test_incomplete_has_no_footer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger'
            ledger = RunLedger(path)
            ledger.write({'type': 'event', 'data': {'id': 'x'}})
            with self.assertRaises(RuntimeError): ledger.finish()
            ledger.close()
            self.assertNotEqual(json.loads(path.read_bytes().splitlines()[-1])['type'], 'footer')

    def test_write_failure_is_sticky(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = RunLedger(Path(directory) / 'ledger')
            ledger.file.close()
            with self.assertRaises(ValueError): ledger.write({'type': 'event', 'data': {}})
            with self.assertRaises(OSError): ledger.write({'type': 'event', 'data': {}})
            with self.assertRaises(RuntimeError): ledger.finish()
