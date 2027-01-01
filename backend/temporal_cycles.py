"""Time-respecting transaction cycles. Associations do not prove fund attribution."""
from bisect import bisect_right
from collections import defaultdict
import pandas as pd


def detect_temporal_cycles(graph, window_minutes=60, start_time=None, end_time=None,
                           max_per_anchor=5000):
    """Find 3-6 edge simple cycles, independent of labels and scenario metadata.

    Reverse temporal reachability prunes forward branches. Each anchor has its
    own combined reverse/forward examined-edge budget. Index construction and
    result storage are not included in that budget. The detection interval
    applies to all edges; defaults to 30 days ending just after the last transfer.
    Returned cycles contain exact observed transactions, not fund attribution.
    """
    if not (1 <= window_minutes <= 4320) or not 1 <= max_per_anchor <= 5000:
        raise ValueError('Invalid window or per-anchor limit')
    records = []
    for source, target, d in graph.edges(data=True):
        if d.get('kind') == 'transfer':
            ts = pd.Timestamp(d['timestamp']).value
            records.append((ts, source, target, str(d['tx_id']), float(d['amount'])))
    if not records:
        return {'cycles': [], 'anchors': 0, 'truncated_anchors': 0, 'examined': 0}
    records.sort()
    end = pd.Timestamp(end_time).value if end_time is not None else records[-1][0] + 1
    start = pd.Timestamp(start_time).value if start_time is not None else end - pd.Timedelta(days=30).value
    if start >= end:
        raise ValueError('Invalid detection interval')
    records = [r for r in records if start <= r[0] < end]
    outgoing, incoming = defaultdict(list), defaultdict(list)
    for r in records:
        outgoing[r[1]].append(r)
        incoming[r[2]].append(r)
    out_times = {k: [r[0] for r in v] for k, v in outgoing.items()}
    in_times = {k: [r[0] for r in v] for k, v in incoming.items()}
    delta = pd.Timedelta(minutes=window_minutes).value
    found, examined_total, truncated = {}, 0, 0
    for anchor in records:
        t0, origin, first, _, _ = anchor
        if origin == first:
            continue
        deadline = min(t0 + delta, end - 1)
        examined = 0
        exhausted = False
        # For every account retain the latest time at which it can depart and
        # still reach the origin within the remaining edge count. This is an
        # admissible pruning bound; simple-path checks happen in forward search.
        reach = [dict() for _ in range(6)]
        reach[0][origin] = deadline + 1
        for depth in range(1, 6):
            for node, upper in reach[depth-1].items():
                rows = incoming.get(node, ())
                times = in_times.get(node, ())
                lo, hi = bisect_right(times, t0), bisect_right(times, min(deadline, upper-1))
                for r in rows[lo:hi]:
                    if examined >= max_per_anchor:
                        exhausted = True
                        break
                    examined += 1
                    reach[depth][r[1]] = max(reach[depth].get(r[1], -1), r[0])
                if exhausted:
                    break
            if exhausted:
                break
        if not exhausted:
            def visit(node, last, path, visited):
                nonlocal examined, exhausted
                rows, times = outgoing.get(node, ()), out_times.get(node, ())
                lo, hi = bisect_right(times, last), bisect_right(times, deadline)
                for r in rows[lo:hi]:
                    if examined >= max_per_anchor:
                        exhausted = True
                        return
                    examined += 1
                    target = r[2]
                    if target == origin:
                        if len(path) + 1 >= 3:
                            cycle = path + [r]
                            key = tuple(e[3] for e in cycle)
                            found[key] = [{'tx_id': e[3], 'source': e[1], 'target': e[2],
                                           'timestamp': pd.Timestamp(e[0]).isoformat(), 'amount': e[4]}
                                          for e in cycle]
                    elif target not in visited and len(path) + 1 < 6:
                        remaining = 6 - (len(path) + 1)
                        if any(reach[d].get(target, -1) > r[0] for d in range(1, remaining + 1)):
                            visit(target, r[0], path + [r], visited | {target})
                            if exhausted:
                                return
            if any(reach[d].get(first, -1) > t0 for d in range(2, 6)):
                visit(first, t0, [anchor], {origin, first})
        examined_total += examined
        truncated += int(exhausted)
    return {'cycles': list(found.values()), 'anchors': len(records),
            'truncated_anchors': truncated, 'examined': examined_total,
            'window_minutes': window_minutes,
            'start_time': pd.Timestamp(start).isoformat(),
            'end_time_exclusive': pd.Timestamp(end).isoformat()}
