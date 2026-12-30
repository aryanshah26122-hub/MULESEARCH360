from backend.review_leads import summarize


def test_role_hypotheses_use_unique_evidence_and_account_balances():
    def e(i,a,b,t): return {'tx_id':i,'source':a,'target':b,'timestamp':t,'amount':10}
    root=e('r','A','B','2026-01-01 00:00:00'); x=e('x','C','B','2026-01-01 00:01:00'); y=e('y','B','D','2026-01-01 00:02:00'); z=e('z','B','E','2026-01-01 00:03:00')
    section=lambda values:{'events':values,'search_truncated':False,'result_truncated':False,'depth_limited':False}
    chronology={'reported_transaction':root,'backward':section([x]),'forward':section([y,z,y])}
    mixing={'available':True,'starting_amount':10,'accounts':[{'account_id':'B','estimated_remaining':4},{'account_id':'D','estimated_remaining':6}],'limits':{'search_truncated':False}}
    r=summarize(chronology,mixing,{'B':{'recurring_cadence_score':0.4}}); b=next(v for v in r['leads'] if v['account_id']=='B')
    assert {a['role'] for a in b['roles']}=={'possible collector','possible distributor','possible rapid pass-through'}
    assert all(len(x['evidence_transaction_ids'])==len(set(x['evidence_transaction_ids'])) for x in b['roles'])
    assert sum(x['estimated_remaining'] or 0 for x in r['leads'])==10 and b['mitigating_context']
    assert 'not a risk probability' in r['note']
