"""Read-only persistence audit. Scope proof is an external preflight attestation.

Scope JSON v1: run_id, pg_table, influx_bucket, experiment,
parameters_sha256, pg_empty_before and influx_empty_before. The two boolean
attestations must come from complete pre-load queries, not an assumption.
The CLI uses streaming queries and a temporary SQLite database on disk.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
import sqlite3
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I não inclui a pasta do script

FIELDS = ('sensor_id', 'production_line_id', 'location', 'metric', 'unit', 'value', 'created_at')
MAX_ROWS = 20000
MAX_LEDGER_BYTES = 16 * 1024 * 1024


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def connection_endpoints(environ, in_container):
    host, port, url = environ['PG_HOST'], environ['PG_PORT'], environ['INFLUXDB_URL']
    if not in_container:
        if host == 'postgres':
            host, port = 'localhost', environ.get('PG_PORT_HOST', port)
        url = url.replace('://influxdb:', '://127.0.0.1:')
    return host, port, url


def read_ledger(path):
    if Path(path).stat().st_size > MAX_LEDGER_BYTES:
        raise ValueError('ledger excede limite de 16 MiB; auditoria inconclusiva')
    raw = Path(path).read_bytes()
    if not raw.endswith(b'\n') or raw.startswith(b'\xef\xbb\xbf'):
        raise ValueError('ledger truncado ou com BOM')
    lines = raw.splitlines(keepends=True)
    def parse(line):
        return json.loads(line, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('número inválido')))
    records = [parse(line) for line in lines]
    if len(records) < 2 or records[0] != {'type': 'header', 'version': 1}:
        raise ValueError('cabeçalho inválido')
    footer = records[-1]
    if footer.get('type') != 'footer' or footer.get('sha256') != hashlib.sha256(b''.join(lines[:-1])).hexdigest():
        raise ValueError('rodapé ou hash inválido')
    events, results = {}, {}
    for item in records[1:-1]:
        if item.get('type') == 'event':
            data = item['data']
            identifier = data['id']
            if str(uuid.UUID(identifier)) != identifier or identifier in events:
                raise ValueError('UUID de evento inválido ou repetido')
            events[identifier] = data
            if len(events) > MAX_ROWS:
                raise ValueError('ledger excede limite de eventos; auditoria inconclusiva')
        elif item.get('type') == 'result':
            identifier = item['id']
            if identifier in results or type(item['local_rc']) is not int or item['local_rc'] != 0:
                raise ValueError('resultado repetido ou publicação não aceita localmente')
            results[identifier] = item
        else:
            raise ValueError('registro desconhecido')
    if set(events) != set(results) or footer.get('events') != len(events) or footer.get('results') != len(results):
        raise ValueError('ledger incompleto')
    if not events:
        raise ValueError('ledger vazio')
    return list(events.values())


def read_scope(path, parameters_path, run_id, table, bucket, ledger_path=None):
    scope = json.loads(Path(path).read_text(encoding='utf-8'))
    if scope.get('version') != 1 or any(scope.get(k) != v for k, v in [('run_id', run_id), ('pg_table', table), ('influx_bucket', bucket)]):
        raise ValueError('escopo divergente')
    if scope.get('pg_empty_before') is not True or scope.get('influx_empty_before') is not True:
        raise ValueError('ausente prova de destinos vazios antes da carga')
    if type(scope.get('generator_exit')) is not int or scope['generator_exit'] != 0 or not ledger_path or scope.get('ledger_sha256') != file_hash(ledger_path):
        raise ValueError('ledger final ou saída do gerador sem comprovação')
    raw = Path(parameters_path).read_bytes()
    if scope.get('parameters_sha256') != hashlib.sha256(raw).hexdigest():
        raise ValueError('hash dos parâmetros divergente')
    params = {}
    for line in raw.decode('utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            if k in params:
                raise ValueError('parâmetro duplicado')
            params[k] = v
    if params.get('PG_TABLE') != table or params.get('INFLUXDB_BUCKET') != bucket or params.get('EXPERIMENT_LABEL') != scope.get('experiment'):
        raise ValueError('parâmetros de destino divergentes')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
        raise ValueError('tabela inválida')
    return scope


def pg_key(row):
    return tuple(str(row[k]) if k == 'value' else int(row[k]) if k == 'created_at' else row[k] for k in FIELDS)


def influx_key(row, experiment):
    return (row['metric'], row['sensor_id'], row['location'], row['production_line_id'], row['unit'], experiment, int(row['created_at']))


def compare(events, pg_rows, influx_rows, experiment):
    expected_pg = Counter(pg_key(e) for e in events)
    actual_pg = Counter(pg_key(e) for e in pg_rows)
    expected_influx = {}
    for event in events:
        key = influx_key(event, experiment)
        if key in expected_influx:
            raise ValueError('colisão de chave física Influx: resultados ambíguos')
        expected_influx[key] = event['value']
    actual_influx = {}
    for row in influx_rows:
        key = influx_key(row, row['experiment'])
        if key in actual_influx:
            raise ValueError('consulta Influx retornou chave duplicada')
        actual_influx[key] = row['value']
    return {'pg_missing': sum((expected_pg - actual_pg).values()), 'pg_extra': sum((actual_pg - expected_pg).values()),
            'influx_missing': len(expected_influx.keys() - actual_influx.keys()),
            'influx_extra': len(actual_influx.keys() - expected_influx.keys()),
            'influx_value_mismatch': sum(type(expected_influx[k]) is not type(actual_influx[k]) or expected_influx[k] != actual_influx[k] for k in expected_influx.keys() & actual_influx.keys())}


def query_pg(table):
    import psycopg2
    from psycopg2 import sql
    from psycopg2.extras import RealDictCursor
    host, port, _ = connection_endpoints(os.environ, os.path.exists('/.dockerenv'))
    conn = psycopg2.connect(host=host, port=port, dbname=os.environ['PG_DB'], user=os.environ['PG_USER'], password=os.environ['PG_PASSWORD'])
    try:
        conn.set_session(readonly=True, autocommit=False)
        with conn.cursor(name='persistence_audit', cursor_factory=RealDictCursor) as cur:
            cur.execute(sql.SQL('SELECT sensor_id, production_line_id, location, metric, unit, value, created_at FROM {}').format(sql.Identifier(table)))
            for row in cur:
                yield row
    finally:
        conn.close()


def influx_records_to_rows(records):
    points = {}
    for record in records:
        v = record.values
        allowed = {'result', 'table', '_start', '_stop', '_time', '_value', '_field', '_measurement', 'sensor_id', 'location', 'production_line_id', 'unit', 'experiment', 'audit_ns'}
        if set(v) - allowed:
            raise ValueError('tag ou coluna Influx inesperada: chave física não reconhecida')
        field = v['_field']
        if field not in ('value', 'created_at', 'ingested_at'):
            raise ValueError('campo Influx inesperado')
        ns = int(v['audit_ns'])
        if ns % 1000000:
            raise ValueError('timestamp Influx não está em milissegundos')
        ms = ns // 1000000
        row = dict(metric=v['_measurement'], sensor_id=v['sensor_id'], location=v['location'], production_line_id=v['production_line_id'], unit=v['unit'], experiment=v['experiment'], created_at=ms)
        key = influx_key(row, row['experiment'])
        point = points.setdefault(key, {'row': row, 'fields': {}})
        if len(points) > MAX_ROWS:
            raise ValueError('Influx excede limite de pontos; auditoria inconclusiva')
        if field in point['fields']:
            raise ValueError('campo Influx duplicado')
        point['fields'][field] = record.get_value()
    rows = []
    for point in points.values():
        fields, row = point['fields'], point['row']
        if set(fields) != {'value', 'created_at', 'ingested_at'}:
            raise ValueError('ponto Influx com campos ausentes')
        if type(fields['created_at']) is not int or fields['created_at'] != row['created_at'] or type(fields['ingested_at']) is not int:
            raise ValueError('campos de tempo Influx inválidos')
        row['value'] = fields['value']
        rows.append(row)
    return rows


def influx_field_stream(bucket):
    from influxdb_client import InfluxDBClient
    _, _, url = connection_endpoints(os.environ, os.path.exists('/.dockerenv'))
    client = InfluxDBClient(url=url, token=os.environ['INFLUXDB_TOKEN'], org=os.environ['INFLUXDB_ORG'])
    try:
        query = 'from(bucket: ' + json.dumps(bucket) + ') |> range(start: time(v: -9223372036854775806), stop: time(v: 9223372036854775807)) |> map(fn: (r) => ({r with audit_ns: string(v: int(v: r._time))}))'
        for record in client.query_api().query_stream(query, org=os.environ['INFLUXDB_ORG']):
            v = record.values
            allowed = {'result', 'table', '_start', '_stop', '_time', '_value', '_field', '_measurement', 'sensor_id', 'location', 'production_line_id', 'unit', 'experiment', 'audit_ns'}
            if set(v) - allowed or v['_field'] not in ('value', 'created_at', 'ingested_at'):
                raise ValueError('tag ou campo Influx inesperado')
            ns = int(v['audit_ns'])
            if ns % 1000000:
                raise ValueError('timestamp Influx não está em milissegundos')
            row = dict(metric=v['_measurement'], sensor_id=v['sensor_id'], location=v['location'], production_line_id=v['production_line_id'], unit=v['unit'], experiment=v['experiment'], created_at=ns // 1000000)
            yield influx_key(row, row['experiment']), v['_field'], record.get_value()
    finally:
        client.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('ledger', 'scope', 'parameters', 'run-id', 'pg-table', 'influx-bucket'):
        p.add_argument('--' + arg, required=True)
    args = p.parse_args()
    try:
        scope = read_scope(args.scope, args.parameters, args.run_id, args.pg_table, args.influx_bucket, args.ledger)
        from persistence_disk_audit import load_ledger, compare_streams
        with tempfile.TemporaryDirectory(prefix='persistence-audit-') as tmp:
            db = sqlite3.connect(os.path.join(tmp, 'audit.sqlite'))
            try:
                load_ledger(db, args.ledger, scope['experiment'])
                result = compare_streams(db, query_pg(args.pg_table), influx_field_stream(args.influx_bucket))
            finally:
                db.close()
        print(json.dumps({'run_id': args.run_id, 'counts': result, 'warning': 'A prova de escopo não exclui escritor externo concorrente; UUIDs individuais não são comprovados nos bancos.'}, ensure_ascii=False))
        return int(any(result.values()))
    except Exception as exc:
        detail = ': ' + str(exc) if isinstance(exc, (ValueError, KeyError, FileNotFoundError)) else ''
        print('Auditoria inconclusiva: ' + type(exc).__name__ + detail, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
