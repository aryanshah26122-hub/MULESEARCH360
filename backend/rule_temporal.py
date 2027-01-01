"""Bounded, strictly chronological cycle search over observed transfers."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, OrderedDict
from datetime import timedelta


class TemporalCycleIndex:
    def __init__(self, transfers):
        self.outgoing = defaultdict(list)
        self.incoming = defaultdict(list)
        for edge in transfers:
            self.outgoing[edge['src_account']].append(edge)
            self.incoming[edge['dst_account']].append(edge)
        self.times = {}
        for account, edges in self.outgoing.items():
            edges.sort(key=lambda e: (e['timestamp'], e['tx_id']))
            self.times[account] = [e['timestamp'] for e in edges]
        for edges in self.incoming.values():
            edges.sort(key=lambda e: (e['timestamp'], e['tx_id']))

    def find(self, anchors, *, min_edges=3, max_edges=6, hours=72, max_examined_per_anchor=2000):
        """Search every supplied eligible starting edge, bounding work per anchor.

        Anchors are complete transfer records, not labels or scenario membership.
        Each anchor is independently bounded so a busy node cannot starve others.
        """
        if not (3 <= min_edges <= max_edges <= 6 and 0 < hours <= 72 and max_examined_per_anchor > 0):
            raise ValueError('Invalid cycle search limits')
        cycles, seen, truncated, examined = [], set(), [], 0
        for anchor in anchors:
            root, first = anchor['src_account'], anchor['dst_account']
            if root == first:
                continue
            deadline = anchor['timestamp'] + timedelta(hours=hours)
            # Topological reverse reachability is only a pruning aid. It never
            # constitutes evidence; all emitted paths pass timestamp checks.
            reachable = [{root}]
            for _ in range(max_edges - 1):
                reachable.append(reachable[-1] | {e['src_account'] for node in reachable[-1]
                                                 for e in self.incoming.get(node, [])
                                                 if anchor['timestamp'] < e['timestamp'] <= deadline})
            count, limited = 0, False
            def walk(node, path, visited):
                nonlocal count, limited
                if limited:
                    return
                edges = self.outgoing.get(node, [])
                times = self.times.get(node, [])
                lo = bisect_right(times, path[-1]['timestamp'])
                hi = bisect_right(times, deadline)
                # Try closures first, while preserving time order in each group.
                possible = edges[lo:hi]
                for edge in sorted(possible, key=lambda e: (e['dst_account'] != root, e['timestamp'], e['tx_id'])):
                    if count >= max_examined_per_anchor:
                        limited = True
                        return
                    count += 1
                    dest = edge['dst_account']
                    n = len(path) + 1
                    if dest == root:
                        if min_edges <= n <= max_edges:
                            cycle = path + [edge]
                            key = tuple(e['tx_id'] for e in cycle)
                            if key not in seen:
                                seen.add(key)
                                cycles.append(cycle)
                    elif n < max_edges and dest not in visited and dest in reachable[max_edges - n]:
                        walk(dest, path + [edge], visited | {dest})
                        if limited:
                            return
            if first in reachable[max_edges - 1]:
                walk(first, [anchor], {root, first})
            examined += count
            if limited:
                truncated.append(anchor['tx_id'])
        return {'cycles': cycles, 'anchors_examined': len(anchors), 'edges_examined': examined,
                'truncated_anchors': truncated, 'complete': not truncated}


class AccountCycleSearch:
    """Find a chronological simple cycle containing an account, with bounded work.

    Every such cycle has exactly one outgoing edge from the queried account.
    Starting at that edge and allowing one chronological wrap is equivalent to
    trying every possible earliest edge, without searching unrelated cycles.
    """
    def __init__(self, edges):
        self.outgoing = defaultdict(list)
        self.predecessors = defaultdict(dict)
        self.cache = OrderedDict()
        for edge in edges:
            self.outgoing[edge['src_account']].append(edge)
            parents = self.predecessors[edge['dst_account']]
            parent = edge['src_account']
            parents[parent] = min(parents.get(parent, edge['timestamp']), edge['timestamp'])
        self.times = {}
        for node, rows in self.outgoing.items():
            rows.sort(key=lambda e: (e['timestamp'], e['tx_id']))
            self.times[node] = [e['timestamp'] for e in rows]

    def find(self, account, cutoff, max_examined_per_anchor=2000):
        if max_examined_per_anchor < 1:
            raise ValueError('Search limit must be positive')
        key = (cutoff, max_examined_per_anchor)
        if key not in self.cache:
            if len(self.cache) >= 2:
                self.cache.popitem(last=False)
            self.cache[key] = {}
        else:
            self.cache.move_to_end(key)
        cached = self.cache[key].get(account)
        if cached is not None:
            return {'cycle': cached[0], 'complete': True, 'truncated': cached[1],
                    'edges_examined': 0, 'anchors_examined': 0, 'topology_links_examined': 0, 'cache_hit': True}
        # Reverse distance is a necessary topological condition only.
        distance = {account: 0}
        frontier = {account}
        topology_links_examined = 0
        for depth in range(1, 6):
            nxt = set()
            for node in frontier:
                for parent, first_seen in self.predecessors.get(node, {}).items():
                    topology_links_examined += 1
                    if first_seen <= cutoff and parent not in distance:
                        nxt.add(parent)
            for parent in nxt:
                distance[parent] = depth
            frontier = nxt
            if not frontier:
                break
        anchors = self.outgoing.get(account, ())
        examined_total = anchor_count = truncated_count = 0
        horizon = timedelta(hours=72)
        for anchor in anchors:
            if anchor['timestamp'] > cutoff:
                break
            start, first = anchor['timestamp'], anchor['dst_account']
            if first == account or distance.get(first, 99) > 5:
                continue
            anchor_count += 1
            examined = 0
            exhausted = False
            found = None
            def walk(node, path, visited, wrapped, low, high):
                nonlocal examined, exhausted, found
                rows = self.outgoing.get(node, ())
                times = self.times.get(node, ())
                # All edges must lie within 72h of the current extreme times.
                lo = bisect_left(times, high - horizon)
                hi = bisect_right(times, min(cutoff, low + horizon))
                last = path[-1]['timestamp']
                for edge in rows[lo:hi]:
                    if examined >= max_examined_per_anchor:
                        exhausted = True
                        return
                    examined += 1
                    t, dest = edge['timestamp'], edge['dst_account']
                    if t == last or t == start:
                        continue
                    next_wrapped = wrapped or t < last
                    if wrapped and (t < last or t >= start):
                        continue
                    if not wrapped and t < last and t >= start:
                        continue
                    n = len(path) + 1
                    if dest == account:
                        if 3 <= n <= 6 and (not next_wrapped or t < start):
                            trial = path + [edge]
                            pivot = min(range(len(trial)), key=lambda i: trial[i]['timestamp'])
                            trial = trial[pivot:] + trial[:pivot]
                            if all(trial[i]['timestamp'] < trial[i+1]['timestamp'] for i in range(len(trial)-1)):
                                found = trial
                                return
                    elif n < 6 and dest not in visited and distance.get(dest, 99) <= 6 - n:
                        walk(dest, path + [edge], visited | {dest}, next_wrapped, min(low,t), max(high,t))
                        if found is not None or exhausted:
                            return
            walk(first, [anchor], {account, first}, False, start, start)
            examined_total += examined
            truncated_count += int(exhausted)
            if found is not None:
                for edge in found:
                    self.cache[key][edge['src_account']] = (found, truncated_count > 0)
                return {'cycle': found, 'complete': True, 'truncated': truncated_count > 0,
                        'edges_examined': examined_total, 'anchors_examined': anchor_count, 'topology_links_examined': topology_links_examined, 'cache_hit': False}
        return {'cycle': None, 'complete': truncated_count == 0, 'truncated': truncated_count > 0,
                'edges_examined': examined_total, 'anchors_examined': anchor_count, 'topology_links_examined': topology_links_examined, 'cache_hit': False}


class LayerSearch:
    """Allocate each outgoing amount once to observed credits, then find 3-edge chains.

    FIFO is an explicit association assumption, not identification of funds.
    Allocations are recomputed per cutoff, with simultaneous debits preceding
    credits so equal timestamps cannot establish an ordered association.
    """
    def __init__(self, incoming, outgoing, ratio, hours):
        from decimal import Decimal
        self.incoming, self.outgoing = incoming, outgoing
        self.incoming_times = {node: [edge['timestamp'] for edge in rows] for node, rows in incoming.items()}
        self.ratio = Decimal(str(ratio))
        self.hours = hours
        self.allocations = OrderedDict()
        self.hits = OrderedDict()
        self.allocation_events = 0

    def _account(self, node, cutoff):
        from collections import deque
        key = (node, cutoff)
        if key in self.allocations:
            self.allocations.move_to_end(key)
            return self.allocations[key]
        events = [(e['timestamp'], 1, e['tx_id'], e) for e in self.incoming.get(node, ()) if e['timestamp'] <= cutoff]
        events += [(e['timestamp'], 0, e['tx_id'], e) for e in self.outgoing.get(node, ()) if e['timestamp'] <= cutoff]
        events.sort(key=lambda x: (x[0], x[1], x[2]))
        self.allocation_events += len(events)
        active, allocated = deque(), defaultdict(list)
        for when, direction, _, edge in events:
            if direction:
                active.append([edge, edge['paise']])
                continue
            while active and when - active[0][0]['timestamp'] > timedelta(hours=self.hours):
                active.popleft()
            remaining = edge['paise']
            while active and remaining:
                credit, available = active[0]
                if credit['timestamp'] >= when:
                    break
                used = min(available, remaining)
                allocated[credit['tx_id']].append((edge, used))
                remaining -= used
                active[0][1] -= used
                if active[0][1] == 0:
                    active.popleft()
        self.allocations[key] = allocated
        if len(self.allocations) > 512:
            self.allocations.popitem(last=False)
        return allocated

    def _for_credit(self, credit, cutoff):
        records = self._account(credit['dst_account'], cutoff).get(credit['tx_id'], [])
        return records if sum(value for _, value in records) >= self.ratio * credit['paise'] else []

    def find(self, account, cutoff, max_examined_per_anchor=2000):
        if max_examined_per_anchor < 1:
            raise ValueError('Search limit must be positive')
        key = (cutoff, max_examined_per_anchor)
        if key not in self.hits:
            if len(self.hits) >= 2:
                self.hits.popitem(last=False)
            self.hits[key] = {}
        else:
            self.hits.move_to_end(key)
        if account in self.hits[key]:
            hit = self.hits[key][account]
            return {'evidence': hit['edges'], 'allocations': hit['allocations'], 'complete': True,
                    'truncated': hit['truncated'], 'edges_examined': 0, 'anchors_examined': 0, 'allocation_events': 0, 'cache_hit': True}
        allocation_start = self.allocation_events
        examined = anchors = 0
        truncated = False
        for second in self.incoming.get(account, ()):
            if second['timestamp'] > cutoff:
                break
            second_allocations = self._for_credit(second, cutoff)
            if not second_allocations:
                continue
            previous_node = second['src_account']
            if previous_node == account:
                continue
            # Target is the second intermediate: find a credit which allocated
            # some value to the exact transfer entering the target.
            local = 0
            previous_times = self.incoming_times.get(previous_node, ())
            lower = bisect_left(previous_times, second['timestamp'] - timedelta(hours=self.hours))
            upper = bisect_left(previous_times, second['timestamp'])
            for first in self.incoming.get(previous_node, ())[lower:upper]:
                if local >= max_examined_per_anchor:
                    truncated = True
                    break
                local += 1; examined += 1
                if first['src_account'] in (account, previous_node):
                    continue
                allocated = self._for_credit(first, cutoff)
                if not any(e['tx_id'] == second['tx_id'] for e, _ in allocated):
                    continue
                onward = [e for e, _ in second_allocations if e['dst_account'] not in (first['src_account'], previous_node, account)]
                if onward:
                    evidence = [first] + [e for e, _ in allocated] + [e for e, _ in second_allocations]
                    details = [{'credit_tx_id': credit['tx_id'], 'outgoing_tx_id': tx['tx_id'], 'allocated_paise': value}
                               for credit, pairs in ((first, allocated), (second, second_allocations)) for tx, value in pairs]
                    hit = {'edges': evidence, 'allocations': details, 'truncated': truncated}
                    self.hits[key][previous_node] = hit
                    self.hits[key][account] = hit
                    return {'evidence': evidence, 'allocations': details, 'complete': True, 'truncated': truncated,
                            'edges_examined': examined, 'anchors_examined': anchors + 1, 'allocation_events': self.allocation_events - allocation_start, 'cache_hit': False}
            anchors += 1
        # Target is the first intermediate: use an allocated outgoing transfer,
        # then inspect whether that transfer is itself forwarded sufficiently.
        for first in self.incoming.get(account, ()):
            if first['timestamp'] > cutoff:
                break
            if first['src_account'] == account:
                continue
            allocations = self._for_credit(first, cutoff)
            if not allocations:
                continue
            anchors += 1
            local = 0
            for second, _ in allocations:
                if local >= max_examined_per_anchor:
                    truncated = True
                    break
                local += 1; examined += 1
                if second['dst_account'] in (first['src_account'], account):
                    continue
                onward = self._for_credit(second, cutoff)
                if any(e['dst_account'] not in (first['src_account'], account, second['dst_account']) for e, _ in onward):
                    evidence = [first] + [e for e, _ in allocations] + [e for e, _ in onward]
                    details = [{'credit_tx_id': credit['tx_id'], 'outgoing_tx_id': tx['tx_id'], 'allocated_paise': value}
                               for credit, pairs in ((first, allocations), (second, onward)) for tx, value in pairs]
                    hit = {'edges': evidence, 'allocations': details, 'truncated': truncated}
                    self.hits[key][account] = hit
                    self.hits[key][second['dst_account']] = hit
                    return {'evidence': evidence, 'allocations': details, 'complete': True, 'truncated': truncated,
                            'edges_examined': examined, 'anchors_examined': anchors, 'allocation_events': self.allocation_events - allocation_start, 'cache_hit': False}
        return {'evidence': None, 'allocations': [], 'complete': not truncated, 'truncated': truncated,
                'edges_examined': examined, 'anchors_examined': anchors, 'allocation_events': self.allocation_events - allocation_start, 'cache_hit': False}
