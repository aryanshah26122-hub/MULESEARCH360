import json
import math
from io import BytesIO
import networkx as nx
import pytest
from pypdf import PdfReader
from fastapi.testclient import TestClient
from backend.app import app

@pytest.fixture(scope='module')
def client():
    with TestClient(app) as c: yield c

def test_explanation_and_shap_additivity(client):
    r=client.get('/api/account/ACC-0931/explain'); assert r.status_code==200
    e=r.json(); assert e['alert'] is False and e['split']=='train' and e['baseline_alert'] is True
    assert e['score'] < e['threshold'] and e['mitigating_evidence']
    odds=e['shap']['base_value']+sum(x['contribution_log_odds'] for x in e['shap']['contributions'])
    assert math.isclose(1/(1+math.exp(-odds)), e['score']/100, rel_tol=1e-5)
    assert 0 <= e['anomaly']['training_percentile'] <= 1
    assert e['transactions'] and 'tx_id' in e['transactions'][0]
    assert 'not proof' in e['disclaimer']

def test_api_reads(client):
    for path in ['/api/alerts','/api/search?q=0931','/api/dataset','/api/scenarios','/api/scenarios/R-CYCLE-0','/api/metrics','/api/account/ACC-0931/graph','/api/account/ACC-0931/replay','/api/account/ACC-0931/trails?window_minutes=15']:
        r=client.get(path); assert r.status_code==200, (path,r.text)
    assert 'ACC-0931' in client.get('/api/search?q=0931').json()['accounts']
    assert client.get('/api/dataset').json()['transfers']==90365
    assert client.get('/api/account/NOT-REAL/explain').status_code==404
    assert client.get('/api/scenarios/invalid').status_code==404
    assert client.get('/api/account/ACC-0931/trails?window_minutes=20').status_code==422
    graph=client.get('/api/account/ACC-0931/graph').json()
    assert graph['nodes'] and graph['edges'] and 'truncated' in graph
    replay=client.get('/api/account/ACC-0931/replay').json()
    assert replay['transactions'] == sorted(replay['transactions'],key=lambda t:(t['timestamp'],t['tx_id']))

def test_disposition(client,monkeypatch,tmp_path):
    import backend.app as module
    (tmp_path/'exports').mkdir(); monkeypatch.setattr(module,'ROOT',tmp_path)
    assert client.post('/api/case/ACC-0931/disposition',json={'status':'wrong'}).status_code==422
    assert client.post('/api/case/missing/disposition',json={'status':'open'}).status_code==404
    r=client.post('/api/case/ACC-0931/disposition',json={'status':'reviewing','notes':'Test note'})
    assert r.status_code==200
    r=client.post('/api/case/ACC-0931/disposition',json={'status':'escalated','notes':'Second note'})
    saved=client.get('/api/account/ACC-0931/explain').json()['disposition']
    assert saved['notes']=='Second note' and len(saved['history'])==2
    assert client.get('/api/export/ACC-0931/json').json()['disposition']['history'][0]['notes']=='Test note'

def test_exports(client):
    for suffix in ('json','graph.json','graphml','pdf'):
        r=client.get('/api/export/ACC-0931/'+suffix); assert r.status_code==200,(suffix,r.text[:200])
        assert 'attachment' in r.headers['content-disposition']
        if suffix=='graphml':
            g=nx.parse_graphml(r.text); assert len(g)>0
        if suffix=='pdf':
            pdf=PdfReader(BytesIO(r.content)); assert len(pdf.pages) >= 1
            assert 'ACC-0931' in ''.join(page.extract_text() for page in pdf.pages)
        if suffix=='json': assert r.json()['account_id']=='ACC-0931'

def test_baseline_queue_and_graph_include_hidden_links(client):
    baseline=client.get('/api/alerts?detector=baseline&limit=1000').json()
    assert any(x['account_id']=='ACC-0931' for x in baseline['items'])
    model=client.get('/api/alerts?detector=model&limit=1000').json()
    assert not any(x['account_id']=='ACC-0931' for x in model['items'])
    detail=client.get('/api/account/ACC-0005/explain').json()
    hidden=[x for x in detail['graph']['shared_entities'] if not x['direct_transfer']]
    assert hidden
    graph=client.get('/api/account/ACC-0005/graph?limit=150').json()
    edges={(x['source'],x['target']) for x in graph['edges'] if x['kind']=='link'}
    assert any((x['account'],x['entity']) in edges and ('ACC-0005',x['entity']) in edges for x in hidden)

def test_benchmark_endpoint(client):
    result=client.get('/api/benchmark'); assert result.status_code==200
    data=result.json()
    if data['available']:
        assert 'separate from V2' in data['dataset']
        assert data['lightgbm']['test']['rows'] > 0

def test_amount_trail_api_preserves_contract(client):
    result=client.get('/api/account/ACC-0251/trails?window_minutes=60').json()
    assert 'trails' in result and len(result['amount_evidence'])==len(result['trails'])
    assert 'not proof' in result['note']
    for trail,detail in zip(result['trails'],result['amount_evidence']):
        assert len(trail)==len(detail['steps'])
        assert [s['tx_id'] for s in trail]==[s['tx_id'] for s in detail['steps']]
