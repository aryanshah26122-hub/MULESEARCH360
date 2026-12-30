import pandas as pd
from fastapi.testclient import TestClient
from backend.app import app
from backend.complaint_trace import trace


def sample():
    return pd.DataFrame([
        {'tx_id':'t0','src_account':'A','dst_account':'B','amount':100,'timestamp':'2026-01-01 00:00:00'},
        {'tx_id':'t1','src_account':'B','dst_account':'C','amount':60,'timestamp':'2026-01-01 01:00:00'},
        {'tx_id':'t2','src_account':'B','dst_account':'D','amount':80,'timestamp':'2026-01-01 02:00:00'},
        {'tx_id':'t3','src_account':'C','dst_account':'E','amount':70,'timestamp':'2026-01-01 03:00:00'},
        {'tx_id':'t4','src_account':'E','dst_account':'F','amount':30,'timestamp':'2026-01-01 03:00:00'},
        {'tx_id':'t5','src_account':'D','dst_account':'Z','amount':50,'timestamp':'2026-01-05 00:00:00'},
    ]).assign(status='SETTLED')

def test_complaint_fifo_conserves_and_excludes_same_time_and_late():
    result=trace(sample(),'t0')
    assert result['conservation_ok'] and result['conservation_total']==100
    assert [(e['tx_id'],e['estimated_amount']) for e in result['edges']]==[('t1',60),('t2',40),('t3',60)]
    assert all(e['hop']<=5 for e in result['edges'])

def test_trace_hop_and_scan_limits():
    result=trace(sample(),'t0',max_hops=2,max_events=1)
    assert result['limits']['search_truncated'] and result['conservation_ok']
    assert result['estimated_at_hop_limit']==60 and result['estimated_remaining_in_window']==40

def test_transaction_lookup_trace_and_saved_case_flow(tmp_path,monkeypatch):
    monkeypatch.setenv('MULETRACE_CASE_STORE',str(tmp_path/'cases.json'))
    with TestClient(app) as c:
        assert c.get('/api/transaction/UNKNOWN').status_code==404
        tx=c.get('/api/transaction/TX-0000105'); assert tx.status_code==200
        result=c.get('/api/transaction/TX-0000105/trace').json(); assert result['conservation_ok']
        account=tx.json()['dst_account']
        assert c.post(f'/api/case/{account}/disposition',json={'status':'reviewing','notes':'investigate','transaction_id':'TX-0000105'}).status_code==200
        assert any(x['account_id']==account and x['transaction_id']=='TX-0000105' for x in c.get('/api/cases').json()['cases'])
        assert c.get(f'/api/export/{account}/pdf').status_code==200
        assert c.get('/api/review-queue').status_code==200
        assert c.get('/api/evaluation/ranking').status_code==200

def test_complaint_root_survives_connected_account_case_and_exports(tmp_path,monkeypatch):
    from io import BytesIO
    import networkx as nx
    from pypdf import PdfReader
    monkeypatch.setenv('MULETRACE_CASE_STORE',str(tmp_path/'cases.json'))
    with TestClient(app) as c:
        root=c.get('/api/transaction/TX-0000105').json()
        trace_result=c.get('/api/transaction/TX-0000105/trace').json()
        graph=c.get(f"/api/account/{root['dst_account']}/graph?limit=150").json()
        account=next(n['id'] for n in graph['nodes'] if n['kind']=='account' and n['id'] not in (root['src_account'],root['dst_account']))
        r=c.post(f'/api/case/{account}/disposition',json={'status':'reviewing','notes':'Connected account review','transaction_id':root['tx_id']})
        assert r.status_code==200, r.text
        assert r.json()['transaction_id']==root['tx_id']
        case=next(x for x in c.get('/api/cases').json()['cases'] if x['account_id']==account)
        assert case['transaction_id']==root['tx_id'] and case['notes']=='Connected account review'
        report=c.get(f'/api/export/{account}/json').json()
        assert report['account_id']==account and report['complaint_context']['transaction_id']==root['tx_id']
        assert report['complaint_context']['starting_amount']==root['amount']
        pdf=PdfReader(BytesIO(c.get(f'/api/export/{account}/pdf').content))
        text=' '.join(p.extract_text() for p in pdf.pages)
        assert root['tx_id'] in text and account in text and 'Connected account review' in text
        graph=nx.parse_graphml(c.get(f'/api/export/{account}/graphml').text)
        assert graph.graph['complaint_transaction_id']==root['tx_id'] and graph.graph['complaint_inspected_account']==account
        # An invalid root is never silently accepted.
        assert c.post(f'/api/case/{account}/disposition',json={'status':'open','transaction_id':'TX-MISSING'}).status_code==422
        assert c.get(f'/api/export/{account}/json?transaction_id=TX-MISSING').status_code==404
