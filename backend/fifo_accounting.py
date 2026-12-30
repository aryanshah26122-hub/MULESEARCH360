"""Bounded FIFO accounting using eligible transactions and qualified balances."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
import sys
import pandas as pd

from backend.monetary import to_paise, rupees
from backend.taint_accounting import eligible, when


def trace(transfers, tx_id, hours=72, max_hops=5, max_events=30000,
          preindexed=None, openings=None, cutoff=None):
    if not 1 <= hours <= 72 or not 1 <= max_hops <= 5 or max_events <= 0:
        raise ValueError('Invalid bounds')
    mod = sys.modules.get('backend.investigation')
    canonical = (preindexed if mod is not None and isinstance(preindexed, mod.Investigation)
                 else getattr(mod, '_instance', None))
    verified_v2 = canonical is not None and transfers is canonical.transfers
    if verified_v2:
        from backend.verify_integrity import verify
        if verify()['status'] != 'matched':
            return {'available': False, 'status': 'unsupported',
                    'reason': 'Canonical V2 fingerprints do not match.'}
        rows = canonical.sorted_records
        if openings is None:
            openings = canonical.openings
    else:
        rows = sorted(transfers.to_dict('records'),
                      key=lambda r: (when(r['timestamp']), str(r['tx_id'])))
    raw = {str(r['tx_id']): r for r in rows}
    tx_id = str(tx_id)
    if tx_id not in raw:
        raise KeyError(tx_id)
    cutoff_ts = when(cutoff) if cutoff is not None else None
    rows, reversals, error = eligible(rows, cutoff_ts, verified_v2)
    if error:
        root = raw[tx_id]
        return {'available': False, 'status': 'unsupported', 'reason': error,
                'starting_transaction': {k: root[k] for k in ('tx_id','src_account','dst_account','amount','timestamp')}}
    by_id = {str(r['tx_id']): r for r in rows}
    if tx_id not in by_id:
        return {'available': False, 'status': 'unsupported',
                'reason': 'Reported transaction is not accounting-effective at the cutoff.',
                'starting_transaction': {k: raw[tx_id][k] for k in ('tx_id','src_account','dst_account','amount','timestamp')}}
    first = by_id[tx_id]
    start = when(first['timestamp'])
    end = min(start + pd.Timedelta(hours=hours), cutoff_ts) if cutoff_ts is not None else start + pd.Timedelta(hours=hours)
    accounts = {str(r[k]) for r in rows for k in ('src_account','dst_account')}
    try:
        balance = {str(a): to_paise(v) for a, v in (openings or {}).items()}
    except ValueError:
        return {'available': False, 'status': 'unsupported', 'reason': 'Invalid opening balance.'}
    unknown = accounts - set(balance)
    for account in unknown:
        balance[account] = 0
    initial_total = sum(balance.values())
    warnings, shortfalls = [], []
    if unknown:
        warnings.append({'kind':'missing_opening_balance','accounts':sorted(unknown),
                         'message':'Opening balances are unknown; FIFO allocation is a qualified minimum-funding estimate.'})
    if verified_v2:
        warnings.append({'kind':'v2_status_assumption',
                         'message':'Canonical V2 has no status or reversal fields; completion is inferred from its synthetic ledger construction.'})
    # Replay all eligible records before the seed. Unknown funding is recorded
    # explicitly as an untraced minimum-funding component, not a known balance.
    seed_seen = False
    if verified_v2:
        stamp = start.tz_localize(None)
        same_time_rows = rows[bisect_left(canonical.sorted_times, stamp):bisect_right(canonical.sorted_times, stamp)]
    else:
        same_time_rows = [r for r in rows if when(r.get('_ts', r['timestamp'])) == start]
    simultaneous_root = any(str(r['tx_id']) != tx_id for r in same_time_rows)
    if simultaneous_root:
        warnings.append({'kind':'same_time_ordering',
                         'message':'Other transfers at the reported timestamp are omitted from pre-seed reconstruction because their order is unknown.'})
    comparable_start = start.tz_localize(None) if verified_v2 else start
    for r in rows:
        tid = str(r['tx_id'])
        event_time = r['_ts'] if verified_v2 else when(r.get('_ts', r['timestamp']))
        if event_time > comparable_start:
            break
        if event_time == comparable_start and tid != tx_id:
            continue
        src, dst = str(r['src_account']), str(r['dst_account'])
        try:
            amount = to_paise(r['amount'])
        except ValueError:
            return {'available':False,'status':'unsupported','reason':'Invalid transaction amount.','transaction_id':tid}
        if amount <= 0:
            return {'available':False,'status':'unsupported','reason':'Nonpositive transaction amount.','transaction_id':tid}
        if balance[src] < amount:
            deficit = amount - balance[src]
            balance[src] += deficit
            shortfalls.append({'account_id':src,'tx_id':tid,'amount':rupees(deficit),
                               'message':'Unobserved funding is untraced and its provenance is unknown.'})
        balance[src] -= amount
        balance[dst] += amount
        if tid == tx_id:
            seed_seen = True
            break
    if not seed_seen:
        return {'available':False,'status':'unsupported','reason':'Seed could not be replayed.'}
    origin = to_paise(first['amount'])
    dest = str(first['dst_account'])
    lots = defaultdict(deque)
    for account, amount in balance.items():
        if account == dest:
            amount -= origin
        if amount:
            lots[account].append([amount, 0])
    terminal_by_account = defaultdict(int)
    if max_hops == 1:
        terminal_by_account[dest] += origin
        lots[dest].append([origin, 0])
    else:
        lots[dest].append([origin, 1])
    received = defaultdict(int)
    received[dest] = origin
    edges = []
    if verified_v2:
        # V2 index timestamps are naive UTC; the canonical list is already sorted.
        lo = bisect_right(canonical.sorted_times, start.tz_localize(None))
        hi = bisect_right(canonical.sorted_times, end.tz_localize(None), lo=lo)
        after = rows[lo:hi]
    else:
        after = [r for r in rows if start < when(r.get('_ts', r['timestamp'])) <= end]
    truncated = len(after) > max_events
    after = after[:max_events]
    batches = defaultdict(list)
    for r in after:
        batches[when(r.get('_ts', r['timestamp']))].append(r)
    for timestamp, batch in batches.items():
        arrivals = []
        for r in batch:
            src, dst, tid = str(r['src_account']), str(r['dst_account']), str(r['tx_id'])
            try:
                amount = to_paise(r['amount'])
            except ValueError:
                return {'available':False,'status':'unsupported','reason':'Invalid transaction amount.','transaction_id':tid}
            if amount <= 0:
                return {'available':False,'status':'unsupported','reason':'Nonpositive transaction amount.','transaction_id':tid}
            q = lots[src]
            known = sum(value for value, _ in q)
            if known < amount:
                deficit = amount - known
                shortfalls.append({'account_id':src,'tx_id':tid,'amount':rupees(deficit),
                                   'message':'Unobserved funding is untraced and its provenance is unknown.'})
                q.append([deficit, 0])
            remaining = amount
            while remaining:
                value, depth = q[0]
                used = min(value, remaining)
                value -= used
                remaining -= used
                if value:
                    q[0][0] = value
                else:
                    q.popleft()
                next_depth = depth + 1 if depth else 0
                if depth:
                    received[dst] += used
                    at_limit = next_depth >= max_hops
                    if at_limit:
                        terminal_by_account[dst] += used
                    edges.append({'tx_id':tid,'source':src,'target':dst,
                                  'timestamp':str(r['timestamp']),'amount':rupees(amount),
                                  'estimated_amount':rupees(used),'hop':next_depth,
                                  'at_hop_limit':at_limit})
                    if at_limit:
                        next_depth = 0
                arrivals.append((dst, used, next_depth))
        # Transfers at the same timestamp cannot spend each other's arrivals.
        for dst, amount, depth in arrivals:
            lots[dst].append([amount, depth])
    remaining_by_account = {a:sum(v for v,d in q if d) for a,q in lots.items()}
    active = sum(remaining_by_account.values())
    terminal = sum(terminal_by_account.values())
    return {'available':True, 'status':'qualified' if warnings or shortfalls or truncated else 'ok',
            'confidence':'low' if unknown or shortfalls or truncated or simultaneous_root else 'conditional',
            'starting_transaction':{'tx_id':tx_id,'source':str(first['src_account']),
                'target':dest,'timestamp':str(first['timestamp']),'amount':rupees(origin)},
            'edges':edges,'accounts':[{'account_id':a,'estimated_received':rupees(received[a]),
                'estimated_remaining':rupees(remaining_by_account.get(a,0)),
                'estimated_at_hop_limit':rupees(terminal_by_account[a])} for a in sorted(received)],
            'starting_amount':rupees(origin),'estimated_remaining_in_window':rupees(active),
            'estimated_at_hop_limit':rupees(terminal),'conservation_total':rupees(active+terminal),
            'conservation_ok':origin==active+terminal,
            'ledger_conservation_ok':sum(v for q in lots.values() for v,_ in q)==initial_total+sum(to_paise(x['amount']) for x in shortfalls),
            'warnings':warnings,'shortfalls':shortfalls,
            'reversals':reversals,'limits':{'hours':hours,'max_hops':max_hops,'max_events':max_events,
                                           'events_scanned':len(after),'search_truncated':truncated},
            'assumptions':'FIFO uses observed eligible credits and reconstructed balances. Missing funding is untraced and its provenance is unknown. Equal timestamps are not chained. Estimated attribution is not proof of ownership.'}
