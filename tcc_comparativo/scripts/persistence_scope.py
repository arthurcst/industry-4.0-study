"""Create preflight and final scope attestations for a single isolated run."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_persistence import connection_endpoints, query_pg, file_hash
from persistence_disk_audit import validate_ledger


def digest(path):
    return file_hash(path)


def write_new(path, obj):
    with open(path, 'x', encoding='utf-8', newline='\n') as out:
        json.dump(obj, out, ensure_ascii=False, sort_keys=True)
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def destinations_absent(table, bucket):
    import psycopg2
    from influxdb_client import InfluxDBClient
    host, port, url = connection_endpoints(os.environ, os.path.exists('/.dockerenv'))
    conn = psycopg2.connect(host=host, port=port, dbname=os.environ['PG_DB'], user=os.environ['PG_USER'], password=os.environ['PG_PASSWORD'])
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute('SELECT to_regclass(%s)', (table,))
            if cur.fetchone()[0] is not None:
                raise ValueError('tabela já existe')
    finally:
        conn.close()
    client = InfluxDBClient(url=url, token=os.environ['INFLUXDB_TOKEN'], org=os.environ['INFLUXDB_ORG'])
    try:
        if client.buckets_api().find_bucket_by_name(bucket) is not None:
            raise ValueError('bucket já existe')
    finally:
        client.close()


def influx_empty(bucket):
    from influxdb_client import InfluxDBClient
    _, _, url = connection_endpoints(os.environ, os.path.exists('/.dockerenv'))
    client = InfluxDBClient(url=url, token=os.environ['INFLUXDB_TOKEN'], org=os.environ['INFLUXDB_ORG'])
    try:
        query = 'from(bucket: ' + json.dumps(bucket) + ') |> range(start: time(v: -9223372036854775806), stop: time(v: 9223372036854775807))'
        return not any(table.records for table in client.query_api().query(query, org=os.environ['INFLUXDB_ORG']))
    finally:
        client.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('stage', choices=('absent', 'empty', 'final'))
    p.add_argument('--dir', required=True)
    p.add_argument('--run-id', required=True)
    p.add_argument('--parameters', required=True)
    p.add_argument('--ledger')
    p.add_argument('--generator-exit', type=int)
    args = p.parse_args()
    directory = Path(args.dir)
    table, bucket, experiment = (os.environ[k] for k in ('PG_TABLE', 'INFLUXDB_BUCKET', 'EXPERIMENT_LABEL'))
    match = re.fullmatch(r'experimento_(reduzida|intermediaria|completa)_(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2})', args.run_id)
    if not match or experiment != match[1] or table != f'sensor_data_{experiment}_{match[2].replace("_", "")}' or bucket != f'iot_stream_{experiment}_{match[2].replace("_", "")}':
        raise ValueError('identificadores não correspondem ao run')
    base = {'version': 1, 'run_id': args.run_id, 'pg_table': table, 'influx_bucket': bucket, 'experiment': experiment, 'parameters_sha256': digest(args.parameters)}
    absent_file = directory / 'persistence_absent.json'
    empty_file = directory / 'persistence_empty.json'
    if args.stage == 'absent':
        destinations_absent(table, bucket)
        write_new(absent_file, base)
    elif args.stage == 'empty':
        if json.loads(absent_file.read_text(encoding='utf-8')) != base:
            raise ValueError('pré-verificação divergente')
        if next(query_pg(table), None) is not None or not influx_empty(bucket):
            raise ValueError('destino não vazio')
        write_new(empty_file, dict(base, pg_empty_before=True, influx_empty_before=True))
    else:
        proof = json.loads(empty_file.read_text(encoding='utf-8'))
        if any(proof.get(k) != v for k, v in base.items()) or proof.get('pg_empty_before') is not True or proof.get('influx_empty_before') is not True:
            raise ValueError('pré-verificação inválida')
        if args.generator_exit != 0 or not args.ledger:
            raise ValueError('gerador não concluiu com sucesso')
        validate_ledger(args.ledger, experiment)
        write_new(directory / 'persistence_scope.json', dict(proof, generator_exit=0, ledger_sha256=digest(args.ledger)))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        detail = ': ' + str(exc) if isinstance(exc, (ValueError, KeyError, FileNotFoundError)) else ''
        print(f'Escopo inconclusivo: {type(exc).__name__}{detail}', file=sys.stderr)
        sys.exit(2)
