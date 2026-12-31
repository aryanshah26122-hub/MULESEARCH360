import pandas as pd
import pytest
from fastapi.testclient import TestClient
from backend.app import app

client = TestClient(app)


def _write_valid_organizer_data(directory):
    pd.DataFrame([{'account_id': 'a'}, {'account_id': 'b'}]).to_csv(directory / 'accounts.csv', index=False)
    pd.DataFrame([{'tx_id': 't1', 'src_account': 'a', 'dst_account': 'b', 'amount': 100.0, 'timestamp': '2026-01-01T00:00:00Z'}]).to_csv(directory / 'transfers.csv', index=False)
    pd.DataFrame([{'device_id': 'd1', 'account_id': 'a', 'first_seen': '2026-01-01T00:00:00Z'}]).to_csv(directory / 'devices.csv', index=False)
    pd.DataFrame([{'beneficiary_id': 'ben1', 'account_id': 'b', 'linked_at': '2026-01-01T00:00:00Z'}]).to_csv(directory / 'beneficiaries.csv', index=False)


def test_organizer_status_missing(tmp_path, monkeypatch):
    monkeypatch.setenv('MULETRACE_ORGANIZER_DIR', str(tmp_path))
    resp = client.get('/api/organizer/status')
    assert resp.status_code == 200
    data = resp.json()
    assert data['available'] is False
    assert data['scoring_available'] is False
    assert data['validation']['status'] == 'missing'
    assert 'accounts.csv' in data['expected_files']

    load_resp = client.post('/api/organizer/load')
    assert load_resp.status_code == 404


def test_organizer_load_success_and_no_scores(tmp_path, monkeypatch):
    _write_valid_organizer_data(tmp_path)
    monkeypatch.setenv('MULETRACE_ORGANIZER_DIR', str(tmp_path))
    resp = client.post('/api/organizer/load')
    assert resp.status_code == 200
    data = resp.json()
    assert data['available'] is True
    assert data['scoring_available'] is False
    assert data['run_id'].startswith('org-')
    assert data['row_counts'] == {'accounts': 2, 'transfers': 1, 'devices': 1, 'beneficiaries': 1}
    assert data['graph_counts'] == {'nodes': 4, 'edges': 3}
    assert data['validation']['status'] == 'valid'
    assert 'accounts' in data['fingerprints']
    assert 'score' not in data and 'risk_tier' not in data and 'predictions' not in data


def test_organizer_invalid_dataset_returns_422(tmp_path, monkeypatch):
    _write_valid_organizer_data(tmp_path)
    pd.DataFrame([{'tx_id': 't1', 'src_account': 'a', 'dst_account': 'a', 'amount': 10, 'timestamp': '2026-01-01T00:00:00Z'}]).to_csv(tmp_path / 'transfers.csv', index=False)
    monkeypatch.setenv('MULETRACE_ORGANIZER_DIR', str(tmp_path))

    status_resp = client.get('/api/organizer/status')
    assert status_resp.status_code == 200
    assert status_resp.json()['available'] is False
    assert status_resp.json()['validation']['status'] == 'invalid'

    load_resp = client.post('/api/organizer/load')
    assert load_resp.status_code == 422
    assert 'Self transfer' in load_resp.json()['detail']


def test_v2_endpoints_unchanged():
    resp = client.get('/api/dataset')
    assert resp.status_code == 200
