"""Opt-in tests: TEST_DATABASE_URL must point to a disposable PostgreSQL database."""
import json
import os
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest
import pyotp
from fastapi.testclient import TestClient

from backend import postgres_store as db
from backend.auth import authenticate, create_user
from backend.case_store import read_cases, save_case, save_investigation
from backend.migrate_to_postgres import migrate


@pytest.fixture
def pg(monkeypatch):
    url = os.environ.get('TEST_DATABASE_URL')
    if not url: pytest.skip('TEST_DATABASE_URL not set; PostgreSQL integration not exercised')
    schema = 'mt_test_' + uuid.uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    monkeypatch.setenv('DATABASE_URL', make_conninfo(url, options=f'-c search_path={schema}'))
    monkeypatch.setenv('MULETRACE_SESSION_SECRET', 'integration-test-secret-at-least-32-bytes')
    try:
        with db.connect() as conn: conn.execute(db.SCHEMA)
        yield
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_persistence_concurrency_and_lockout(pg):
    create_user('analyst', 'Long-password-123!', 'analyst')
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda i: save_case('ignored', 'ACC-1', {'status': 'open', 'notes': str(i)}), range(20)))
    assert len(read_cases('ignored')['ACC-1']['history']) == 20
    investigation_id = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda i: save_investigation('ignored', investigation_id, 'TX-1', 'ACC-1', {'status': 'open', 'notes': str(i)}), range(10)))
    assert len(read_cases('ignored', 'investigations')[investigation_id]['accounts']['ACC-1']['history']) == 10
    def failed_login(_):
        return subprocess.run([sys.executable, '-c', "from backend.auth import authenticate; assert authenticate('analyst', 'wrong') is None"], capture_output=True, text=True, check=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(failed_login, range(5)))
    with pytest.raises(PermissionError): authenticate('analyst', 'Long-password-123!')


def test_migration_idempotency_and_conflict_rollback(pg, tmp_path):
    from backend.auth import PH
    user = {'username': 'legacy', 'role': 'admin', 'password_hash': PH.hash('Long-password-123!'), 'disabled': False, 'totp_secret': pyotp.random_base32(), 'recovery_hashes': [PH.hash('recovery-code')]}
    (tmp_path / 'users.json').write_text(json.dumps({'legacy': user}), encoding='utf-8')
    case = {'status': 'open', 'notes': 'old', 'history': [{'status': 'open', 'notes': 'old', 'recorded_at': '2026-01-01T00:00:00Z'}]}
    (tmp_path / 'dispositions.json').write_text(json.dumps({'ACC-1': case}), encoding='utf-8')
    iid = str(uuid.uuid4())
    investigation = {'investigation_id': iid, 'transaction_id': 'TX-1', 'created_at': '2026-01-01T00:00:00Z', 'updated_at': '2026-01-01T00:00:00Z', 'last_account': 'ACC-1', 'inspected_accounts': ['ACC-1'], 'accounts': {'ACC-1': case}}
    (tmp_path / 'investigations.json').write_text(json.dumps({iid: investigation}), encoding='utf-8')
    entry = {'timestamp': '2026-01-01T00:00:00Z', 'event': 'test', 'actor': 'legacy', 'detail': {}}
    (tmp_path / 'audit_log.jsonl').write_text(json.dumps(entry) + '\n' + json.dumps(entry) + '\n', encoding='utf-8')
    migrate(tmp_path); migrate(tmp_path)
    assert authenticate('legacy', 'Long-password-123!', pyotp.TOTP(user['totp_secret']).now())['username'] == 'legacy'
    assert read_cases('ignored')['ACC-1'] == case
    assert read_cases('ignored', 'investigations')[iid] == investigation
    with db.connect() as conn:
        assert conn.execute('SELECT data FROM mt_users WHERE username = %s', ('legacy',)).fetchone()[0] == user
        assert [row[0] for row in conn.execute('SELECT data FROM mt_audit_logs ORDER BY id')] == [entry, entry]
    (tmp_path / 'dispositions.json').write_text(json.dumps({'ACC-2': {'status': 'open'}, 'ACC-1': {'status': 'closed'}}), encoding='utf-8')
    with pytest.raises(ValueError): migrate(tmp_path)
    assert 'ACC-2' not in read_cases('ignored')
    assert read_cases('ignored')['ACC-1']['notes'] == 'old'


def test_database_auth_roles_totp_and_csrf(pg, monkeypatch):
    from backend.app import app
    monkeypatch.setenv('MULETRACE_SECURE_COOKIE', '1')
    admin = create_user('admin', 'Long-password-123!', 'admin')
    create_user('analyst', 'Long-password-123!', 'analyst')
    client = TestClient(app, base_url='https://testserver')
    assert client.get('/api/admin/users').status_code == 401
    login = client.post('/api/auth/login', json={'username': 'analyst', 'password': 'Long-password-123!'})
    assert login.status_code == 200
    assert any('HttpOnly' in h and 'Secure' in h for h in login.headers.get_list('set-cookie'))
    assert client.get('/api/admin/users').status_code == 403
    assert client.post('/api/case/ACC-0251/disposition', json={'status': 'open'}).status_code == 403
    assert client.post('/api/case/ACC-0251/disposition', json={'status': 'open'}, headers={'X-CSRF-Token': client.cookies['mt_csrf']}).status_code == 200
    client.post('/api/auth/logout')
    assert client.post('/api/auth/login', json={'username': 'admin', 'password': 'Long-password-123!'}).status_code == 401
    assert client.post('/api/auth/login', json={'username': 'admin', 'password': 'Long-password-123!', 'totp_code': pyotp.TOTP(admin['totp_secret']).now()}).status_code == 200
    assert client.get('/api/admin/users').status_code == 200


def test_origin_gate_preserves_database_lockout(pg, monkeypatch):
    from backend.app import app
    monkeypatch.setenv('RENDER', 'true')
    monkeypatch.setenv('MULETRACE_ORIGIN_SECRET', 'a' * 64)
    monkeypatch.setenv('MULETRACE_SECURE_COOKIE', '1')
    create_user('analyst', 'Long-password-123!', 'analyst')
    clients = [TestClient(app, base_url='https://testserver') for _ in range(2)]
    headers = {'X-Muletrace-Origin': 'a' * 64}
    assert clients[0].post('/api/auth/login', json={'username': 'analyst', 'password': 'Long-password-123!'}).status_code == 403
    assert clients[0].post('/api/auth/login', headers=headers, json={'username': 'analyst', 'password': 'Long-password-123!'}).status_code == 200
    assert clients[0].post('/api/auth/logout', headers=headers).status_code == 200
    for i in range(5):
        assert clients[i % 2].post('/api/auth/login', headers=headers, json={'username': 'analyst', 'password': 'wrong'}).status_code == 401
    response = clients[1].post('/api/auth/login', headers=headers, json={'username': 'analyst', 'password': 'Long-password-123!'})
    assert response.status_code == 429 and 'no-store' in response.headers['cache-control']
