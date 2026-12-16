import hashlib
import json
import uuid

import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from scripts.audit_persistence import read_ledger, read_scope, compare, connection_endpoints, influx_records_to_rows


def event():
    return dict(id=str(uuid.uuid4()), sensor_id='s', production_line_id='p', location='l', metric='m', unit='u', value=3.5, created_at=1234)


def ledger_bytes(e):
    records = [{'type': 'header', 'version': 1}, {'type': 'event', 'data': e}, {'type': 'result', 'id': e['id'], 'local_rc': 0}]
    body = b''.join((json.dumps(r) + '\n').encode() for r in records)
    return body + (json.dumps({'type': 'footer', 'events': 1, 'results': 1, 'sha256': hashlib.sha256(body).hexdigest()}) + '\n').encode()


def check_ledger_integrity_and_truncation(tmp_path):
    e = event()
    path = tmp_path / 'ledger'
    raw = ledger_bytes(e)
    path.write_bytes(raw)
    assert read_ledger(path) == [e]
    path.write_bytes(raw[:-1])
    with unittest.TestCase().assertRaises(ValueError):
        read_ledger(path)
    path.write_bytes(raw.replace(b'3.5', b'4.5'))
    with unittest.TestCase().assertRaises(ValueError):
        read_ledger(path)


def check_scope_requires_attestation_and_exact_parameters(tmp_path):
    params = tmp_path / 'parameters'
    params.write_bytes(b'PG_TABLE=t\nINFLUXDB_BUCKET=b\nEXPERIMENT_LABEL=x\n')
    ledger = tmp_path / 'ledger'
    ledger.write_bytes(ledger_bytes(event()))
    scope = {'version': 1, 'run_id': 'r', 'pg_table': 't', 'influx_bucket': 'b', 'experiment': 'x', 'parameters_sha256': hashlib.sha256(params.read_bytes()).hexdigest(), 'pg_empty_before': True, 'influx_empty_before': True, 'generator_exit': 0, 'ledger_sha256': hashlib.sha256(ledger.read_bytes()).hexdigest()}
    path = tmp_path / 'scope'
    path.write_text(json.dumps(scope))
    assert read_scope(path, params, 'r', 't', 'b', ledger) == scope
    scope['pg_empty_before'] = False
    path.write_text(json.dumps(scope))
    with unittest.TestCase().assertRaises(ValueError):
        read_scope(path, params, 'r', 't', 'b', ledger)
    scope['pg_empty_before'] = True
    path.write_text(json.dumps(scope))
    ledger.write_bytes(b'alterado')
    with unittest.TestCase().assertRaises(ValueError):
        read_scope(path, params, 'r', 't', 'b', ledger)


def check_multiset_and_influx_values_and_collisions():
    e = event()
    row = dict(e, experiment='x')
    assert not any(compare([e], [e], [row], 'x').values())
    result = compare([e], [e, e], [dict(row, value=7)], 'x')
    assert result['pg_extra'] == 1
    assert result['influx_value_mismatch'] == 1
    with unittest.TestCase().assertRaisesRegex(ValueError, 'colisão'):
        compare([e, dict(e, id=str(uuid.uuid4()))], [e, e], [row], 'x')


class AuditPersistenceTest(unittest.TestCase):
    def test_limits_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger'
            path.write_bytes(ledger_bytes(event()))
            with patch('scripts.audit_persistence.MAX_LEDGER_BYTES', 1):
                with self.assertRaisesRegex(ValueError, 'limite'):
                    read_ledger(path)
            with patch('scripts.audit_persistence.MAX_ROWS', 0):
                with self.assertRaisesRegex(ValueError, 'limite'):
                    read_ledger(path)
    def test_influx_fields_nanos_and_value_types(self):
        class Record:
            def __init__(self, field, value, ns='1234000000'):
                self.values = dict(_measurement='m', sensor_id='s', production_line_id='p', location='l', unit='u', experiment='x', _field=field, audit_ns=ns)
                self.value = value
            def get_value(self):
                return self.value
        records = [Record('value', 1.0), Record('created_at', 1234), Record('ingested_at', 1300)]
        rows = influx_records_to_rows(records)
        e = dict(event(), value=1)
        self.assertEqual(compare([e], [e], rows, 'x')['influx_value_mismatch'], 1)
        e['value'] = True
        rows[0]['value'] = 1
        self.assertEqual(compare([e], [e], rows, 'x')['influx_value_mismatch'], 1)
        with self.assertRaisesRegex(ValueError, 'inesperado'):
            influx_records_to_rows(records + [Record('extra', 1)])
        with self.assertRaisesRegex(ValueError, 'tempo'):
            influx_records_to_rows([records[0], Record('created_at', 1235), records[2]])
        with self.assertRaisesRegex(ValueError, 'milissegundos'):
            influx_records_to_rows([Record('value', 1, '1234000001')])
        with self.assertRaisesRegex(ValueError, 'ausentes'):
            influx_records_to_rows(records[:1])

    def test_endpoints_host_and_container(self):
        env = {'PG_HOST': 'postgres', 'PG_PORT': '5432', 'PG_PORT_HOST': '5434', 'INFLUXDB_URL': 'http://influxdb:8086'}
        self.assertEqual(connection_endpoints(env, False), ('localhost', '5434', 'http://127.0.0.1:8086'))
        self.assertEqual(connection_endpoints(env, True), ('postgres', '5432', 'http://influxdb:8086'))
    def test_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            check_ledger_integrity_and_truncation(Path(directory))

    def test_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            check_scope_requires_attestation_and_exact_parameters(Path(directory))

    def test_multiset_and_collisions(self):
        check_multiset_and_influx_values_and_collisions()
