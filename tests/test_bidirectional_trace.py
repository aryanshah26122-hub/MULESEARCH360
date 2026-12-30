import pandas as pd
import pytest
from backend.bidirectional_trace import bidirectional


def tx():
    return pd.DataFrame([{'tx_id':i,'src_account':a,'dst_account':b,'timestamp':t,'amount':v} for i,a,b,t,v in [
        ('a','P','A','2026-01-01 00:00:00',10),('b','Q','P','2025-12-31 23:00:00',10),
        ('root','A','B','2026-01-01 01:00:00',10),('c','B','C','2026-01-01 02:00:00',7),
        ('same','C','D','2026-01-01 02:00:00',7),('d','C','D','2026-01-01 03:00:00',7),
        ('cycle','D','A','2026-01-01 04:00:00',7),('late','B','E','2026-01-05 00:00:00',1)]])


def test_bidirectional_strict_time_and_evidence():
    result=bidirectional(tx(),'root')
    assert [x['tx_id'] for x in result['backward']['events']]==['b','a']
    assert [x['tx_id'] for x in result['forward']['events']]==['c','d']
    assert all(x['direction']=='forward' and x['amount']==7 for x in result['forward']['events'])
    assert not result['forward']['search_truncated']


def test_bidirectional_bounds_and_unknown():
    assert bidirectional(tx(),'root',max_hops=1)['forward']['depth_limited']
    assert bidirectional(tx(),'root',max_examined=1)['forward']['search_truncated']
    assert bidirectional(tx(),'root',max_results=1)['backward']['result_truncated']
    with pytest.raises(KeyError): bidirectional(tx(),'missing')
