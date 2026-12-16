"""Disk-backed ledger validation and persistence comparison."""
import hashlib
import json
import sqlite3
import tempfile
import uuid
try:
    from .audit_persistence import pg_key, influx_key
except ImportError:
    from audit_persistence import pg_key, influx_key


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def load_ledger(db, path, experiment):
    db.executescript('CREATE TABLE events (id TEXT PRIMARY KEY, pg TEXT NOT NULL, ikey TEXT UNIQUE NOT NULL, value TEXT NOT NULL); CREATE TABLE results (id TEXT PRIMARY KEY, rc INTEGER NOT NULL);')
    digest = hashlib.sha256()
    events = results = 0
    footer = None
    with open(path, 'rb') as stream:
        for number, line in enumerate(stream):
            if not line.endswith(b'\n') or (number == 0 and line.startswith(b'\xef\xbb\xbf')):
                raise ValueError('ledger truncado ou com BOM')
            record = json.loads(line, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('número inválido')))
            if footer is not None:
                raise ValueError('dados após rodapé')
            kind = record.get('type')
            if number == 0:
                if record != {'type': 'header', 'version': 1}:
                    raise ValueError('cabeçalho inválido')
            elif kind == 'footer':
                footer = record
                continue
            elif kind == 'event':
                data = record['data']
                identifier = data['id']
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError('UUID inválido')
                try:
                    db.execute('INSERT INTO events VALUES (?,?,?,?)', (identifier, encoded(pg_key(data)), encoded(influx_key(data, experiment)), encoded(data['value'])))
                except sqlite3.IntegrityError as exc:
                    raise ValueError('UUID repetido ou colisão de chave física Influx') from exc
                events += 1
            elif kind == 'result':
                rc = record['local_rc']
                if type(rc) is not int or rc != 0:
                    raise ValueError('publicação não aceita localmente')
                try:
                    db.execute('INSERT INTO results VALUES (?,?)', (record['id'], rc))
                except sqlite3.IntegrityError as exc:
                    raise ValueError('resultado duplicado') from exc
                results += 1
            else:
                raise ValueError('registro desconhecido')
            digest.update(line)
    if not footer or footer.get('sha256') != digest.hexdigest() or type(footer.get('events')) is not int or footer['events'] != events or type(footer.get('results')) is not int or footer['results'] != results or not events:
        raise ValueError('ledger incompleto ou hash inválido')
    if db.execute('SELECT COUNT(*) FROM events e LEFT JOIN results r ON e.id=r.id WHERE r.id IS NULL').fetchone()[0] or events != results:
        raise ValueError('eventos e resultados divergentes')
    db.commit()


def validate_ledger(path, experiment):
    with tempfile.TemporaryDirectory(prefix='persistence-audit-') as tmp:
        db = sqlite3.connect(tmp + '/audit.sqlite')
        try:
            load_ledger(db, path, experiment)
        finally:
            db.close()


def compare_streams(db, pg_rows, influx_records):
    db.executescript('CREATE TABLE pg_actual (key TEXT PRIMARY KEY, n INTEGER NOT NULL); CREATE TABLE fields (ikey TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(ikey,field));')
    for row in pg_rows:
        db.execute('INSERT INTO pg_actual VALUES (?,1) ON CONFLICT(key) DO UPDATE SET n=n+1', (encoded(pg_key(row)),))
    for key, field, value in influx_records:
        try:
            db.execute('INSERT INTO fields VALUES (?,?,?)', (encoded(key), field, encoded(value)))
        except sqlite3.IntegrityError as exc:
            raise ValueError('campo Influx duplicado') from exc
    db.commit()
    db.execute('CREATE TEMP VIEW expected_pg AS SELECT pg AS key, COUNT(*) AS n FROM events GROUP BY pg')
    missing = db.execute('SELECT COALESCE(SUM(MAX(e.n-COALESCE(a.n,0),0)),0) FROM expected_pg e LEFT JOIN pg_actual a ON e.key=a.key').fetchone()[0]
    extra = db.execute('SELECT COALESCE(SUM(MAX(a.n-COALESCE(e.n,0),0)),0) FROM pg_actual a LEFT JOIN expected_pg e ON e.key=a.key').fetchone()[0]
    malformed = db.execute("SELECT COUNT(*) FROM (SELECT ikey FROM fields GROUP BY ikey HAVING COUNT(*) != 3 OR SUM(field='value') != 1 OR SUM(field='created_at') != 1 OR SUM(field='ingested_at') != 1)").fetchone()[0]
    if malformed:
        raise ValueError('ponto Influx com campos ausentes')
    for key_json, created, ingested in db.execute("SELECT f.ikey, c.value, i.value FROM (SELECT DISTINCT ikey FROM fields) f JOIN fields c ON f.ikey=c.ikey AND c.field='created_at' JOIN fields i ON f.ikey=i.ikey AND i.field='ingested_at'"):
        key = json.loads(key_json)
        c, i = json.loads(created), json.loads(ingested)
        if type(c) is not int or c != key[-1] or type(i) is not int:
            raise ValueError('campos de tempo Influx inválidos')
    imissing = db.execute("SELECT COUNT(*) FROM events e LEFT JOIN fields f ON e.ikey=f.ikey AND f.field='value' WHERE f.ikey IS NULL").fetchone()[0]
    iextra = db.execute("SELECT COUNT(*) FROM fields f LEFT JOIN events e ON e.ikey=f.ikey WHERE f.field='value' AND e.id IS NULL").fetchone()[0]
    mismatch = db.execute("SELECT COUNT(*) FROM events e JOIN fields f ON e.ikey=f.ikey AND f.field='value' WHERE e.value != f.value").fetchone()[0]
    return dict(pg_missing=missing, pg_extra=extra, influx_missing=imissing, influx_extra=iextra, influx_value_mismatch=mismatch)
