import os
import pyotp
from fastapi.testclient import TestClient

from backend.app import app
from backend.auth import _FAILED_LOGINS, create_user


def test_auth_enforced_roles_csrf_and_lockout(tmp_path, monkeypatch):
    monkeypatch.setenv('MULETRACE_REQUIRE_AUTH', '1')
    monkeypatch.setenv('MULETRACE_USERS_FILE', str(tmp_path / 'users.json'))
    monkeypatch.setenv('MULETRACE_AUDIT_LOG', str(tmp_path / 'audit.jsonl'))
    _FAILED_LOGINS.clear()

    admin = create_user('admin1', 'StrongAdminPass123!', role='admin')
    create_user('analyst1', 'StrongAnalystPass123!', role='analyst')

    client = TestClient(app)

    # Logged-out requests are refused
    assert client.get('/api/dataset').status_code == 401
    assert client.get('/api/admin/users').status_code == 401
    assert client.get('/docs').status_code == 401

    # Analyst login works without TOTP, but admin routes return 403
    r = client.post('/api/auth/login', json={'username': 'analyst1', 'password': 'StrongAnalystPass123!'})
    assert r.status_code == 200
    assert r.headers.get('X-Frame-Options') == 'DENY'
    assert client.get('/api/dataset').status_code == 200
    assert client.get('/api/admin/users').status_code == 403

    # Logout clears session
    csrf = client.cookies.get('mt_csrf')
    assert client.post('/api/auth/logout', headers={'X-CSRF-Token': csrf}).status_code == 200
    assert client.get('/api/dataset').status_code == 401

    # Admin login requires TOTP
    r_bad = client.post('/api/auth/login', json={'username': 'admin1', 'password': 'StrongAdminPass123!', 'totp_code': '000000'})
    assert r_bad.status_code == 401

    totp = pyotp.TOTP(admin['totp_secret']).now()
    r_ok = client.post('/api/auth/login', json={'username': 'admin1', 'password': 'StrongAdminPass123!', 'totp_code': totp})
    assert r_ok.status_code == 200
    assert client.get('/api/admin/users').status_code == 200
    assert client.get('/api/admin/audit').status_code == 200

    # Lockout after 5 failed attempts
    for _ in range(5):
        client.post('/api/auth/login', json={'username': 'analyst1', 'password': 'WrongPassword123!'})
    r_lock = client.post('/api/auth/login', json={'username': 'analyst1', 'password': 'StrongAnalystPass123!'})
    assert r_lock.status_code == 429
