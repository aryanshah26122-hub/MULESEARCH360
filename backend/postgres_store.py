"""PostgreSQL persistence primitives. Schema changes are applied explicitly by migration."""
import os
from contextlib import contextmanager

import psycopg
from psycopg.types.json import Jsonb


def enabled():
    return bool(os.environ.get('DATABASE_URL'))


@contextmanager
def connect():
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:
        yield conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS mt_users (
    username TEXT PRIMARY KEY CHECK (username <> ''),
    data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    CHECK (COALESCE(data->>'username' = username, false)),
    CHECK (COALESCE(data->>'role' IN ('analyst', 'admin'), false))
);
CREATE TABLE IF NOT EXISTS mt_cases (
    account_id TEXT PRIMARY KEY CHECK (account_id <> ''),
    data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object')
);
CREATE TABLE IF NOT EXISTS mt_investigations (
    investigation_id UUID PRIMARY KEY,
    data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    CHECK (COALESCE(data->>'investigation_id' = investigation_id::text, false))
);
CREATE TABLE IF NOT EXISTS mt_audit_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    migration_key TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS mt_login_attempts (
    username TEXT PRIMARY KEY,
    attempts JSONB NOT NULL CHECK (jsonb_typeof(attempts) = 'array')
);
"""


def lock_key(conn, namespace, key):
    # Transaction-scoped advisory locks also serialize creation of absent rows.
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (namespace + ':' + key,))


def read_records(kind):
    table, key = {'cases': ('mt_cases', 'account_id'), 'investigations': ('mt_investigations', 'investigation_id')}[kind]
    with connect() as conn:
        rows = conn.execute(f'SELECT {key}, data FROM {table}').fetchall()
        return {str(k): data for k, data in rows}


def write_record(conn, kind, key, data):
    table, column = {'cases': ('mt_cases', 'account_id'), 'investigations': ('mt_investigations', 'investigation_id')}[kind]
    conn.execute(f'INSERT INTO {table} ({column}, data) VALUES (%s, %s) ON CONFLICT ({column}) DO UPDATE SET data = EXCLUDED.data', (key, Jsonb(data)))
