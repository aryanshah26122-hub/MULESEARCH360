from pathlib import Path
from bisect import bisect_right
import pandas as pd
import networkx as nx


def build_graph(data_dir, transfers=None):
    """Build a directed heterogeneous multigraph from observed V2 records."""
    data_dir = Path(data_dir)
    graph = nx.MultiDiGraph()
    accounts = pd.read_csv(data_dir / 'accounts.csv', usecols=['account_id'])
    graph.add_nodes_from((a, {'kind': 'account'}) for a in accounts.account_id)
    if transfers is None:
        transfers = pd.read_csv(data_dir / 'transfers.csv')
    for row in transfers.itertuples(index=False):
        # Retain observed status and reversal metadata without changing topology
        # or implying that an observed edge is accounting-effective.
        metadata = {name: str(getattr(row, name)) for name in
                    ('status', 'tx_type', 'original_tx_id', 'reversal_of', 'observed_at',
                     'reversal_effective_at', 'reversal_observed_at')
                    if hasattr(row, name) and pd.notna(getattr(row, name))}
        graph.add_edge(row.src_account, row.dst_account, key=row.tx_id,
                       kind='transfer', tx_id=row.tx_id, timestamp=row.timestamp,
                       amount=float(row.amount), **metadata)
    for filename, entity_col, time_col, kind in (
        ('devices.csv', 'device_id', 'first_seen', 'device'),
        ('beneficiaries.csv', 'beneficiary_id', 'linked_at', 'beneficiary'),
    ):
        for row in pd.read_csv(data_dir / filename).to_dict('records'):
            entity = row[entity_col]
            graph.add_node(entity, kind=kind)
            graph.add_edge(row['account_id'], entity, kind='link', timestamp=row[time_col])
    return graph


def account_connections(graph, account):
    """Return observed transfer counterparties and shared entities, without labels."""
    if account not in graph or graph.nodes[account].get('kind') != 'account':
        raise KeyError(account)
    incoming, outgoing, shared = set(), set(), []
    for source, _, data in graph.in_edges(account, data=True):
        if data['kind'] == 'transfer':
            incoming.add(source)
    for _, target, data in graph.out_edges(account, data=True):
        if data['kind'] == 'transfer':
            outgoing.add(target)
        elif graph.nodes[target]['kind'] in ('device', 'beneficiary'):
            for other, _, link in graph.in_edges(target, data=True):
                if other != account and link['kind'] == 'link':
                    shared.append({'account': other, 'entity': target,
                                   'kind': graph.nodes[target]['kind'],
                                   'direct_transfer': other in incoming or graph.has_edge(account, other) and any(e['kind'] == 'transfer' for e in graph[account][other].values())})
    return {'fan_in': len(incoming), 'fan_out': len(outgoing), 'shared': shared}


def chronological_trails(graph, start, max_hops=3, max_results=50, max_examined=5000, window_minutes=60, hop_window_minutes=1440):
    """Depth-first, bounded chronological associations, not proof of fund attribution.

    The window bounds elapsed time from the first transfer (up to 72 hours / 4320 minutes),
    and hop_window_minutes bounds elapsed time between consecutive hops (up to 24 hours / 1440 minutes).
    Exploration is independent of the result cap; longest paths are returned first.
    Eligible edge examinations are capped; building per-node time indexes and sorting are separate costs.
    """
    if start not in graph or graph.nodes[start].get('kind') != 'account':
        raise KeyError(start)
    if not (1 <= max_hops <= 8 and 1 <= max_results <= 100 and
            1 <= max_examined <= 10000 and 1 <= window_minutes <= 4320 and
            1 <= hop_window_minutes <= 1440):
        raise ValueError('Search limits out of range')
    examined = 0
    candidates = []
    indexes = {}
    def eligible_edges(node, path):
        if node not in indexes:
            rows = sorted(((pd.Timestamp(d['timestamp']), target, d)
                           for _, target, d in graph.out_edges(node, data=True)
                           if d.get('kind') == 'transfer'),
                          key=lambda x: (x[0], x[1], x[2]['tx_id']))
            indexes[node] = ([r[0] for r in rows], rows)
        times, rows = indexes[node]
        if not path:
            return iter((node, target, data) for _, target, data in rows)
        lower = bisect_right(times, pd.Timestamp(path[-1]['timestamp']))
        upper_bound = min(
            pd.Timestamp(path[0]['timestamp']) + pd.Timedelta(minutes=window_minutes),
            pd.Timestamp(path[-1]['timestamp']) + pd.Timedelta(minutes=hop_window_minutes),
        )
        upper = bisect_right(times, upper_bound)
        return iter((node, target, data) for _, target, data in rows[lower:upper])
    stack = [(start, [], {start}, eligible_edges(start, []))]
    while stack and examined < max_examined:
        node, path, visited, edges = stack[-1]
        try:
            _, target, data = next(edges)
        except StopIteration:
            stack.pop()
            continue
        examined += 1
        if data.get('kind') != 'transfer' or target in visited:
            continue
        timestamp = pd.Timestamp(data['timestamp'])
        if path:
            if timestamp <= pd.Timestamp(path[-1]['timestamp']):
                continue
            if timestamp - pd.Timestamp(path[-1]['timestamp']) > pd.Timedelta(minutes=hop_window_minutes):
                continue
            if timestamp - pd.Timestamp(path[0]['timestamp']) > pd.Timedelta(minutes=window_minutes):
                continue
        step = {'tx_id': data['tx_id'], 'source': node, 'target': target,
                'timestamp': str(timestamp), 'amount': data['amount']}
        new_path = path + [step]
        candidates.append(new_path)
        if len(new_path) < max_hops:
            stack.append((target, new_path, visited | {target},
                          eligible_edges(target, new_path)))
    candidates.sort(key=lambda path: (-len(path), path[0]['timestamp'],
                                      tuple(x['tx_id'] for x in path)))
    return {'trails': candidates[:max_results], 'examined': examined,
            'truncated': bool(stack) or len(candidates) > max_results,
            'exploration_truncated': bool(stack),
            'result_truncated': len(candidates) > max_results}


def bounded_cycles(graph, start, max_hops=5, max_examined=5000, max_results=50):
    """Find directed simple cycles through start, with explicit search limits.

    Cycles are topological associations; they do not establish temporal fund flow.
    """
    if start not in graph or graph.nodes[start].get('kind') != 'account':
        raise KeyError(start)
    if not (2 <= max_hops <= 8 and 1 <= max_examined <= 10000 and 1 <= max_results <= 100):
        raise ValueError('Search limits out of range')
    stack = [(start, [start], iter(graph.out_edges(start, data=True)))]
    cycles, seen, examined = [], set(), 0
    while stack and examined < max_examined and len(cycles) < max_results:
        node, path, edges = stack[-1]
        try:
            _, target, data = next(edges)
        except StopIteration:
            stack.pop()
            continue
        examined += 1
        if data.get('kind') != 'transfer':
            continue
        if target == start and len(path) >= 2:
            cycle = tuple(path + [start])
            if cycle not in seen:
                seen.add(cycle)
                cycles.append(list(cycle))
        elif target not in path and len(path) < max_hops:
            stack.append((target, path + [target], iter(graph.out_edges(target, data=True))))
    return {'cycles': cycles, 'examined': examined,
            'truncated': bool(stack)}


def graph_features(graph, account):
    """Observed structural counts only; returned mapping has no identifier or labels."""
    connections = account_connections(graph, account)
    return {'graph_fan_in': connections['fan_in'],
            'graph_fan_out': connections['fan_out'],
            'graph_shared_devices': len({x['entity'] for x in connections['shared'] if x['kind'] == 'device'}),
            'graph_shared_beneficiaries': len({x['entity'] for x in connections['shared'] if x['kind'] == 'beneficiary'}),
            'graph_hidden_neighbours': len({x['account'] for x in connections['shared'] if not x['direct_transfer']})}
