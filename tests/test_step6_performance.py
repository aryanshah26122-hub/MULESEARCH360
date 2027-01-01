from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import pandas as pd
from backend.rule_engine import RuleEngine
from backend.investigation import get_investigation
from backend.bidirectional_trace import bidirectional
from backend.proportional_trace import proportional
from backend.complaint_trace import trace


def _sample_df():
    t0 = datetime(2026, 12, 1, 10, 0)
    rows = [
        {'tx_id': 'T1', 'src_account': 'S1', 'dst_account': 'A', 'amount': 1000, 'timestamp': (t0).isoformat() + 'Z', 'status': 'SETTLED'},
        {'tx_id': 'T2', 'src_account': 'A', 'dst_account': 'B', 'amount': 900, 'timestamp': (t0 + timedelta(minutes=10)).isoformat() + 'Z', 'status': 'SETTLED'},
        {'tx_id': 'T3', 'src_account': 'B', 'dst_account': 'C', 'amount': 800, 'timestamp': (t0 + timedelta(minutes=20)).isoformat() + 'Z', 'status': 'SETTLED'},
        {'tx_id': 'T4', 'src_account': 'C', 'dst_account': 'S1', 'amount': 700, 'timestamp': (t0 + timedelta(minutes=30)).isoformat() + 'Z', 'status': 'SETTLED'},
    ]
    return pd.DataFrame(rows)


def test_rule_engine_cache_equivalence_and_invalidation():
    engine = RuleEngine(_sample_df())
    first = engine.evaluate('A')
    second = engine.evaluate('A')
    assert first == second

    # Cutoff isolation: historical cutoff must not reuse default-cutoff cache
    hist = engine.evaluate('A', cutoff='2026-12-01T10:05:00Z')
    assert hist != first
    assert all(r['hit'] is False for r in hist if r['rule_id'] in ('R3', 'R4', 'R5'))

    # Config isolation + explicit cache invalidation
    engine.config['r3_minutes'] = 5
    changed = engine.evaluate('A')
    assert changed[2]['hit'] is False
    engine.clear_cache()
    assert engine.evaluate('A')[2]['hit'] is False


def test_rule_engine_empty_and_concurrent():
    empty = pd.DataFrame(columns=['tx_id', 'src_account', 'dst_account', 'amount', 'timestamp', 'status'])
    eng_empty = RuleEngine(empty)
    res_empty = eng_empty.evaluate('A')
    assert all(r['status'] == 'NOT_EVALUABLE' for r in res_empty)

    eng = RuleEngine(_sample_df())
    with ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(lambda _: eng.evaluate('A'), range(8)))
    assert all(o == outs[0] for o in outs)


def test_preindexed_trace_chronology_and_taint_equivalence():
    inv = get_investigation()
    tx_id = str(inv.sorted_records[len(inv.sorted_records) // 2]['tx_id'])

    assert trace(inv.transfers, tx_id) == trace(inv.transfers, tx_id, preindexed=inv)
    assert bidirectional(inv.transfers, tx_id) == bidirectional(inv.transfers, tx_id, preindexed=inv)
    assert proportional(inv.transfers, inv.openings, tx_id) == proportional(inv.transfers, inv.openings, tx_id, preindexed=inv)
