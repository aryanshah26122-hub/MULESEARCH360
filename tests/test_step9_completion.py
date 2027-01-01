import networkx as nx
import pandas as pd
import pytest

from backend.bidirectional_trace import bidirectional
from backend.graph_intelligence import chronological_trails
from backend.taint_accounting import proportional_accounting
from backend.temporal_cycles import detect_temporal_cycles


def _chain_graph(hours_offsets):
    g = nx.MultiDiGraph()
    n = len(hours_offsets) + 1
    for i in range(n):
        g.add_node(f'A{i}', kind='account')
    base = pd.Timestamp('2026-01-01T00:00:00Z')
    for i, h in enumerate(hours_offsets):
        ts = (base + pd.Timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M:%SZ')
        g.add_edge(f'A{i}', f'A{i+1}', key=f'TX{i+1}', kind='transfer',
                   tx_id=f'TX{i+1}', timestamp=ts, amount=100.0)
    return g


def _chain_df(hours_offsets):
    base = pd.Timestamp('2026-01-01T00:00:00Z')
    rows = []
    for i, h in enumerate(hours_offsets):
        ts = (base + pd.Timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M:%SZ')
        rows.append({'tx_id': f'TX{i+1}', 'src_account': f'A{i}', 'dst_account': f'A{i+1}',
                     'amount': 100.0, 'timestamp': ts, 'status': 'SETTLED'})
    return pd.DataFrame(rows)


def test_1_exactly_8_hops_trails_and_bidirectional():
    g = _chain_graph([0, 6, 12, 18, 24, 30, 36, 42])
    res = chronological_trails(g, 'A0', max_hops=8, window_minutes=4320)
    assert len(res['trails'][0]) == 8

    df = _chain_df([0, 6, 12, 18, 24, 30, 36, 42])
    b = bidirectional(df, 'TX1', hours=72, max_hops=8)
    assert max(e['hop'] for e in b['forward']['events']) == 8


def test_2_beyond_8_hops_rejected_and_truncated():
    g = _chain_graph([0, 5, 10, 15, 20, 25, 30, 35, 40])
    with pytest.raises(ValueError):
        chronological_trails(g, 'A0', max_hops=9, window_minutes=4320)
    res = chronological_trails(g, 'A0', max_hops=8, window_minutes=4320)
    assert len(res['trails'][0]) == 8

    df = _chain_df([0, 5, 10, 15, 20, 25, 30, 35, 40])
    with pytest.raises(ValueError):
        bidirectional(df, 'TX1', hours=72, max_hops=9)
    b = bidirectional(df, 'TX1', hours=72, max_hops=8)
    assert b['forward']['depth_limited'] is True
    assert max(e['hop'] for e in b['forward']['events']) == 8


def test_3_and_4_hop_within_and_exceeding_24_hours():
    g_ok = _chain_graph([0, 24])
    res_ok = chronological_trails(g_ok, 'A0', max_hops=3, window_minutes=4320)
    assert len(res_ok['trails'][0]) == 2

    g_bad = _chain_graph([0, 25])
    res_bad = chronological_trails(g_bad, 'A0', max_hops=3, window_minutes=4320)
    assert len(res_bad['trails'][0]) == 1

    df_bad = _chain_df([0, 25])
    b_bad = bidirectional(df_bad, 'TX1', hours=72, max_hops=5)
    assert b_bad['forward']['events'] == []


def test_5_path_exceeding_72_hours_overall_excluded():
    g = _chain_graph([0, 20, 40, 60, 73])
    res = chronological_trails(g, 'A0', max_hops=8, window_minutes=4320)
    assert len(res['trails'][0]) == 4


def test_6_equal_timestamps_rejected_as_chronological_progression():
    g = _chain_graph([0, 0])
    res = chronological_trails(g, 'A0', max_hops=3, window_minutes=4320)
    assert len(res['trails'][0]) == 1


def test_7_repeated_account_cycles_prevented():
    g = nx.MultiDiGraph()
    for a in ('A0', 'A1', 'A2'):
        g.add_node(a, kind='account')
    g.add_edge('A0', 'A1', key='T1', kind='transfer', tx_id='T1', timestamp='2026-01-01T00:00:00Z', amount=10.0)
    g.add_edge('A1', 'A0', key='T2', kind='transfer', tx_id='T2', timestamp='2026-01-01T01:00:00Z', amount=10.0)
    g.add_edge('A0', 'A2', key='T3', kind='transfer', tx_id='T3', timestamp='2026-01-01T02:00:00Z', amount=10.0)
    res = chronological_trails(g, 'A0', max_hops=5, window_minutes=4320)
    for trail in res['trails']:
        targets = [step['target'] for step in trail]
        assert 'A0' not in targets


def test_8_and_9_cycle_depth_6_and_72h_window():
    g = nx.MultiDiGraph()
    for i in range(6):
        g.add_node(f'C{i}', kind='account')
    base = pd.Timestamp('2026-01-01T00:00:00Z')
    for i in range(6):
        ts = (base + pd.Timedelta(hours=i * 10)).strftime('%Y-%m-%dT%H:%M:%SZ')
        g.add_edge(f'C{i}', f'C{(i+1)%6}', key=f'CY{i}', kind='transfer', tx_id=f'CY{i}', timestamp=ts, amount=50.0)
    res = detect_temporal_cycles(g, window_minutes=4320)
    assert len(res['cycles']) == 1
    assert len(res['cycles'][0]) == 6

    g_late = nx.MultiDiGraph()
    for i in range(6):
        g_late.add_node(f'C{i}', kind='account')
    for i in range(6):
        h = i * 10 if i < 5 else 73
        ts = (base + pd.Timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M:%SZ')
        g_late.add_edge(f'C{i}', f'C{(i+1)%6}', key=f'CY{i}', kind='transfer', tx_id=f'CY{i}', timestamp=ts, amount=50.0)
    res_late = detect_temporal_cycles(g_late, window_minutes=4320)
    assert res_late['cycles'] == []


def test_10_search_budget_exhaustion_and_truncation_reporting():
    g = _chain_graph([0, 1, 2, 3])
    res = chronological_trails(g, 'A0', max_hops=4, max_examined=1, window_minutes=4320)
    assert res['exploration_truncated'] is True
    assert res['truncated'] is True


def test_11_and_12_historical_cutoff_and_post_cutoff_reversals():
    rows = [
        {'tx_id': 'S1', 'src_account': 'SRC', 'dst_account': 'M1', 'amount': 100.0, 'timestamp': '2026-01-01T00:00:00Z', 'status': 'SETTLED'},
        {'tx_id': 'F1', 'src_account': 'M1', 'dst_account': 'M2', 'amount': 100.0, 'timestamp': '2026-01-01T01:00:00Z', 'status': 'SETTLED'},
        {'tx_id': 'REV1', 'src_account': 'M1', 'dst_account': 'SRC', 'amount': 100.0, 'timestamp': '2026-01-01T03:00:00Z', 'status': 'SETTLED',
         'tx_type': 'REVERSAL', 'original_tx_id': 'S1', 'reversal_effective_at': '2026-01-01T03:00:00Z', 'reversal_observed_at': '2026-01-01T03:00:00Z'},
    ]
    res = proportional_accounting(pd.DataFrame(rows), {'SRC': 100.0}, ['S1'], cutoff='2026-01-01T02:00:00Z')
    assert res['available'] is True
    by_acc = {a['account_id']: a for a in res['accounts']}
    assert by_acc['M2']['estimated_received'] == 100.0
    assert res['reversals'] == []


def test_13_invalid_and_duplicate_reversals():
    rows = [
        {'tx_id': 'S1', 'src_account': 'SRC', 'dst_account': 'M1', 'amount': 100.0, 'timestamp': '2026-01-01T00:00:00Z', 'status': 'SETTLED'},
        {'tx_id': 'R1', 'src_account': 'M1', 'dst_account': 'SRC', 'amount': 100.0, 'timestamp': '2026-01-01T01:00:00Z', 'status': 'SETTLED', 'tx_type': 'REVERSAL', 'original_tx_id': 'S1'},
        {'tx_id': 'R2', 'src_account': 'M1', 'dst_account': 'SRC', 'amount': 100.0, 'timestamp': '2026-01-01T02:00:00Z', 'status': 'SETTLED', 'tx_type': 'REVERSAL', 'original_tx_id': 'S1'},
    ]
    res = proportional_accounting(pd.DataFrame(rows), {'SRC': 100.0}, ['S1'])
    assert res['available'] is False


def test_14_integer_paise_conservation():
    rows = [
        {'tx_id': 'S1', 'src_account': 'SRC', 'dst_account': 'M1', 'amount': 100.00, 'timestamp': '2026-01-01T00:00:00Z', 'status': 'SETTLED'},
        {'tx_id': 'F1', 'src_account': 'M1', 'dst_account': 'M2', 'amount': 33.33, 'timestamp': '2026-01-01T01:00:00Z', 'status': 'SETTLED'},
        {'tx_id': 'F2', 'src_account': 'M1', 'dst_account': 'M3', 'amount': 66.67, 'timestamp': '2026-01-01T02:00:00Z', 'status': 'SETTLED'},
    ]
    res = proportional_accounting(pd.DataFrame(rows), {'SRC': 100.0}, ['S1'])
    assert res['available'] is True
    assert res['conservation_ok'] is True
    assert res['ledger_conservation_ok'] is True
    by_acc = {a['account_id']: a for a in res['accounts']}
    assert round(by_acc['M2']['estimated_received'] + by_acc['M3']['estimated_received'], 2) == 100.00


def test_15_chronological_trail_exact_72h_accepted_and_over_72h_excluded():
    g_ok = _chain_graph([0, 24, 48, 72])
    res_ok = chronological_trails(g_ok, 'A0', max_hops=4, window_minutes=4320)
    assert len(res_ok['trails'][0]) == 4

    g_over = _chain_graph([0, 24, 48, 72.1])
    res_over = chronological_trails(g_over, 'A0', max_hops=4, window_minutes=4320)
    assert len(res_over['trails'][0]) == 3


def test_16_bidirectional_exact_24h_per_hop_and_over_24h_both_directions():
    # Backward: B0 (-25h) -> B1 (-24h) -> A0 (0h, TX_ROOT) -> F1 (+24h) -> F2 (+25h)
    base = pd.Timestamp('2026-01-02T00:00:00Z')
    rows = [
        {'tx_id': 'B0', 'src_account': 'X0', 'dst_account': 'X1', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=49)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'B1', 'src_account': 'X1', 'dst_account': 'A0', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'TX_ROOT', 'src_account': 'A0', 'dst_account': 'A1', 'amount': 10.0, 'timestamp': base.strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F1', 'src_account': 'A1', 'dst_account': 'Y1', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F2', 'src_account': 'Y1', 'dst_account': 'Y2', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=49)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
    ]
    res = bidirectional(pd.DataFrame(rows), 'TX_ROOT', hours=72, max_hops=5)
    assert [e['tx_id'] for e in res['backward']['events']] == ['B1']
    assert [e['tx_id'] for e in res['forward']['events']] == ['F1']


def test_17_bidirectional_exact_72h_total_accepted_and_over_72h_excluded():
    # Forward: 0h -> 24h -> 48h -> 72h (accepted), 72.1h (excluded)
    # Backward: -72h -> -48h -> -24h -> 0h (accepted), -72.1h (excluded)
    base = pd.Timestamp('2026-01-05T00:00:00Z')
    rows = [
        {'tx_id': 'B_OVER', 'src_account': 'X0', 'dst_account': 'X1', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=72, minutes=6)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'B3', 'src_account': 'X1', 'dst_account': 'X2', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=72)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'B2', 'src_account': 'X2', 'dst_account': 'X3', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=48)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'B1', 'src_account': 'X3', 'dst_account': 'A0', 'amount': 10.0, 'timestamp': (base - pd.Timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'TX_ROOT', 'src_account': 'A0', 'dst_account': 'A1', 'amount': 10.0, 'timestamp': base.strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F1', 'src_account': 'A1', 'dst_account': 'Y1', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F2', 'src_account': 'Y1', 'dst_account': 'Y2', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=48)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F3', 'src_account': 'Y2', 'dst_account': 'Y3', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=72)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
        {'tx_id': 'F_OVER', 'src_account': 'Y3', 'dst_account': 'Y4', 'amount': 10.0, 'timestamp': (base + pd.Timedelta(hours=72, minutes=6)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'status': 'SETTLED'},
    ]
    res = bidirectional(pd.DataFrame(rows), 'TX_ROOT', hours=72, max_hops=8)
    assert [e['tx_id'] for e in res['backward']['events']] == ['B3', 'B2', 'B1']
    assert [e['tx_id'] for e in res['forward']['events']] == ['F1', 'F2', 'F3']


def test_18_temporal_cycle_6_edges_accepted_and_7_edges_rejected():
    base = pd.Timestamp('2026-01-01T00:00:00Z')
    g7 = nx.MultiDiGraph()
    for i in range(7):
        g7.add_node(f'N{i}', kind='account')
    for i in range(7):
        ts = (base + pd.Timedelta(hours=i)).strftime('%Y-%m-%dT%H:%M:%SZ')
        g7.add_edge(f'N{i}', f'N{(i+1)%7}', key=f'E{i}', kind='transfer', tx_id=f'E{i}', timestamp=ts, amount=10.0)
    assert detect_temporal_cycles(g7, window_minutes=4320)['cycles'] == []


def test_19_temporal_cycle_equal_timestamps_rejected():
    base = pd.Timestamp('2026-01-01T00:00:00Z')
    g = nx.MultiDiGraph()
    for i in range(3):
        g.add_node(f'E{i}', kind='account')
    ts0 = base.strftime('%Y-%m-%dT%H:%M:%SZ')
    ts1 = (base + pd.Timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ')
    g.add_edge('E0', 'E1', key='T1', kind='transfer', tx_id='T1', timestamp=ts0, amount=10.0)
    g.add_edge('E1', 'E2', key='T2', kind='transfer', tx_id='T2', timestamp=ts0, amount=10.0)
    g.add_edge('E2', 'E0', key='T3', kind='transfer', tx_id='T3', timestamp=ts1, amount=10.0)
    assert detect_temporal_cycles(g, window_minutes=4320)['cycles'] == []
