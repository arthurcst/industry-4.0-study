import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.persistence_disk_audit import load_ledger, compare_streams


class DiskAuditTest(unittest.TestCase):
    def test_join_compares_typed_values_and_multiplicity(self):
        db = sqlite3.connect(':memory:')
        try:
            db.executescript('CREATE TABLE events (id TEXT PRIMARY KEY, pg TEXT, ikey TEXT, value TEXT); CREATE TABLE results (id TEXT PRIMARY KEY, rc INTEGER);')
            from scripts.persistence_disk_audit import encoded
            row = dict(sensor_id='s', production_line_id='p', location='l', metric='m', unit='u', value=1, created_at=12)
            key = ('m', 's', 'l', 'p', 'u', 'x', 12)
            from scripts.audit_persistence import pg_key
            db.execute('INSERT INTO events VALUES (?,?,?,?)', ('id', encoded(pg_key(row)), encoded(key), encoded(1)))
            fields = [(key, 'value', 1.0), (key, 'created_at', 12), (key, 'ingested_at', 13)]
            result = compare_streams(db, iter([row, row]), iter(fields))
            self.assertEqual(result['pg_extra'], 1)
            self.assertEqual(result['influx_value_mismatch'], 1)
            self.assertEqual(result['influx_missing'], 0)
        finally:
            db.close()

    def test_20001_events_and_partial_query(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory) / 'ledger'
            digest = hashlib.sha256()
            with ledger.open('wb') as stream:
                def write(obj):
                    raw = (json.dumps(obj, separators=(',', ':')) + '\n').encode()
                    stream.write(raw)
                    digest.update(raw)
                write({'type': 'header', 'version': 1})
                for i in range(20001):
                    event = dict(id=f'00000000-0000-4000-8000-{i:012x}', sensor_id='s', production_line_id='p', location='l', metric='m', unit='u', value=1.0, created_at=i)
                    write({'type': 'event', 'data': event})
                    write({'type': 'result', 'id': event['id'], 'local_rc': 0})
                stream.write((json.dumps({'type':'footer', 'events':20001, 'results':20001, 'sha256':digest.hexdigest()}) + '\n').encode())
            db = sqlite3.connect(str(Path(directory) / 'temporary.sqlite'))
            try:
                load_ledger(db, ledger, 'x')
                self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 20001)
                def broken():
                    yield dict(sensor_id='s', production_line_id='p', location='l', metric='m', unit='u', value='1.0', created_at=0)
                    raise RuntimeError('partial query')
                with self.assertRaisesRegex(RuntimeError, 'partial query'):
                    compare_streams(db, broken(), iter(()))
            finally:
                db.close()
