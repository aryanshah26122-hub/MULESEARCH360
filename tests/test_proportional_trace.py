import pandas as pd
import pytest
from backend.proportional_trace import proportional


def test_mixed_splits_merge_and_conservation():
    t=pd.DataFrame([{'tx_id':i,'src_account':a,'dst_account':b,'amount':v,'timestamp':d} for i,a,b,v,d in [
        ('root','A','B',100,'2026-01-01 00:00:00'),('one','B','C',100,'2026-01-01 01:00:00'),
        ('two','B','D',100,'2026-01-01 02:00:00'),('three','C','D',50,'2026-01-01 03:00:00'),
        ('four','D','E',125,'2026-01-01 04:00:00')]])
    t['status']='SETTLED'
    r=proportional(t,{'A':100,'B':100,'C':0,'D':0,'E':0},'root')
    assert r['available'] and r['conservation_ok'] and r['conservation_total']==pytest.approx(100)
    assert sum(x['estimated_amount'] for x in r['edges'] if x['tx_id']=='one')==pytest.approx(50)
    assert sum(x['estimated_amount'] for x in r['edges'] if x['tx_id']=='two')==pytest.approx(50)
    assert sum(x['estimated_amount'] for x in r['edges'] if x['tx_id']=='four')==pytest.approx(62.5)


def test_missing_balances_and_tied_chain_unavailable():
    t=pd.DataFrame([{'tx_id':'root','src_account':'A','dst_account':'B','amount':10,'timestamp':'2026-01-01 00:00:00'}, {'tx_id':'x','src_account':'B','dst_account':'C','amount':10,'timestamp':'2026-01-01 01:00:00'}, {'tx_id':'y','src_account':'C','dst_account':'D','amount':10,'timestamp':'2026-01-01 01:00:00'}])
    t['status']='SETTLED'
    assert not proportional(t,{},'root')['available']
    r=proportional(t,{'A':10,'B':0,'C':0,'D':0},'root');assert not r['available'] and 'Same-time' in r['reason']


def test_reversal_type_not_silently_assumed_transfer():
    t=pd.DataFrame([{'tx_id':'root','src_account':'A','dst_account':'B','amount':10,'timestamp':'2026-01-01 00:00:00','tx_type':'REVERSAL'}])
    t['status']='SETTLED'
    result=proportional(t,{'A':10,'B':0},'root')
    assert not result['available'] and 'reversal' in result['reason']


def test_nonfinite_opening_balance_is_unavailable():
    t=pd.DataFrame([{'tx_id':'root','src_account':'A','dst_account':'B','amount':10,'timestamp':'2026-01-01 00:00:00'}])
    t['status']='SETTLED'
    result=proportional(t,{'A':float('nan'),'B':0},'root')
    assert not result['available'] and 'opening' in result['reason']
