"""Import local stores transactionally. Existing conflicting database records abort the import."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from backend import postgres_store as db


def _object(path):
    if not path.exists(): return {}
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict): raise ValueError(f'{path.name} must contain an object')
    return value


def migrate(directory):
    directory = Path(directory)
    users = _object(directory / 'users.json')
    cases = _object(directory / 'dispositions.json')
    investigations = _object(directory / 'investigations.json')
    path = directory / 'audit_log.jsonl'
    audit = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()] if path.exists() else []
    if any(not isinstance(entry, dict) for entry in audit): raise ValueError('Audit entries must be objects')
    with db.connect() as conn:
        conn.execute(db.SCHEMA)
        db.lock_key(conn, 'migration', 'local-json')
        for table, column, records in [('mt_users', 'username', users), ('mt_cases', 'account_id', cases), ('mt_investigations', 'investigation_id', investigations)]:
            for key, value in records.items():
                if not isinstance(value, dict): raise ValueError(f'Invalid record in {table}')
                conn.execute(f'INSERT INTO {table} ({column}, data) VALUES (%s, %s) ON CONFLICT ({column}) DO NOTHING', (key, db.Jsonb(value)))
                existing = conn.execute(f'SELECT data FROM {table} WHERE {column} = %s', (key,)).fetchone()[0]
                if existing != value: raise ValueError(f'Conflicting record in {table}: {key}; no changes committed')
        counts = Counter()
        for entry in audit:
            canonical = json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
            digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
            counts[digest] += 1
            key = f'{digest}:{counts[digest]}'
            conn.execute('INSERT INTO mt_audit_logs (data, migration_key) VALUES (%s, %s) ON CONFLICT (migration_key) DO NOTHING', (db.Jsonb(entry), key))
    return {'users': len(users), 'cases': len(cases), 'investigations': len(investigations), 'audit_entries': len(audit)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', default='exports', help='Directory containing local JSON stores')
    args = parser.parse_args()
    if not db.enabled(): parser.error('DATABASE_URL must be set')
    print(migrate(args.directory))
