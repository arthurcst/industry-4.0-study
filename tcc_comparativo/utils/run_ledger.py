import hashlib
import json
import os
import threading


class RunLedger:
    """Append-only UTF-8 JSONL; digest covers exact bytes before footer."""
    def __init__(self, path):
        self.lock = threading.Lock()
        self.file = open(path, 'xb')
        self.digest = hashlib.sha256()
        self.events = 0
        self.results = 0
        self.failed = False
        self.write({'type': 'header', 'version': 1})

    def write(self, record):
        with self.lock:
            if self.failed:
                raise OSError('ledger previously failed')
            raw = (json.dumps(record, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
            try:
                self.file.write(raw)
                self.file.flush()
            except Exception:
                self.failed = True
                raise
            self.digest.update(raw)
            if record['type'] == 'event':
                self.events += 1
            elif record['type'] == 'result':
                self.results += 1

    def finish(self):
        with self.lock:
            if self.failed or self.events != self.results:
                raise RuntimeError('incomplete ledger')
            footer = {'type': 'footer', 'events': self.events, 'results': self.results, 'sha256': self.digest.hexdigest()}
            raw = (json.dumps(footer, separators=(',', ':')) + '\n').encode('utf-8')
            position = self.file.tell()
            try:
                self.file.write(raw)
                self.file.flush()
                os.fsync(self.file.fileno())
            except Exception:
                self.failed = True
                try:
                    self.file.seek(position)
                    self.file.truncate()
                    self.file.flush()
                finally:
                    self.file.close()
                raise
            self.file.close()

    def close(self):
        self.file.close()
