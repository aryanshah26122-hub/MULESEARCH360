from datetime import datetime, timedelta

from backend.rule_temporal import TemporalCycleIndex
from backend.risk_tiers import classify


def edge(tx, source, target, minute):
    return {'tx_id': tx, 'src_account': source, 'dst_account': target,
            'timestamp': datetime(2026, 1, 1) + timedelta(minutes=minute), 'amount': 1}


def test_temporal_cycles_require_strict_time_and_distinct_accounts():
    a = edge('a', 'A', 'B', 0)
    b = edge('b', 'B', 'C', 1)
    c = edge('c', 'C', 'A', 2)
    equal = edge('equal', 'C', 'A', 1)
    late = edge('late', 'C', 'A', 72 * 60 + 1)
    repeat = edge('repeat', 'C', 'B', 2)
    index = TemporalCycleIndex([a, b, c, equal, late, repeat])
    result = index.find([a])
    assert [[e['tx_id'] for e in path] for path in result['cycles']] == [['a', 'b', 'c']]
    assert result['complete']


def test_temporal_search_truncation_and_duplicate_anchor():
    a = edge('a', 'A', 'B', 0)
    b = edge('b', 'B', 'C', 1)
    c = edge('c', 'C', 'A', 2)
    index = TemporalCycleIndex([a, b, c])
    assert len(index.find([a, a])['cycles']) == 1
    result = index.find([a], max_examined_per_anchor=1)
    assert not result['complete'] and result['truncated_anchors'] == ['a']


def test_tier_precedence_units_and_admission():
    normal = [{'hit': True, 'severity': 'normal'}]
    critical = [{'hit': True, 'severity': 'critical'}]
    cand = .005930501683070532
    classify_one = lambda s, r, scale=1: classify(s, r, .95, cand, scale)

    # Critical rule with alert-level score -> Critical (flagged, batch candidate)
    res = classify_one(.95, critical)
    assert res['tier'] == 'Critical' and res['flagged'] and res['batch_candidate']

    # Critical rule with candidate-level score (exact boundary) -> High (flagged, batch candidate)
    res = classify_one(cand, critical)
    assert res['tier'] == 'High' and res['flagged'] and res['batch_candidate']

    # Critical rule below candidate threshold -> Medium watchlist (unflagged, not batch candidate)
    res = classify_one(.0059, critical)
    assert res['tier'] == 'Medium' and not res['flagged'] and not res['batch_candidate']

    # Critical rule with unavailable score -> Medium watchlist with explicit warning
    res = classify_one(None, critical)
    assert res['tier'] == 'Medium' and not res['flagged'] and not res['batch_candidate']
    assert res['model_alert'] is None and not res['model_score_available']
    assert any('unavailable' in w.lower() for w in res['warnings'])

    # Model-only alert (score_scale=100) -> High (flagged, batch candidate)
    res = classify_one(95, [], 100)
    assert res['tier'] == 'High' and res['flagged'] and res['batch_candidate']

    # Normal rule without model corroboration -> Medium watchlist
    res = classify_one(.001, normal)
    assert res['tier'] == 'Medium' and not res['flagged'] and not res['batch_candidate']

    # No rules at exact candidate boundary -> Medium, batch candidate
    res = classify_one(cand, [])
    assert res['tier'] == 'Medium' and not res['flagged'] and res['batch_candidate']

    # No rules below candidate boundary -> Low, not batch candidate
    res = classify_one(.0059, [])
    assert res['tier'] == 'Low' and not res['flagged'] and not res['batch_candidate']

    # No rules and unavailable score -> Low with explicit warning
    res = classify_one(None, [])
    assert res['tier'] == 'Low' and res['model_alert'] is None and not res['model_score_available']
    assert any('unavailable' in w.lower() for w in res['warnings'])
