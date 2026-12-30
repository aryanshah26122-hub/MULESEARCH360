import uuid
from io import BytesIO
from pypdf import PdfReader
from fastapi.testclient import TestClient
from backend.app import app


def test_distinct_cases_same_account_and_legacy_retained(monkeypatch,tmp_path):
    monkeypatch.setenv('MULETRACE_CASE_STORE',str(tmp_path/'old.json'))
    monkeypatch.setenv('MULETRACE_INVESTIGATION_STORE',str(tmp_path/'new.json'))
    a,b=str(uuid.uuid4()),str(uuid.uuid4()); account='ACC-0797'
    with TestClient(app) as c:
        assert c.post(f'/api/case/{account}/disposition',json={'status':'open','notes':'legacy'}).status_code==200
        for ident,tx,note in [(a,'TX-0000105','first'),(b,'TX-0000001','second')]:
            r=c.post(f'/api/investigations/{ident}/account/{account}/disposition',json={'status':'reviewing','notes':note,'transaction_id':tx});assert r.status_code==200,r.text
        assert c.get(f'/api/investigations/{a}').json()['accounts'][account]['notes']=='first'
        assert c.get(f'/api/investigations/{b}').json()['accounts'][account]['notes']=='second'
        assert c.get(f'/api/account/{account}/explain').json()['disposition']['notes']=='legacy'
        assert c.post(f'/api/investigations/{a}/account/{account}/disposition',json={'status':'open','transaction_id':'TX-0000001'}).status_code==422
        doc=c.get(f'/api/export/{account}/json?investigation_id={a}').json();assert doc['disposition']['notes']=='first' and doc['complaint_context']['transaction_id']=='TX-0000105'
        text=' '.join(p.extract_text() for p in PdfReader(BytesIO(c.get(f'/api/export/{account}/pdf?investigation_id={a}').content)).pages)
        assert a in text and 'first' in text and 'second' not in text
