import json
from pathlib import Path
import networkx as nx
import pandas as pd
import pytest
from backend.scenario_discovery import detect_patterns
from backend.trail_evidence import enrich_trails
from backend.case_store import read_cases, save_case

ROOT=Path(__file__).resolve().parents[1]

def test_full_graph_scenario_report_and_truncation():
    r=json.loads((ROOT/'results/technical_quality/scenario_recovery.json').read_text())
    assert all(x['recovered']==x['total']==5 for x in r['summary'].values())
    assert r['truncated_windows']==0 and r['truncated_cycle_anchors']==0
    tx=pd.DataFrame([{'src_account':'a','dst_account':str(i),'timestamp':'2026-01-01 00:00:00','tx_id':str(i)} for i in range(5)])
    assert detect_patterns(tx,max_events_per_window=2)['truncated_windows']>0

def test_amount_context_split_aggregation_and_gaps():
    g=nx.MultiDiGraph()
    for u,v,key,time,amount in [('a','b','1','2026-01-01 10:00:00',100),('d','b','2','2026-01-01 10:01:00',50),('b','c','3','2026-01-01 10:05:00',60),('b','e','4','2026-01-01 10:06:00',50)]:
        g.add_edge(u,v,key=key,kind='transfer',tx_id=key,timestamp=time,amount=amount)
    path=[{'source':'a','target':'b','tx_id':'1','timestamp':'2026-01-01 10:00:00','amount':100}, {'source':'b','target':'c','tx_id':'3','timestamp':'2026-01-01 10:05:00','amount':60}]
    x=enrich_trails(g,[path])[0]
    assert x['steps'][1]['gap_seconds']==300 and x['steps'][1]['amount_ratio_to_previous']==.6
    j=x['junctions'][0];assert j['possible_split'] and j['possible_aggregation']
    assert j['incoming_total']==150 and j['outgoing_total']==110
    assert {r['tx_id'] for r in j['outgoing_context']}=={'3','4'}
    path[1]['timestamp']=path[0]['timestamp']
    with pytest.raises(ValueError): enrich_trails(g,[path])

def test_atomic_case_write_preserves_original_on_replace_failure(tmp_path,monkeypatch):
    p=tmp_path/'cases.json'; save_case(p,'a',{'status':'open','notes':'first'})
    def fail(*args): raise OSError('injected failure')
    monkeypatch.setattr('backend.case_store.os.replace',fail)
    with pytest.raises(OSError): save_case(p,'a',{'status':'closed','notes':'second'})
    assert read_cases(p)['a']['notes']=='first'
    assert len(list(tmp_path.glob('.case-*.tmp')))==0

def test_stress_predictions_match_report():
    from backend.train_hybrid import metrics
    d=ROOT/'results/stress_seed_2027'; scores=pd.read_csv(d/'scores.csv'); labels=pd.read_csv(d/'data/accounts.csv',usecols=['account_id','is_mule'])
    merged=scores.merge(labels,on='account_id',validate='one_to_one')
    report=json.loads((d/'report.json').read_text())
    assert metrics(merged.is_mule,merged.alert)==report['confusion_and_metrics']
import os
import socket
import subprocess
import sys
import time
import httpx


def test_case_persists_after_backend_restart(tmp_path):
    env=os.environ.copy();env['MULETRACE_CASE_STORE']=str(tmp_path/'cases.json');env['PYTHONDONTWRITEBYTECODE']='1';env['OMP_NUM_THREADS']='1'
    def free_port():
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            return sock.getsockname()[1]
    def start():
        port=free_port()
        url=f'http://127.0.0.1:{port}'
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if proc.poll() is not None: raise RuntimeError('Backend exited before readiness')
            try:
                if httpx.get(url+'/openapi.json',timeout=1).status_code==200: return proc, url
            except httpx.HTTPError: pass
            time.sleep(.2)
        proc.terminate(); proc.wait(timeout=10); raise RuntimeError('Backend readiness timeout')
    first, url1=start()
    try:
        response=httpx.post(url1+'/api/case/ACC-0931/disposition',json={'status':'reviewing','notes':'restart verification'},timeout=60)
        assert response.status_code==200
    finally:
        first.terminate();first.wait(timeout=10)
    second, url2=start()
    try:
        response=httpx.get(url2+'/api/account/ACC-0931/explain',timeout=60)
        assert response.status_code==200
        assert response.json()['disposition']['notes']=='restart verification'
    finally:
        second.terminate();second.wait(timeout=10)

def test_frozen_artifacts_and_paysim_remain_unchanged():
    from backend.verify_integrity import verify
    assert verify()['status']=='matched'

def test_case_store_keeps_threaded_history(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    p=tmp_path/'concurrent.json'
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: save_case(p,'acct',{'status':'open','notes':str(i)}),range(20)))
    assert len(read_cases(p)['acct']['history'])==20
