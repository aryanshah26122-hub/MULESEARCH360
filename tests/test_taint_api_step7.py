from fastapi.testclient import TestClient
from backend.app import app


def test_v2_proportional_api_exposes_conservation_and_qualification():
    with TestClient(app) as client:
        response = client.get('/api/transaction/TX-0000105/proportional')
        assert response.status_code == 200
        data = response.json()
        assert data['available'] and data['conservation_ok'] and data['ledger_conservation_ok']
        assert data['seed_ids'] == ['TX-0000105']
        assert any(item['kind'] == 'v2_status_assumption' for item in data['warnings'])
        duplicate = client.get('/api/transaction/TX-0000105/proportional',
                               params={'additional_seeds':'TX-0000105'})
        assert duplicate.status_code == 200 and not duplicate.json()['available']
