from pathlib import Path
import networkx as nx
import pytest
from backend.graph_intelligence import build_graph, account_connections, chronological_trails

DATA = Path(__file__).resolve().parents[1] / 'data_v2'

@pytest.fixture(scope='module')
def graph():
    return build_graph(DATA)

def test_observed_records_preserved(graph):
    transfers = [(u, v, d) for u, v, d in graph.edges(data=True) if d['kind'] == 'transfer']
    assert len(transfers) == 90365
    assert len({d['tx_id'] for _, _, d in transfers}) == len(transfers)
    assert all(d['amount'] > 0 and d['timestamp'] for _, _, d in transfers)
    assert sum(d['kind'] == 'link' for _, _, d in graph.edges(data=True)) == 2433

def test_merchant_connections_are_observed_not_labels(graph):
    connections = account_connections(graph, 'ACC-0931')
    assert connections['fan_in'] > 0
    assert 'is_mule' not in graph.nodes['ACC-0931']
    assert all(item['account'] != 'ACC-0931' for item in connections['shared'])

def test_trails_are_chronological_and_bounded():
    graph = nx.MultiDiGraph()
    graph.add_nodes_from((a, {'kind': 'account'}) for a in 'abcd')
    for u, v, timestamp in [('a','b','2026-01-01 10:00:00'), ('b','c','2026-01-01 09:00:00'), ('b','d','2026-01-01 11:00:00')]:
        graph.add_edge(u, v, kind='transfer', timestamp=timestamp, amount=1, tx_id=u+v)
    result = chronological_trails(graph, 'a', max_hops=2)
    assert [step['tx_id'] for step in result['trails'][0]] == ['ab', 'bd']
    assert result['examined'] <= 5000
    with pytest.raises(ValueError):
        chronological_trails(graph, 'a', max_hops=6)


import json
import pandas as pd
from backend.graph_intelligence import bounded_cycles, graph_features


def test_high_degree_depth_and_result_budget():
    g = nx.MultiDiGraph()
    g.add_nodes_from((str(i), {'kind': 'account'}) for i in range(204))
    for i in range(1, 201):
        g.add_edge('0', str(i), kind='transfer', tx_id=f't{i}', amount=2, timestamp='2026-01-01 10:00:00')
    g.add_edge('1', '201', kind='transfer', tx_id='next', amount=1, timestamp='2026-01-01 10:10:00')
    g.add_edge('1', '202', kind='transfer', tx_id='equal', amount=1, timestamp='2026-01-01 10:00:00')
    g.add_edge('1', '203', kind='transfer', tx_id='late', amount=1, timestamp='2026-01-01 10:20:00')
    r = chronological_trails(g, '0', max_hops=2, max_results=1, max_examined=500, window_minutes=15)
    assert [e['tx_id'] for e in r['trails'][0]] == ['t1', 'next']
    assert r['result_truncated'] and not r['exploration_truncated']
    short = chronological_trails(g, '0', max_examined=2)
    assert short['exploration_truncated'] and short['examined'] == 2
    assert all(pd.Timestamp(b['timestamp']) > pd.Timestamp(a['timestamp']) for trail in r['trails'] for a,b in zip(trail, trail[1:]))


def test_disconnected_and_limit_validation():
    g = nx.MultiDiGraph()
    g.add_node('x', kind='account')
    assert chronological_trails(g, 'x')['trails'] == []
    assert bounded_cycles(g, 'x')['cycles'] == []
    assert graph_features(g, 'x') == dict.fromkeys(['graph_fan_in','graph_fan_out','graph_shared_devices','graph_shared_beneficiaries','graph_hidden_neighbours'], 0)
    with pytest.raises(ValueError):
        chronological_trails(g, 'x', max_examined=10001)
    with pytest.raises(ValueError):
        bounded_cycles(g, 'x', max_hops=9)


def test_scenarios_and_legitimate_controls(graph):
    manifest = json.loads((DATA / 'scenario_manifest.json').read_text())
    transfers = pd.read_csv(DATA / 'transfers.csv').set_index('tx_id')
    for scenario in manifest['scenarios']:
        members = set(scenario['accounts'])
        records = transfers.loc[scenario['transaction_ids']]
        g = nx.MultiDiGraph()
        g.add_nodes_from((a, {'kind': 'account'}) for a in members)
        for tx_id, row in records.iterrows():
            if row.src_account in members and row.dst_account in members:
                g.add_edge(row.src_account, row.dst_account, key=tx_id, kind='transfer', tx_id=tx_id, timestamp=row.timestamp, amount=row.amount)
        kind = scenario['scenario']
        if kind == 'Circular ring':
            assert bounded_cycles(g, scenario['accounts'][0])['cycles'], scenario['ring_id']
        elif kind == 'Fan-out':
            assert max(account_connections(g, a)['fan_out'] for a in members) >= 4
        elif kind == 'Fan-in':
            assert max(account_connections(g, a)['fan_in'] for a in members) >= 5
        else:
            for account in members:
                activity = transfers[(transfers.src_account == account) | (transfers.dst_account == account)]
                times = pd.to_datetime(activity.timestamp, format='mixed').sort_values()
                assert times.diff().max() >= pd.Timedelta(days=60)
    assert len(manifest['scenarios']) == 20
    # Legitimate controls demonstrate that shared links are not proof of crime.
    controls = pd.read_csv(DATA / 'accounts.csv').query('is_mule == 0').account_id
    found = [x for a in controls for x in account_connections(graph, a)['shared'] if not x['direct_transfer']]
    assert {'device', 'beneficiary'} <= {x['kind'] for x in found}
    assert all('account_id' not in graph_features(graph, a) and 'is_mule' not in graph_features(graph, a) for a in ['ACC-0931', *manifest['legitimate_dormant_controls'][:2]])


def test_hidden_bridge_and_cycles():
    g = nx.MultiDiGraph()
    g.add_nodes_from((x, {'kind':'account'}) for x in ['a','b','c'])
    g.add_node('dev', kind='device')
    g.add_node('ben', kind='beneficiary')
    for a,e in [('a','dev'),('b','dev'),('a','ben'),('b','ben')]:
        g.add_edge(a,e,kind='link')
    g.add_edge('a','c',kind='transfer', tx_id='1', amount=1, timestamp='2026-01-01 00:00:00')
    g.add_edge('c','a',kind='transfer', tx_id='2', amount=1, timestamp='2026-01-01 00:01:00')
    assert {x['kind'] for x in account_connections(g,'a')['shared'] if not x['direct_transfer']} == {'device','beneficiary'}
    assert bounded_cycles(g,'a', max_hops=2)['cycles'] == [['a','c','a']]
    assert bounded_cycles(g,'a', max_examined=1)['truncated']
