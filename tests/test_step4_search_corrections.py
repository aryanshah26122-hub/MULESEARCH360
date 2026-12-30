import random
from datetime import datetime, timedelta
import pandas as pd
from backend.rule_engine import RuleEngine
from backend.rule_temporal import AccountCycleSearch


def edge(tx, a, b, minute, amount=100):
    return {'tx_id':str(tx), 'src_account':a, 'dst_account':b, 'amount':amount,
            'timestamp':datetime(2026,1,1)+timedelta(minutes=minute), 'paise':int(amount*100)}


def brute_cycles(edges, account, cutoff):
    results=[]
    def visit(root, node, path, seen):
        for e in edges:
            if e['src_account'] != node or e['timestamp'] > cutoff or e['timestamp'] <= path[-1]['timestamp']:
                continue
            if e['timestamp']-path[0]['timestamp'] > timedelta(hours=72):
                continue
            n=len(path)+1
            if e['dst_account']==root:
                if 3<=n<=6 and account in seen: results.append(path+[e])
            elif n<6 and e['dst_account'] not in seen:
                visit(root,e['dst_account'],path+[e],seen|{e['dst_account']})
    for e in edges:
        if e['timestamp'] <= cutoff and e['src_account'] != e['dst_account']:
            visit(e['src_account'],e['dst_account'],[e],{e['src_account'],e['dst_account']})
    return results


def test_cycles_match_exhaustive_small_graphs():
    for seed in range(25):
        rng=random.Random(seed)
        edges=[edge(i,*rng.sample('ABCDE',2),rng.randrange(9)) for i in range(20)]
        cutoff=datetime(2026,1,1)+timedelta(minutes=8)
        index=AccountCycleSearch(edges)
        for account in 'ABCDE':
            expected=bool(brute_cycles(edges,account,cutoff))
            result=index.find(account,cutoff,100000)
            assert result['complete'] and bool(result['cycle'])==expected, (seed,account)
            if result['cycle']:
                p=result['cycle']
                assert all(p[i]['timestamp'] < p[i+1]['timestamp'] for i in range(len(p)-1))
                assert p[-1]['dst_account']==p[0]['src_account']
                assert account in [e['src_account'] for e in p]


def test_cycle_boundary_noise_and_overlap():
    edges=[edge('a','A','B',0),edge('b','B','C',1),edge('c','C','D',2),edge('d','D','E',3),edge('e','E','F',4),edge('f','F','A',4320)]
    edges += [edge('noise'+str(i),'A','N'+str(i),i+5) for i in range(60)]
    edges += [edge('g','B','G',2),edge('h','G','A',3)]
    cutoff=datetime(2026,1,5)
    index=AccountCycleSearch(edges)
    result=index.find('E',cutoff,100000)
    assert [e['tx_id'] for e in result['cycle']]==['a','b','c','d','e','f']
    assert index.find('F',cutoff,100000)['cache_hit']
    assert index.find('A',datetime(2026,1,1,0,2),100000)['cycle'] is None
    assert index.find('G',cutoff,100000)['cycle'] is not None


def records(edges):
    return pd.DataFrame([{**e,'status':'SETTLED'} for e in edges])


def test_layer_exact_ratio_time_order_and_attribution():
    rows=[edge('i','V','A',0,100),edge('o','A','B',360,60),edge('p','B','Z',720,36)]
    e=RuleEngine(records(rows))
    assert e.evaluate('A')[4]['hit'] is True
    assert e.evaluate('B')[4]['hit'] is True
    assert e.evaluate('V')[4]['hit'] is False
    assert e.evaluate('Z')[4]['hit'] is False
    assert e.evaluate('B', '2026-01-01T11:59:00Z')[4]['hit'] is False
    rows[1]['amount']=59.99; rows[1]['paise']=5999
    assert RuleEngine(records(rows)).evaluate('A')[4]['hit'] is False
    rows[1]['amount']=60;rows[1]['paise']=6000;rows[1]['timestamp']+=timedelta(minutes=1)
    assert RuleEngine(records(rows)).evaluate('A')[4]['hit'] is False


def test_layer_cannot_count_same_outgoing_twice():
    rows=[edge('i1','S','A',0,100),edge('i2','T','A',1,100),edge('o','A','B',2,100),edge('p','B','Z',3,100)]
    e=RuleEngine(records(rows))
    allocation=e.layers._account('A',pd.Timestamp('2026-01-02',tz='UTC'))
    assert sum(value for allocations in allocation.values() for out,value in allocations if out['tx_id']=='o')==10000
    assert 'i2' not in allocation
    result=e.evaluate('A')[4]
    assert result['hit'] and 'i1' in result['evidence_tx_ids'] and 'i2' not in result['evidence_tx_ids']


def test_cycle_budget_exhaustion_is_not_negative():
    rows=[edge('a','A','B',0),edge('b','B','C',1),edge('c','C','A',2)]
    result=AccountCycleSearch(rows).find('A',datetime(2026,1,2),1)
    assert result['cycle'] is None and result['truncated'] and not result['complete']


def test_reverse_and_equal_time_do_not_form_temporal_cycles():
    reverse=[edge('a','P','Q',3),edge('b','Q','R',2),edge('c','R','P',1)]
    equal=[edge('d','X','Y',1),edge('e','Y','Z',1),edge('f','Z','X',2)]
    idx=AccountCycleSearch(reverse+equal)
    assert idx.find('P',datetime(2026,1,2))['cycle'] is None
    assert idx.find('Y',datetime(2026,1,2))['cycle'] is None


def test_verified_hit_survives_earlier_budget_exhaustion_and_cache():
    rows=[edge('a','A','B',0),edge('b','B','X',1),edge('c','X','Y',2),edge('d','Y','A',3),
          edge('e','A','C',4),edge('f','C','D',5),edge('g','D','A',6)]
    index=AccountCycleSearch(rows)
    result=index.find('A',datetime(2026,1,2),2)
    assert result['cycle'] and result['truncated'] and result['complete']
    cached=index.find('C',datetime(2026,1,2),2)
    assert cached['cycle'] and cached['truncated'] and cached['cache_hit']


def test_layer_equal_time_and_truncated_search():
    equal=[edge('a','V','A',0,100),edge('b','A','B',0,100),edge('c','B','Z',1,100)]
    assert RuleEngine(records(equal)).evaluate('A')[4]['hit'] is False
    rows=[edge('a','V','A',0,100),edge('b','A','B',1,50),edge('c','A','C',2,50),edge('d','C','Z',3,30)]
    engine=RuleEngine(records(rows)); engine.config['r5_max_examined_per_anchor']=1
    result=engine.evaluate('A')[4]
    assert result['hit'] is None and result['search_truncated']


def test_future_edges_do_not_change_past_search_results():
    cutoff=pd.Timestamp('2026-01-01T00:03:00Z')
    before=[edge('a','A','B',0),edge('b','B','C',1),edge('c','C','D',2)]
    future=[edge('d','D','A',60),edge('e','C','A',70),edge('f','D','Z',80)]
    def result(rows):
        engine=RuleEngine(records(rows));return [(r['status'],r['evidence_tx_ids']) for r in engine._network_rules('B',cutoff)]
    assert result(before)==result(before+future)


def test_allocation_details_and_unresolved_critical_tier():
    from backend.risk_tiers import classify
    rows=[edge('a','V','A',0,100),edge('b','A','B',1,60),edge('c','B','Z',2,36)]
    result=RuleEngine(records(rows)).evaluate('A')[4]
    assert result['allocation_evidence']==[{'credit_tx_id':'a','outgoing_tx_id':'b','allocated_paise':6000},{'credit_tx_id':'b','outgoing_tx_id':'c','allocated_paise':3600}]
    tier=classify(.001,[{'rule_id':'R4','severity':'critical','hit':None}],.95,.005930501683070532)
    assert tier['tier']=='Low' and tier['tier_provisional'] and tier['unresolved_critical_rules']==['R4']
    assert 'not conclusively low' in tier['note']


def brute_layers(rows):
    # Independent reference implementation for tiny fixtures only.
    pairs={}
    for account in set(e['src_account'] for e in rows)|set(e['dst_account'] for e in rows):
        credits=[]
        events=sorted([(e['timestamp'],0,e['tx_id'],e) for e in rows if e['src_account']==account]+[(e['timestamp'],1,e['tx_id'],e) for e in rows if e['dst_account']==account])
        for when,kind,_,event in events:
            if kind:
                credits.append([event,event['paise']])
            else:
                remaining=event['paise']
                for credit in credits:
                    if credit[1]<=0 or not (credit[0]['timestamp']<when<=credit[0]['timestamp']+timedelta(hours=6)):
                        continue
                    used=min(credit[1],remaining)
                    if used:
                        pairs.setdefault(credit[0]['tx_id'],[]).append((event,used))
                        credit[1]-=used;remaining-=used
                    if not remaining: break
    participants=set()
    for first in rows:
        first_pairs=pairs.get(first['tx_id'],[])
        if sum(n for _,n in first_pairs)*5 < first['paise']*3: continue
        for second,_ in first_pairs:
            if second['dst_account'] in (first['src_account'],first['dst_account']): continue
            next_pairs=pairs.get(second['tx_id'],[])
            if sum(n for _,n in next_pairs)*5 < second['paise']*3: continue
            if any(tx['dst_account'] not in (first['src_account'],first['dst_account'],second['dst_account']) for tx,_ in next_pairs):
                participants.update((first['dst_account'],second['dst_account']))
    return participants


def test_layers_match_exhaustive_tiny_fifo_reference():
    for seed in range(30):
        rng=random.Random(seed)
        rows=[edge(str(i),*rng.sample('ABCDE',2),rng.randrange(12),rng.choice([40,60,100])) for i in range(16)]
        expected=brute_layers(rows)
        engine=RuleEngine(records(rows))
        for account in 'ABCDE':
            result=engine.layers.find(account,engine.default_cutoff,100000)
            assert result['complete'] and bool(result['evidence'])==(account in expected),(seed,account)


def test_future_missing_status_does_not_change_earlier_rules():
    rows=[edge('a','A','B',0),edge('b','B','C',1)]
    before=records(rows)
    future=records([edge('later','C','A',120)])
    future.loc[0,'status']=None
    cutoff='2026-01-01T00:10:00Z'
    a=RuleEngine(before).evaluate('B',cutoff)
    b=RuleEngine(pd.concat([before,future],ignore_index=True)).evaluate('B',cutoff)
    assert [(r['status'],r['evidence_tx_ids']) for r in a]==[(r['status'],r['evidence_tx_ids']) for r in b]


def test_dense_non_circular_neighbours_do_not_hide_a_valid_cycle():
    noise=[edge('n'+str(i),'A','N'+str(i),i%40) for i in range(600)]
    cycle=[edge('x','A','B',41),edge('y','B','C',42),edge('z','C','A',43)]
    index=AccountCycleSearch(noise+cycle)
    result=index.find('A',datetime(2026,1,2),2000)
    assert result['complete'] and not result['truncated']
    assert [e['tx_id'] for e in result['cycle']]==['x','y','z']
    assert AccountCycleSearch(noise).find('A',datetime(2026,1,2),2000)['cycle'] is None


def test_batch_api_exposes_unresolved_critical_accounts(monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from backend.risk_tiers import classify
    import backend.app as app_module
    mock_service=SimpleNamespace(scores=pd.DataFrame({'risk_score':[0.1]},index=['A']))
    monkeypatch.setattr(app_module,'service',lambda:mock_service)
    classification=classify(.001,[{'rule_id':'R4','hit':None,'severity':'critical'}],.95,.005930501683070532)
    monkeypatch.setattr(app_module,'rule_assessment',lambda s,a:{'model_score':0.1,'classification':classification})
    with TestClient(app_module.app) as client:
        response=client.get('/api/batch-candidates?limit=1')
    assert response.status_code==200
    assert response.json()['items']==[]
    assert response.json()['unresolved_critical_accounts']==[{'account_id':'A','rules':['R4']}]


def test_self_transfer_does_not_create_two_layer_intermediates():
    rows=[edge('a','V','A',0,100),edge('b','A','A',1,100),edge('c','A','Z',2,100)]
    assert RuleEngine(records(rows)).evaluate('A')[4]['hit'] is False
    rows2=[edge('self','A','A',0,100),edge('out','A','B',1,100),edge('last','B','Z',2,100)]
    assert RuleEngine(records(rows2)).evaluate('A')[4]['hit'] is False
