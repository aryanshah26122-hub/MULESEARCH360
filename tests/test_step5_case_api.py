from io import BytesIO
import json
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app import app

LEAKAGE_KEYS = {'is_mule', 'ring_id', 'scenario_id', 'role'}


@pytest.fixture(scope='module')
def client():
    with TestClient(app) as c:
        yield c


def _assert_no_leakage(obj):
    text = json.dumps(obj)
    for key in LEAKAGE_KEYS:
        assert f'"{key}"' not in text, f'Ground-truth key leaked: {key}'


def test_critical_high_medium_and_hard_negative_cases(client):
    # Critical account
    r_crit = client.get('/api/account/ACC-0251/explain')
    assert r_crit.status_code == 200
    crit = r_crit.json()
    assert crit['rule_assessment']['classification']['tier'] == 'Critical'
    assert crit['rule_assessment']['classification']['flagged'] is True
    assert crit['rule_assessment']['classification']['batch_candidate'] is True
    assert crit['provenance']['dataset_version'] == 'data_v2 (synthetic, seed 42)'
    assert crit['provenance']['model_score_available'] is True
    assert crit['case_summary']['sections']
    assert 'not proof' in crit['disclaimer'].lower()
    _assert_no_leakage(crit)

    # High account via Policy C2 (critical rule + score >= candidate_threshold)
    r_high = client.get('/api/account/ACC-0031/explain')
    assert r_high.status_code == 200
    high = r_high.json()
    assert high['rule_assessment']['classification']['tier'] == 'High'
    assert high['rule_assessment']['classification']['flagged'] is True
    assert high['rule_assessment']['classification']['batch_candidate'] is True
    _assert_no_leakage(high)

    # Medium watchlist with uncorroborated critical evidence (manual lookup still works)
    r_med = client.get('/api/account/ACC-0491/explain')
    assert r_med.status_code == 200
    med = r_med.json()
    assert med['rule_assessment']['classification']['tier'] == 'Medium'
    assert med['rule_assessment']['classification']['flagged'] is False
    assert med['rule_assessment']['classification']['batch_candidate'] is False
    assert any(r['hit'] is True and r['severity'] == 'critical' for r in med['rule_assessment']['rules'])
    assert any(r['status'] == 'NOT_EVALUABLE' for r in med['rule_assessment']['rules'])
    _assert_no_leakage(med)

    # Legitimate merchant hard-negative control (unflagged)
    r_merch = client.get('/api/account/ACC-0931/explain')
    assert r_merch.status_code == 200
    merch = r_merch.json()
    assert merch['rule_assessment']['classification']['flagged'] is False
    assert merch['mitigating_evidence']
    _assert_no_leakage(merch)


def test_unavailable_score_and_invalid_account(client):
    # Historical cutoff -> model_score unavailable, critical rule remains Medium with warning
    r_hist = client.get('/api/account/ACC-0251/rules?cutoff=2026-12-15T00:00:00Z')
    assert r_hist.status_code == 200
    hist = r_hist.json()
    assert hist['model_score'] is None
    assert hist['classification']['model_score_available'] is False
    assert hist['classification']['tier'] in ('Medium', 'Low')
    assert hist['classification']['flagged'] is False

    assert client.get('/api/account/NOT-REAL/explain').status_code == 404


def test_rule_enrichment_shap_and_exports(client):
    data = client.get('/api/account/ACC-0251/explain').json()
    rules = data['rule_assessment']['rules']
    assert len(rules) == 8
    for r in rules:
        assert r['rule_name']
        assert r['triggered_condition']
        assert r['status'] in ('HIT', 'NO_HIT', 'NOT_EVALUABLE')
    hit_rules = [r for r in rules if r['hit'] is True]
    assert hit_rules and hit_rules[0]['evidence_transactions']
    assert data['shap']['scale'] == 'raw LightGBM log-odds'
    assert 'limitations' in data['shap']

    # JSON export includes Step 5 fields and no leakage
    exp_json = client.get('/api/export/ACC-0251/json')
    assert exp_json.status_code == 200
    ej = exp_json.json()
    assert 'case_summary' in ej and 'provenance' in ej and 'rule_assessment' in ej
    _assert_no_leakage(ej)

    # PDF export includes tier, summary, and provenance
    exp_pdf = client.get('/api/export/ACC-0251/pdf')
    assert exp_pdf.status_code == 200
    text = ''.join(p.extract_text() for p in PdfReader(BytesIO(exp_pdf.content)).pages)
    assert 'Risk tier: Critical' in text
    assert 'Case summary:' in text
    for key in LEAKAGE_KEYS:
        assert key not in text


def test_alerts_tier_filter(client):
    # 1-3, 13, 15: Policy C2 All flagged alerts includes Critical + High, includes ACC-0031, excludes Medium/Low, exact total
    r_all = client.get('/api/alerts?detector=model&limit=200')
    assert r_all.status_code == 200
    all_body = r_all.json()
    assert all_body['mode'] == 'policy_c2'
    assert all_body['total_is_exact'] is True
    assert all_body['returned'] == len(all_body['items']) == all_body['total']
    assert all_body['has_more'] is False
    tiers_all = {x['tier'] for x in all_body['items']}
    assert tiers_all == {'Critical', 'High'}
    assert all(x['flagged'] is True for x in all_body['items'])
    ids_all = {x['account_id'] for x in all_body['items']}
    assert 'ACC-0251' in ids_all
    assert 'ACC-0031' in ids_all
    assert 'ACC-0491' not in ids_all
    assert 'ACC-0931' not in ids_all
    _assert_no_leakage(all_body)

    # 4: Explicit legacy model-only mode
    r_mo = client.get('/api/alerts?detector=model&model_only=true&limit=200')
    assert r_mo.status_code == 200
    mo_body = r_mo.json()
    assert mo_body['mode'] == 'model_only'
    assert mo_body['total_is_exact'] is True
    mo_ids = {x['account_id'] for x in mo_body['items']}
    assert 'ACC-0251' in mo_ids
    assert 'ACC-0031' not in mo_ids

    # 5-6, 11, 14: Critical & High filters match individual case classifications
    r_crit = client.get('/api/alerts?detector=model&tier=Critical&limit=200')
    assert r_crit.status_code == 200
    crit_body = r_crit.json()
    assert crit_body['total_is_exact'] is True
    assert crit_body['items'] and all(x['tier'] == 'Critical' and x['flagged'] is True for x in crit_body['items'])

    r_high = client.get('/api/alerts?detector=model&tier=High&limit=200')
    assert r_high.status_code == 200
    high_body = r_high.json()
    assert high_body['total_is_exact'] is True
    assert high_body['items'] and all(x['tier'] == 'High' and x['flagged'] is True for x in high_body['items'])
    assert 'ACC-0031' in {x['account_id'] for x in high_body['items']}
    assert crit_body['total'] + high_body['total'] == all_body['total']

    # 7, 13: Medium filter returns only Medium and marks partial total honestly when capped
    r_med = client.get('/api/alerts?detector=model&tier=Medium&limit=5&offset=0')
    assert r_med.status_code == 200
    med_body = r_med.json()
    assert med_body['returned'] == 5
    assert med_body['total_is_exact'] is False
    assert med_body['total'] is None
    assert med_body['has_more'] is True
    assert all(x['tier'] == 'Medium' and x['flagged'] is False for x in med_body['items'])

    # 8-9, 14: Low filter returns only Low, excludes below-candidate rule hits (ACC-0491, ACC-0931), matches explain
    r_low = client.get('/api/alerts?detector=model&tier=Low&limit=10&offset=0')
    assert r_low.status_code == 200
    low_body = r_low.json()
    assert low_body['sort_order'] == 'risk_score_asc'
    assert low_body['returned'] == 10
    assert low_body['total_is_exact'] is False and low_body['total'] is None and low_body['has_more'] is True
    assert all(x['tier'] == 'Low' and x['flagged'] is False for x in low_body['items'])
    low_ids = {x['account_id'] for x in low_body['items']}
    assert 'ACC-0491' not in low_ids and 'ACC-0931' not in low_ids
    first_low = client.get(f"/api/account/{low_body['items'][0]['account_id']}/explain").json()
    assert first_low['rule_assessment']['classification']['tier'] == 'Low'

    # 12: Pagination does not duplicate or omit accounts
    p1 = client.get('/api/alerts?detector=model&tier=Low&limit=5&offset=0').json()['items']
    p2 = client.get('/api/alerts?detector=model&tier=Low&limit=5&offset=5').json()['items']
    assert [x['account_id'] for x in p1] + [x['account_id'] for x in p2] == [x['account_id'] for x in low_body['items']]


def test_alerts_missing_score_handling(monkeypatch):
    import pandas as pd
    import backend.app as app_module
    from types import SimpleNamespace

    mock_scores = pd.DataFrame({
        'split': ['validation', 'validation'],
        'risk_score': [float('nan'), 0.01],
        'alert': [0, 0],
    }, index=['MISS-1', 'LOW-1'])
    mock_service = SimpleNamespace(scores=mock_scores, baseline=pd.DataFrame(), transfers=pd.DataFrame())
    monkeypatch.setattr(app_module, 'service', lambda: mock_service)

    def fake_ra(s, acc, cutoff=None, enrich=True):
        if acc == 'MISS-1':
            return {'classification': {'tier': 'Medium', 'flagged': False, 'model_score_available': False}}
        return {'classification': {'tier': 'Low', 'flagged': False, 'model_score_available': True}}

    monkeypatch.setattr(app_module, 'rule_assessment', fake_ra)
    with TestClient(app_module.app) as c:
        low_res = c.get('/api/alerts?detector=model&tier=Low&limit=10').json()
        med_res = c.get('/api/alerts?detector=model&tier=Medium&limit=10').json()
    assert [x['account_id'] for x in low_res['items']] == ['LOW-1']
    assert [x['account_id'] for x in med_res['items']] == ['MISS-1']
    assert low_res['total_is_exact'] is True and low_res['total'] == 1
    assert med_res['total_is_exact'] is True and med_res['total'] == 1
