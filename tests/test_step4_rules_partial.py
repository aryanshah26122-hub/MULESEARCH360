import pandas as pd
import pytest

from backend.rule_engine import RuleEngine
from backend.rule_inputs import load_config, explicit_status_transfers


def row(tx, source, target, amount, time, status='SETTLED'):
    return dict(tx_id=tx, src_account=source, dst_account=target, amount=amount, timestamp=time, status=status)


def test_merchant_does_not_become_high_from_normal_rule():
    rows = [row(f'i{i}', f'S{i}', 'M', 500, f'2026-12-02T{9+(i*480//19)//60:02d}:{(i*480//19)%60:02d}:00Z') for i in range(20)]
    rows.append(row('out', 'M', 'P', 9500, '2026-12-03T10:00:00Z'))
    engine = RuleEngine(pd.DataFrame(rows))
    rules = engine.evaluate('M')
    assert rules[0]['hit'] is True
    from backend.risk_tiers import classify
    assert not classify(0.001, rules, .95, .005930501683070532)['flagged']


def test_e9_strict_credit_forwarding_and_cutoff():
    rows = [row('T01','V1','A',30000,'2026-12-01T10:00:00Z'), row('T02','V1','B',20000,'2026-12-01T10:02:00Z'),
            row('T03','A','C',25000,'2026-12-01T10:10:00Z'), row('T04','B','D',17000,'2026-12-01T10:12:00Z'),
            row('T05','C','E',21000,'2026-12-01T10:20:00Z'), row('T06','D','E',15000,'2026-12-01T10:25:00Z')]
    rows += [row('T07','E','F',5000,'2026-12-01T09:00:00Z'), row('C01','X','Y',10000,'2026-12-01T11:00:00Z'), row('C02','Y','Z',9500,'2026-12-01T11:05:00Z'), row('C03','Z','X',9000,'2026-12-01T11:10:00Z'), row('N01','P','Q',8000,'2026-12-01T12:10:00Z'), row('N02','Q','R',8000,'2026-12-01T12:05:00Z'), row('N03','R','P',8000,'2026-12-01T12:00:00Z')]
    engine = RuleEngine(pd.DataFrame(rows))
    assert engine.evaluate('V1')[2]['hit'] is False
    for account in ('A','B','C','D'):
        result = engine.evaluate(account)[2]
        assert result['hit'] is True and len(result['evidence_tx_ids']) == 2
    assert engine.evaluate('A', '2026-12-01T10:05:00Z')[2]['hit'] is False


def test_rapid_outgoing_is_not_double_counted():
    rows = [row('a','S','X',150,'2026-01-01T10:00:00Z'), row('b','T','X',100,'2026-01-01T10:01:00Z'), row('c','X','U',100,'2026-01-01T10:02:00Z')]
    assert RuleEngine(pd.DataFrame(rows)).evaluate('X')[2]['hit'] is False


def test_structuring_boundaries_and_status_filter():
    rows = [row(str(i),'X','Y',amount,f'2026-01-01T0{i}:00:00Z') for i,amount in enumerate([90000,99900,90000,99900])]
    rows.append(row('failed','X','Y',95000,'2026-01-01T05:00:00Z', 'FAILED'))
    result = RuleEngine(pd.DataFrame(rows)).evaluate('X')[6]
    assert result['hit'] and result['evidence_tx_ids'] == ['0','1','2','3']
    assert 'synthetic' in result['warnings'][-1]
    assert len(explicit_status_transfers(pd.DataFrame(rows))) == 4


def test_missing_status_not_evaluable():
    frame = pd.DataFrame([row('a','S','X',1,'2026-01-01T00:00:00Z')]).drop(columns='status')
    assert all(r['hit'] is None and r['status'] == 'NOT_EVALUABLE' for r in RuleEngine(frame).evaluate('X', '2026-01-02T00:00:00Z'))


def test_approved_threshold_full_precision():
    assert load_config()['candidate_threshold'] == 0.005930501683070532


def test_cycle_candidate_middle_and_incorrect_order():
    rows = [row('C01','X','Y',100,'2026-12-01T11:00:00Z'), row('C02','Y','Z',95,'2026-12-01T11:05:00Z'), row('C03','Z','X',90,'2026-12-01T11:10:00Z'),
            row('N01','P','Q',80,'2026-12-01T12:10:00Z'), row('N02','Q','R',80,'2026-12-01T12:05:00Z'), row('N03','R','P',80,'2026-12-01T12:00:00Z')]
    engine = RuleEngine(pd.DataFrame(rows))
    y = engine.evaluate('Y')[3]
    assert y['hit'] and y['evidence_tx_ids'] == ['C01','C02','C03']
    assert engine.evaluate('Q')[3]['hit'] is False


def test_layer_chain_flags_intermediate_only():
    rows = [row('a','V','A',100,'2026-01-01T10:00:00Z'), row('b','A','B',70,'2026-01-01T11:00:00Z'), row('c','B','E',50,'2026-01-01T12:00:00Z')]
    engine = RuleEngine(pd.DataFrame(rows))
    assert engine.evaluate('A')[4]['hit'] is True
    assert engine.evaluate('B')[4]['hit'] is True
    assert engine.evaluate('V')[4]['hit'] is False
    assert engine.evaluate('E')[4]['hit'] is False


def test_shared_device_requires_independent_corroboration():
    rows = [row(str(i),'X',f'R{i}',10,f'2026-01-01T0{i}:00:00Z') for i in range(5)]
    devices = pd.DataFrame([{'device_id':'DEV','account_id':x,'first_seen':'2025-12-30T00:00:00Z'} for x in ('X','A','B')])
    engine = RuleEngine(pd.DataFrame(rows), devices=devices)
    assert engine.evaluate('X')[5]['hit'] is True
    assert engine.evaluate('A')[5]['hit'] is not True  # R8 has no supplied baseline


def test_dormant_activation_requires_full_observed_baseline_and_cutoff():
    rows = [row('base','S','X',300,'2026-01-07T00:00:00Z'), row('last','X','T',1,'2026-02-05T00:00:00Z'),
            row('activation','S','X',60,'2026-03-10T00:00:00Z'), row('future','S','X',900,'2026-03-11T12:00:00Z')]
    accounts = pd.DataFrame([{'account_id':'X','created_at':'2025-01-01'}])
    engine = RuleEngine(pd.DataFrame(rows), accounts=accounts, observation_start='2025-12-01')
    assert engine.evaluate('X', '2026-03-10T12:00:00Z')[7]['hit'] is None
    result = engine.evaluate('X', '2026-03-11T00:00:00Z')[7]
    assert result['hit'] is True and result['evidence_tx_ids'] == ['activation']
    assert RuleEngine(pd.DataFrame(rows), accounts=accounts, observation_start='2026-02-01').evaluate('X', '2026-03-11T00:00:00Z')[7]['hit'] is None


def test_bounded_search_reports_unknown_not_absence():
    rows = [row('a','A','B',10,'2026-01-01T00:00:00Z'),row('b','B','C',10,'2026-01-01T00:01:00Z'),row('c','C','A',10,'2026-01-01T00:02:00Z')]
    engine = RuleEngine(pd.DataFrame(rows))
    engine.config['r4_max_examined_per_anchor'] = 1
    result = engine.evaluate('A')[3]
    assert result['hit'] is None and result['search_truncated']


def test_r1_and_r2_exact_boundaries():
    rows = [row(str(i),f'S{i}','X',100,f'2026-01-01T0{i}:00:00Z') for i in range(5)]
    rows += [row(f'o{i}','X',f'R{i}',60,f'2026-01-01T05:0{i}:00Z') for i in range(5)]
    results = RuleEngine(pd.DataFrame(rows)).evaluate('X')
    assert results[0]['hit'] and results[1]['hit']
    assert set(results[0]['evidence_tx_ids']) == {str(i) for i in range(5)} | {f'o{i}' for i in range(5)}


def test_r8_zero_baseline_is_not_evaluable():
    rows = [row('last','X','Y',1,'2026-02-05T00:00:00Z'), row('activation','S','X',100,'2026-03-10T00:00:00Z')]
    accounts = pd.DataFrame([{'account_id':'X','created_at':'2025-01-01'}])
    result = RuleEngine(pd.DataFrame(rows),accounts=accounts,observation_start='2025-01-01').evaluate('X','2026-03-11T00:00:00Z')[7]
    assert result['hit'] is None and any('zero' in w for w in result['warnings'])


def test_v2_fingerprint_mismatch_refuses_compatibility(monkeypatch):
    import backend.rule_inputs as inputs
    real_digest = inputs.digest
    monkeypatch.setattr(inputs, 'digest', lambda path: 'wrong' if path.name == 'transfers.csv' else real_digest(path))
    with pytest.raises(ValueError, match='fingerprint mismatch'):
        inputs.load_verified_v2()


def test_six_account_cycle_and_exact_horizon():
    rows = [row(str(i),chr(65+i),chr(66+i) if i<5 else 'A',10,f'2026-01-{1+i//24:02d}T{i%24:02d}:00:00Z') for i in range(6)]
    result = RuleEngine(pd.DataFrame(rows)).evaluate('C')[3]
    assert result['hit'] and len(result['evidence_tx_ids']) == 6


def test_structuring_below_minimum_does_not_hit():
    rows = [row(str(i),'X','Y',89999.99,f'2026-01-01T0{i}:00:00Z') for i in range(4)]
    assert RuleEngine(pd.DataFrame(rows)).evaluate('X')[6]['hit'] is False


def test_missing_individual_status_does_not_produce_a_confirmed_negative():
    rows = [row('known','S','X',10,'2026-01-01T00:00:00Z'), row('unknown','X','Y',10,'2026-01-01T01:00:00Z',None)]
    results = RuleEngine(pd.DataFrame(rows)).evaluate('X')
    assert all(r['hit'] is not False for r in results)
    assert any('statuses are missing' in ' '.join(r['warnings']) for r in results)


def test_original_fixture_transaction_identifier_column_is_supported():
    rows = [row('T01','V1','A',30000,'2026-12-01T10:00:00Z'), row('T03','A','C',25000,'2026-12-01T10:10:00Z')]
    original_schema = pd.DataFrame(rows).rename(columns={'tx_id':'txn_id'})
    result = RuleEngine(original_schema).evaluate('A')[2]
    assert result['hit'] and result['evidence_tx_ids'] == ['T01','T03']
