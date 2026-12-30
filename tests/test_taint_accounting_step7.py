import pandas as pd
import pytest

from backend.taint_accounting import proportional_accounting


def row(txid, src, dst, amount, time, **extra):
    return dict(tx_id=txid, src_account=src, dst_account=dst, amount=amount,
                timestamp='2026-12-01T'+time+':00Z', status='SETTLED', **extra)


def official_rows():
    return [
        row('T07','E','F',5000,'09:00'),
        row('T01','V1','A',30000,'10:00'),
        row('T02','V1','B',20000,'10:02'),
        row('T03','A','C',25000,'10:10'),
        row('T04','B','D',17000,'10:12'),
        row('T05','C','E',21000,'10:20'),
        row('T06','D','E',15000,'10:25'),
        row('C01','X','Y',10000,'11:00'),
        row('C02','Y','Z',9500,'11:05'),
        row('C03','Z','X',9000,'11:10'),
        row('N01','P','Q',8000,'12:10'),
        row('N02','Q','R',8000,'12:05'),
        row('N03','R','P',8000,'12:00'),
    ]


def openings():
    # Assumed only for this fixture. E starts at zero, making T07 a shortfall.
    return dict(V1=50000, A=0, B=0, C=0, D=0, E=0, F=0, X=10000, Y=0, Z=0, P=0, Q=0, R=8000)


def amounts(result):
    return {x['account_id']: x['estimated_remaining'] for x in result['accounts']}


def test_e5_e6_multiseed_and_shortfall():
    result = proportional_accounting(pd.DataFrame(official_rows()), openings(), ['T01','T02'])
    assert result['available']
    assert {a:amounts(result)[a] for a in ('A','B','C','D','E')} == {
        'A':5000, 'B':3000, 'C':4000, 'D':2000, 'E':36000}
    assert result['starting_amount'] == result['conservation_total'] == 50000
    assert result['conservation_ok'] and all(x['conservation_ok'] for x in result['source_attribution'].values())
    assert any(x['tx_id'] == 'T07' and x['amount'] == 5000 for x in result['shortfalls'])
    assert all(x['tx_id'] != 'T07' for x in result['edges'])


def test_e7_reversal_and_cutoff():
    rows = official_rows()
    rows[6]['status'] = 'REVERSED'
    rows[6]['reversal_effective_at'] = '2026-12-01T10:29:00Z'
    rows[6]['reversal_observed_at'] = '2026-12-01T10:30:00Z'
    frame = pd.DataFrame(rows)
    before = proportional_accounting(frame, openings(), ['T01','T02'], cutoff='2026-12-01T10:29:00Z')
    after = proportional_accounting(frame, openings(), ['T01','T02'], cutoff='2026-12-01T10:31:00Z')
    assert (amounts(before)['D'], amounts(before)['E']) == (2000, 36000)
    assert (amounts(after)['D'], amounts(after)['E']) == (17000, 21000)
    assert before['conservation_ok'] and after['conservation_ok']
    assert before['conservation_total'] == after['conservation_total'] == 50000


def test_duplicate_seed_and_overlapping_seed_rejected():
    frame = pd.DataFrame([row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01')])
    assert not proportional_accounting(frame, {'A':10,'B':0,'C':0}, ['a','a'])['available']
    result = proportional_accounting(frame, {'A':10,'B':0,'C':0}, ['a','b'])
    assert not result['available'] and 'overlap' in result['reason']


def test_partial_reversal_is_explicitly_unsupported():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01'),
            row('r','B','A',5,'10:02', tx_type='REVERSAL',
                original_tx_id='a', observed_at='2026-12-01T10:02:00Z')]
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a')
    assert not result['available'] and 'Partial' in result['reason']


def test_circular_flow_does_not_create_seed_value():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01'),
            row('c','C','B',10,'10:02')]
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a')
    assert result['available'] and result['conservation_total'] == 10
    assert result['source_attribution']['a']['cumulative_movement'] == 20


def test_unknown_status_not_assumed_complete():
    frame = pd.DataFrame([dict(tx_id='a',src_account='A',dst_account='B',amount=10,timestamp='2026-12-01T10:00:00Z')])
    assert 'status' in proportional_accounting(frame, {'A':10,'B':0}, 'a')['reason']


def test_full_reversal_event_is_cutoff_aware():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01'),
            row('r','C','B',10,'10:02', tx_type='REVERSAL',
                original_tx_id='b', observed_at='2026-12-01T10:03:00Z')]
    frame = pd.DataFrame(rows)
    before = proportional_accounting(frame, {'A':10,'B':0,'C':0}, 'a', cutoff='2026-12-01T10:02:30Z')
    after = proportional_accounting(frame, {'A':10,'B':0,'C':0}, 'a', cutoff='2026-12-01T10:04:00Z')
    assert amounts(before)['C'] == 10
    assert amounts(after)['B'] == 10
    assert before['conservation_ok'] and after['conservation_ok']
    assert before['ledger_conservation_ok'] and after['ledger_conservation_ok']
    assert after['reversals'][0]['original_tx_id'] == 'b'


def test_known_but_not_yet_effective_reversal_does_not_rewrite_future():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01'),
            row('r','C','B',10,'10:05', tx_type='REVERSAL',
                original_tx_id='b', observed_at='2026-12-01T10:02:00Z')]
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a',
                                     cutoff='2026-12-01T10:03:00Z')
    assert result['available'] and amounts(result)['C'] == 10 and result['reversals'] == []


def test_duplicate_full_reversals_are_rejected():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01'),
            row('r','C','B',10,'10:02', tx_type='REVERSAL',original_tx_id='b'),
            row('r2','C','B',10,'10:03', tx_type='REVERSAL',original_tx_id='b')]
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a')
    assert not result['available'] and 'Duplicate' in result['reason']


def test_missing_opening_and_shortfall_are_qualified():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',20,'10:01')]
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0}, 'a')
    assert result['available'] and result['status'] == 'qualified' and result['confidence'] == 'low'
    assert result['warnings'][0]['kind'] == 'missing_opening_balance'
    assert result['shortfalls'][0]['tx_id'] == 'b'
    assert result['conservation_ok'] and result['ledger_conservation_ok']


def test_future_missing_status_does_not_change_historical_result():
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01')]
    baseline = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a',
                                       cutoff='2026-12-01T10:02:00Z')
    rows.append(dict(tx_id='future',src_account='C',dst_account='D',amount=10,
                     timestamp='2026-12-01T11:00:00Z'))
    result = proportional_accounting(pd.DataFrame(rows), {'A':10,'B':0,'C':0}, 'a',
                                     cutoff='2026-12-01T10:02:00Z')
    assert result == baseline


def test_fifo_excludes_failed_transactions_and_rejects_partial_reversal():
    from backend.complaint_trace import trace
    rows = [row('a','A','B',10,'10:00'), row('b','B','C',10,'10:01')]
    rows[1]['status'] = 'FAILED'
    assert trace(pd.DataFrame(rows), 'a')['edges'] == []
    rows[1]['status'] = 'SETTLED'
    rows.append(row('r','C','B',5,'10:02',tx_type='REVERSAL',original_tx_id='b'))
    result = trace(pd.DataFrame(rows), 'a')
    assert not result['available'] and 'Partial' in result['reason']


def test_mixed_seed_balances_allocate_once_per_source():
    rows = official_rows()
    rows.append(row('T08','E','G',18000,'10:30'))
    balances = openings()
    balances['G'] = 0
    result = proportional_accounting(pd.DataFrame(rows), balances, ['T01','T02'])
    allocated = {edge['source_seed_id']: edge['estimated_amount']
                 for edge in result['edges'] if edge['tx_id'] == 'T08'}
    assert allocated == {'T01':10500, 'T02':7500}
    assert result['conservation_total'] == 50000
    assert result['source_attribution']['T01']['conservation_ok']
    assert result['source_attribution']['T02']['conservation_ok']
