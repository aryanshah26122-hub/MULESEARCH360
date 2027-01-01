import pandas as pd
from backend.complaint_trace import trace
from backend.taint_accounting import proportional_accounting
from backend.seed_selection import default_seed


def row(tid, src, dst, amount, minute, status='SETTLED', **kw):
    return dict(tx_id=tid,src_account=src,dst_account=dst,amount=amount,
                timestamp=f'2026-01-01T10:{minute:02d}:00Z',status=status,**kw)


def test_fifo_and_mixing_share_eligible_ledger_but_not_allocations():
    rows = [row('root','A','B',100,0),row('out','B','C',100,1),
            row('failed','B','D',100,2,status='FAILED')]
    df = pd.DataFrame(rows)
    openings = {'A':100,'B':100,'C':0,'D':0}
    fifo = trace(df,'root',openings=openings)
    mix = proportional_accounting(df,openings,'root')
    assert fifo['available'] and mix['available']
    assert fifo['edges'] == []
    assert mix['edges'][0]['estimated_amount'] == 50
    assert all(e['tx_id'] != 'failed' for e in fifo['edges']+mix['edges'])
    assert fifo['conservation_ok'] and mix['conservation_ok']


def test_fifo_missing_openings_and_shortfalls_are_qualified():
    df = pd.DataFrame([row('a','A','B',10,0),row('b','B','C',20,1)])
    result = trace(df,'a',openings={'A':10,'B':0})
    assert result['available'] and result['confidence']=='low'
    assert result['warnings'][0]['kind']=='missing_opening_balance'
    assert result['shortfalls'][0]['tx_id']=='b'
    assert result['conservation_ok']


def test_statusless_and_unknown_status_are_rejected_by_both_methods():
    df = pd.DataFrame([row('a','A','B',10,0)]).drop(columns=['status'])
    assert not trace(df,'a')['available']
    assert not proportional_accounting(df,{'A':10,'B':0},'a')['available']
    df['status']='UNRECOGNISED'
    assert 'Unsupported' in trace(df,'a')['reason']
    assert 'Unsupported' in proportional_accounting(df,{'A':10,'B':0},'a')['reason']


def test_fifo_full_reversal_respects_cutoff():
    rows = [row('a','A','B',10,0),row('b','B','C',10,1),
            row('rev','C','B',10,2,tx_type='REVERSAL',original_tx_id='b',
                observed_at='2026-01-01T10:03:00Z')]
    df = pd.DataFrame(rows)
    openings={'A':10,'B':0,'C':0}
    before=trace(df,'a',openings=openings,cutoff='2026-01-01T10:02:30Z')
    after=trace(df,'a',openings=openings,cutoff='2026-01-01T10:04:00Z')
    assert [e['tx_id'] for e in before['edges']]==['b']
    assert after['edges']==[] and after['conservation_ok']


def test_default_seed_uses_earliest_eligible_incoming_hit_evidence():
    rules=[{'rule_id':'R3','hit':True,'evidence_tx_ids':['late','early','failed']},
           {'rule_id':'R1','hit':False,'evidence_tx_ids':['other']}]
    tx=[row('late','S','A',10,5),row('early','S','A',7,1),
        row('failed','S','A',9,0,status='FAILED'),row('other','S','A',8,0)]
    chosen=default_seed('A',rules,tx,ledger_complete=True)
    assert chosen['available'] and chosen['tx_id']=='early' and chosen['assumed']
    assert chosen['rule_ids']==['R3']
    assert not default_seed('OTHER',rules,tx,ledger_complete=True)['available']


def test_case_seed_and_export_observed_evidence_consistency():
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from io import BytesIO
    from backend.app import app
    with TestClient(app) as client:
        case = client.get('/api/account/ACC-0251/explain').json()
        exported = client.get('/api/export/ACC-0251/json').json()
        assert case['default_seed'] == exported['default_seed']
        seed = case['default_seed']
        if seed['available']:
            ids = {tid for rule in case['rule_assessment']['rules'] if rule['hit'] is True
                   for tid in rule['evidence_tx_ids']}
            assert seed['tx_id'] in ids and seed['target'] == 'ACC-0251' and seed['assumed']
        graph = client.get('/api/export/ACC-0251/graph.json').json()
        assert 'observed records' in graph['note']
        pdf = PdfReader(BytesIO(client.get('/api/export/ACC-0251/pdf').content))
        text = ' '.join(page.extract_text() for page in pdf.pages)
        assert 'default investigation seed' in text.lower()
        assert 'Warnings:' in text


def test_partial_and_overlapping_seeds_are_explicitly_unsupported():
    rows=[row('a','A','B',10,0),row('b','B','C',10,1)]
    df=pd.DataFrame(rows)
    partial=proportional_accounting(df,{'A':10,'B':0,'C':0},[{'tx_id':'a','amount':5}])
    assert not partial['available'] and 'Partial' in partial['reason']
    overlap=proportional_accounting(df,{'A':10,'B':0,'C':0},['a','b'])
    assert not overlap['available'] and overlap['affected_seed_ids']==['a','b']
    assert [x['tx_id'] for x in overlap['seed_transactions']]==['a','b']


def test_fifo_qualifies_equal_time_omission():
    rows=[row('a','A','B',10,0),row('same','X','Y',3,0)]
    result=trace(pd.DataFrame(rows),'a',openings={'A':10,'B':0,'X':3,'Y':0})
    assert result['confidence']=='low'
    assert any(w['kind']=='same_time_ordering' for w in result['warnings'])


def test_seed_ties_and_no_qualifying_evidence():
    rules=[{'rule_id':'R3','hit':True,'evidence_tx_ids':['z','a']}]
    transactions=[row('z','S','A',5,1),row('a','S','A',6,1)]
    assert default_seed('A',rules,transactions,ledger_complete=True)['tx_id']=='a'
    assert not default_seed('A',[{'rule_id':'R3','hit':False,'evidence_tx_ids':['a']}],transactions,ledger_complete=True)['available']


def test_graph_retains_failed_observation_but_accounting_excludes_it(tmp_path):
    from backend.graph_intelligence import build_graph
    rows=[row('root','A','B',10,0),row('failed','B','C',10,1,status='FAILED')]
    pd.DataFrame({'account_id':['A','B','C']}).to_csv(tmp_path/'accounts.csv',index=False)
    pd.DataFrame(rows).to_csv(tmp_path/'transfers.csv',index=False)
    pd.DataFrame(columns=['account_id','device_id','first_seen']).to_csv(tmp_path/'devices.csv',index=False)
    pd.DataFrame(columns=['account_id','beneficiary_id','linked_at']).to_csv(tmp_path/'beneficiaries.csv',index=False)
    graph=build_graph(tmp_path)
    assert graph.has_edge('B','C','failed')
    assert graph['B']['C']['failed']['status']=='FAILED'
    result=trace(pd.DataFrame(rows),'root',openings={'A':10,'B':0,'C':0})
    assert all(edge['tx_id']!='failed' for edge in result['edges'])


def test_complaint_warnings_reach_case_exports():
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from io import BytesIO
    from backend.app import app
    with TestClient(app) as client:
        root=client.get('/api/transaction/TX-0000105').json()
        account=root['dst_account']
        fifo=client.get('/api/transaction/TX-0000105/trace').json()
        exported=client.get(f'/api/export/{account}/json',
                            params={'transaction_id':'TX-0000105'}).json()
        warning=exported['complaint_context']['accounting_warning']
        assert all(item['message'] in warning for item in fifo['warnings'])
        pdf=client.get(f'/api/export/{account}/pdf',params={'transaction_id':'TX-0000105'})
        text=' '.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert 'FIFO accounting warnings:' in text
        assert 'no status or reversal fields' in text


def test_default_seed_excludes_reversal_even_when_reversal_is_not_rule_evidence():
    rows=[row('credit','S','A',10,0),
          row('rev','A','S',10,1,tx_type='REVERSAL',original_tx_id='credit',
              observed_at='2026-01-01T10:02:00Z')]
    rules=[{'rule_id':'R3','hit':True,'evidence_tx_ids':['credit']}]
    before=default_seed('A',rules,rows,cutoff='2026-01-01T10:01:30Z',ledger_complete=True)
    after=default_seed('A',rules,rows,cutoff='2026-01-01T10:03:00Z',ledger_complete=True)
    assert before['available'] and before['tx_id']=='credit'
    assert not after['available']


def test_default_seed_requires_complete_ledger_and_valid_amount():
    rules=[{'rule_id':'R3','hit':True,'evidence_tx_ids':['a']}]
    rows=[row('a','S','A',10,0)]
    assert not default_seed('A',rules,rows)['available']
    rows[0]['amount']=-1
    assert not default_seed('A',rules,rows,ledger_complete=True)['available']


def test_overlap_is_rejected_even_when_allocated_share_rounds_to_zero():
    rows=[row('a','A','B',0.01,0),row('clean','C','B',99.99,1),row('b','B','D',0.01,2)]
    result=proportional_accounting(pd.DataFrame(rows),{'A':0.01,'B':0,'C':99.99,'D':0},['a','b'])
    assert not result['available'] and result['affected_seed_ids']==['a','b']


def test_later_seed_after_hop_boundary_is_qualified_as_possible_overlap():
    rows=[row('a','A','B',10,0),row('hop','B','C',10,1),row('b','C','D',10,2)]
    result=proportional_accounting(pd.DataFrame(rows),{'A':10,'B':0,'C':0,'D':0},['a','b'],max_hops=2)
    assert not result['available'] and result['affected_seed_ids']==['a','b']
    assert 'hop boundary' in result['reason']


def test_reversal_cannot_reference_failed_transfer():
    rows=[row('seed','A','B',10,0),
          row('failed','B','C',10,1,status='FAILED'),
          row('rev','C','B',10,2,tx_type='REVERSAL',original_tx_id='failed')]
    result=proportional_accounting(pd.DataFrame(rows),{'A':10,'B':0,'C':0},'seed')
    assert not result['available'] and 'failed' in result['reason']


def test_full_reversal_with_intervening_transfer_is_unsupported():
    rows=[row('a','A','B',100,0),row('b','B','C',50,1),
          row('intervening','C','D',20,2),
          row('rev','C','B',50,3,tx_type='REVERSAL',original_tx_id='b',
              observed_at='2026-01-01T10:04:00Z')]
    df=pd.DataFrame(rows)
    openings={'A':100,'B':0,'C':50,'D':0}
    before=proportional_accounting(df,openings,'a',cutoff='2026-01-01T10:03:30Z')
    after=proportional_accounting(df,openings,'a',cutoff='2026-01-01T10:05:00Z')
    fifo=trace(df,'a',openings=openings,cutoff='2026-01-01T10:05:00Z')
    assert before['available']
    assert not after['available'] and 'intervening' in after['reason']
    assert not fifo['available'] and 'intervening' in fifo['reason']
    assert after['seed_transactions'][0]['tx_id']=='a'


def test_fifo_and_mixing_disclose_same_time_seed_uncertainty():
    rows=[row('other','C','B',100,0),row('root','A','B',10,0)]
    df=pd.DataFrame(rows)
    openings={'A':10,'B':0,'C':100}
    fifo=trace(df,'root',openings=openings)
    mix=proportional_accounting(df,openings,'root')
    for result in (fifo,mix):
        assert result['confidence']=='low'
        assert any(w['kind']=='same_time_ordering' for w in result['warnings'])
