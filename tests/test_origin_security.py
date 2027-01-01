import json
from pathlib import Path

from fastapi.testclient import TestClient
import pyotp

from backend.app import app
from backend.auth import _FAILED_LOGINS, create_user


TEST_ORIGIN = 'a' * 64  # Non-secret test fixture.
ORIGIN_HEADER = {'X-Muletrace-Origin': TEST_ORIGIN}


def _no_store(response):
    assert 'no-store' in response.headers['cache-control']
    assert response.headers['cdn-cache-control'] == 'no-store'
    assert response.headers['vercel-cdn-cache-control'] == 'no-store'
    assert TEST_ORIGIN not in response.text
    assert TEST_ORIGIN not in str(response.headers)


def _configure(monkeypatch, tmp_path):
    _FAILED_LOGINS.clear()
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setenv('RENDER', 'true')
    monkeypatch.setenv('MULETRACE_ORIGIN_SECRET', TEST_ORIGIN)
    monkeypatch.setenv('MULETRACE_REQUIRE_AUTH', '1')
    monkeypatch.setenv('MULETRACE_SECURE_COOKIE', '1')
    monkeypatch.setenv('MULETRACE_USERS_FILE', str(tmp_path / 'users.json'))
    monkeypatch.setenv('MULETRACE_AUDIT_LOG', str(tmp_path / 'audit.jsonl'))
    monkeypatch.setenv('MULETRACE_CASE_STORE', str(tmp_path / 'cases.json'))


def test_origin_fail_closed_and_public_liveness(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path)
    client = TestClient(app, base_url='https://testserver')
    for headers in ({}, {'X-Muletrace-Origin': 'incorrect'}, [('X-Muletrace-Origin', TEST_ORIGIN), ('X-Muletrace-Origin', TEST_ORIGIN)]):
        response = client.get('/api/cases', headers=headers)
        assert response.status_code == 403
        _no_store(response)
    response = client.get('/api/auth/me', headers={'X-Muletrace-Origin': 'incorrect'})
    assert response.status_code == 200 and response.json() == {'status': 'ok'}
    _no_store(response)
    response = client.post('/api/auth/me')
    assert response.status_code == 403
    _no_store(response)
    response = client.get('/api/cases', headers=ORIGIN_HEADER)
    assert response.status_code == 401
    _no_store(response)
    for invalid in ('', 'not-a-64-character-hex-secret'):
        monkeypatch.setenv('MULETRACE_ORIGIN_SECRET', invalid)
        for path in ('/api/cases', '/api/auth/me'):
            response = client.get(path, headers=ORIGIN_HEADER)
            assert response.status_code == 503
            _no_store(response)
    monkeypatch.setenv('MULETRACE_ORIGIN_SECRET', TEST_ORIGIN)
    monkeypatch.setenv('MULETRACE_REQUIRE_AUTH', '0')
    monkeypatch.setenv('MULETRACE_DISABLE_AUTH', '1')
    assert client.get('/api/cases', headers=ORIGIN_HEADER).status_code == 503
    monkeypatch.delenv('RENDER')
    monkeypatch.setenv('MULETRACE_ENV', 'production')
    assert client.get('/api/cases').status_code == 503


def test_origin_preserves_auth_csrf_totp_and_logout(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path)
    create_user('analyst', 'Disposable-password-123!', 'analyst')
    admin = create_user('admin', 'Disposable-password-456!', 'admin')
    client = TestClient(app, base_url='https://testserver')
    response = client.post('/api/auth/login', headers=ORIGIN_HEADER, json={'username': 'analyst', 'password': 'Disposable-password-123!'})
    assert response.status_code == 200
    assert any('HttpOnly' in h and 'Secure' in h for h in response.headers.get_list('set-cookie'))
    _no_store(response)
    assert client.get('/api/auth/me').json() == {'status': 'ok'}
    assert client.get('/api/auth/me', headers=ORIGIN_HEADER).json()['user']['username'] == 'analyst'
    assert client.get('/api/admin/users', headers=ORIGIN_HEADER).status_code == 403
    denied = client.post('/api/case/ACC-0251/disposition', headers=ORIGIN_HEADER, json={'status': 'open'})
    assert denied.status_code == 403
    _no_store(denied)
    csrf_headers = {**ORIGIN_HEADER, 'X-CSRF-Token': client.cookies['mt_csrf']}
    assert client.post('/api/case/ACC-0251/disposition', headers=csrf_headers, json={'status': 'open'}).status_code == 200
    assert client.post('/api/auth/logout', headers=csrf_headers).status_code == 200
    assert client.get('/api/cases', headers=ORIGIN_HEADER).status_code == 401
    assert client.post('/api/auth/login', headers=ORIGIN_HEADER, json={'username': 'admin', 'password': 'Disposable-password-456!'}).status_code == 401
    response = client.post('/api/auth/login', headers=ORIGIN_HEADER, json={'username': 'admin', 'password': 'Disposable-password-456!', 'totp_code': pyotp.TOTP(admin['totp_secret']).now()})
    assert response.status_code == 200
    assert client.get('/api/admin/users', headers=ORIGIN_HEADER).status_code == 200
    for _ in range(5):
        assert client.post('/api/auth/login', headers=ORIGIN_HEADER, json={'username': 'analyst', 'password': 'wrong'}).status_code == 401
    locked = client.post('/api/auth/login', headers=ORIGIN_HEADER, json={'username': 'analyst', 'password': 'Disposable-password-123!'})
    assert locked.status_code == 429
    _no_store(locked)


def test_local_mode_and_unhandled_error_are_not_cached(monkeypatch, tmp_path):
    _configure(monkeypatch, tmp_path)
    monkeypatch.delenv('RENDER')
    monkeypatch.delenv('MULETRACE_ENV', raising=False)
    monkeypatch.delenv('MULETRACE_ORIGIN_SECRET')
    client = TestClient(app, base_url='https://testserver', raise_server_exceptions=False)
    response = client.get('/api/auth/me')
    assert response.status_code == 200 and 'auth_required' in response.json()
    _no_store(response)
    response = client.get('/api/cases')
    assert response.status_code == 401
    _no_store(response)
    create_user('analyst', 'Disposable-password-123!', 'analyst')
    assert client.post('/api/auth/login', json={'username': 'analyst', 'password': 'Disposable-password-123!'}).status_code == 200
    import importlib
    app_module = importlib.import_module('backend.app')
    def fail(_path):
        raise RuntimeError('internal detail')
    monkeypatch.setattr(app_module, 'read_cases', fail)
    response = client.get('/api/cases')
    assert response.status_code == 500 and 'internal detail' not in response.text
    _no_store(response)


def test_vercel_proxy_configuration():
    config = json.loads((Path(__file__).resolve().parents[1] / 'frontend' / 'vercel.json').read_text())
    route = config['routes'][0]
    assert route['src'] == '/api/(.*)'
    assert route['dest'] == '$MULETRACE_BACKEND_ORIGIN/api/$1'
    assert route['env'] == ['MULETRACE_BACKEND_ORIGIN']
    assert route['headers']['Cache-Control'] == 'private, no-store'
    assert route['transforms'] == [{'type': 'request.headers', 'op': 'set', 'target': {'key': 'x-muletrace-origin'}, 'args': '$MULETRACE_ORIGIN_SECRET', 'env': ['MULETRACE_ORIGIN_SECRET']}]
    assert config['git']['deploymentEnabled']['muletrace-deployment'] is False
    root_config = json.loads((Path(__file__).resolve().parents[1] / 'vercel.json').read_text())
    assert root_config['git']['deploymentEnabled']['muletrace-deployment'] is False
