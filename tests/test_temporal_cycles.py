import json
from pathlib import Path
import networkx as nx
import pytest
from backend.graph_intelligence import build_graph
from backend.temporal_cycles import detect_temporal_cycles

DATA = Path(__file__).resolve().parents[1] / 'data_v2'


def make_graph(rows):
    g = nx.MultiDiGraph()
    for tx, a, b, minute in rows:
        g.add_node(a, kind='account'); g.add_node(b, kind='account')
        g.add_edge(a, b, key=tx, kind='transfer', tx_id=tx, amount=10,
                   timestamp=f'2026-01-01 10:{minute:02}:00')
    return g


def cycles(rows, **kwargs):
    return detect_temporal_cycles(make_graph(rows), **kwargs)


def test_full_graph_recovery():
    # Detection must complete before the manifest is opened.
    result = detect_temporal_cycles(build_graph(DATA), window_minutes=15)
    detected = [{x['tx_id'] for x in cycle} for cycle in result['cycles']]
    manifest = json.loads((DATA / 'scenario_manifest.json').read_text())
    for scenario in manifest['scenarios']:
        if scenario['scenario'] == 'Circular ring':
            ids = set(scenario['transaction_ids'])
            assert any(len(c) == 4 and c <= ids for c in detected), scenario['ring_id']
    assert result['truncated_anchors'] == 0


def test_strict_order_window_and_noncycles():
    valid = [('1','a','b',0), ('2','b','c',5), ('3','c','a',10)]
    assert len(cycles(valid, window_minutes=15)['cycles']) == 1
    assert cycles([('1','a','b',0),('2','b','c',0),('3','c','a',1)])['cycles'] == []
    assert cycles([('1','a','b',0),('2','b','c',10),('3','c','a',20)], window_minutes=15)['cycles'] == []
    assert len(cycles([('1','a','b',0),('2','b','c',10),('3','c','a',20)], window_minutes=60)['cycles']) == 1
    assert cycles([('1','a','b',0),('2','b','a',1)])['cycles'] == []
    assert cycles([('1','a','b',0),('2','b','c',1),('3','c','d',2)])['cycles'] == []
    assert cycles([('1','a','b',0),('2','b','c',1),('3','c','b',2),('4','b','a',3)])['cycles'] == []


def test_distinct_transaction_cycles_and_deduplication():
    rows = [('1','a','b',0),('2','b','c',1),('3','c','a',2),('4','c','a',3)]
    found = cycles(rows)['cycles']
    assert {tuple(e['tx_id'] for e in c) for c in found} == {('1','2','3'),('1','2','4')}


def test_high_degree_and_truncation():
    rows = [('1','a','b',0),('2','b','c',1),('3','c','a',2)]
    rows += [(f'x{i}','b',f'n{i}',1) for i in range(100)]
    result = cycles(rows, max_per_anchor=5000)
    assert any([e['tx_id'] for e in c] == ['1','2','3'] for c in result['cycles'])
    assert result['truncated_anchors'] == 0
    assert cycles(rows, max_per_anchor=1)['truncated_anchors'] > 0
    with pytest.raises(ValueError):
        cycles(rows, window_minutes=4321)
