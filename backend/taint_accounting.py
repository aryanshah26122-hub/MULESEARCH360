"""Integer-paise multi-seed accounting; estimates are not proof of ownership."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
import pandas as pd
from backend.monetary import allocate_proportionally, to_paise, rupees


def unavailable(reason, **details):
    return dict(available=False, status='unsupported', reason=reason, **details)


def when(value):
    stamp = pd.Timestamp(value)
    return stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')


def eligible(rows, cutoff, verified_v2):
    # Future rows must not alter the result or validation of an earlier cutoff.
    if cutoff is not None:
        rows = [r for r in rows if when(r['timestamp']) <= cutoff]
    if any(('status' not in r or pd.isna(r.get('status'))) for r in rows) and not verified_v2:
        return None, None, 'Missing transaction status; completion cannot be inferred.'
    if not verified_v2:
        allowed = {'SETTLED', 'POSTED', 'PENDING', 'FAILED', 'CANCELLED', 'REVERSED'}
        unknown = sorted({str(r.get('status', '')).upper() for r in rows} - allowed)
        if unknown:
            return None, None, 'Unsupported transaction status: ' + ', '.join(unknown)
    by_id = {str(r['tx_id']): r for r in rows}
    if len(by_id) != len(rows):
        return None, None, 'Duplicate transaction identifiers are unsupported.'
    cancelled, reversals = set(), []
    def has_intervening(original, effective_time, reversal_id=None):
        begin, end = when(original['timestamp']), when(effective_time)
        if end < begin:
            return True
        endpoints = {str(original['src_account']), str(original['dst_account'])}
        for event in rows:
            if str(event['tx_id']) in {str(original['tx_id']), str(reversal_id)}:
                continue
            event_type = event.get('tx_type')
            if event_type is not None and not pd.isna(event_type) and str(event_type).upper() == 'REVERSAL':
                continue
            if str(event.get('status', '')).upper() not in ('SETTLED','POSTED'):
                continue
            at = when(event['timestamp'])
            if begin <= at <= end and endpoints.intersection({str(event['src_account']), str(event['dst_account'])}):
                return True
        return False
    for r in rows:
        if str(r.get('tx_type', 'TRANSFER')).upper() != 'REVERSAL':
            continue
        if str(r.get('status', '')).upper() not in ('SETTLED', 'POSTED'):
            continue
        if cutoff is not None and when(r['timestamp']) > cutoff:
            continue
        observed = r.get('observed_at')
        if observed is None or pd.isna(observed):
            if cutoff is not None:
                return None, None, 'Reversal observation time is unavailable for the cutoff.'
        elif cutoff is not None and when(observed) > cutoff:
            continue
        ref = r.get('original_tx_id', r.get('reversal_of'))
        if ref is None or pd.isna(ref) or str(ref) not in by_id:
            return None, None, 'A reversal reference is missing or invalid.'
        ref, original = str(ref), by_id[str(ref)]
        original_type = original.get('tx_type')
        original_status = str(original.get('status', '')).upper()
        if ((original_type is not None and not pd.isna(original_type) and str(original_type).upper() == 'REVERSAL')
                or (not verified_v2 and original_status not in ('SETTLED','POSTED','REVERSED'))):
            return None, None, 'A reversal must reference an eligible original transfer, not a failed or reversal record.'
        if when(r['timestamp']) < when(original['timestamp']):
            return None, None, 'Reversal predates the original transaction.'
        if ref in cancelled:
            return None, None, 'Duplicate reversals are unsupported.'
        try:
            valid = (str(r['src_account']) == str(original['dst_account']) and
                     str(r['dst_account']) == str(original['src_account']) and
                     to_paise(r['amount']) == to_paise(original['amount']))
        except ValueError:
            valid = False
        if not valid:
            return None, None, 'Partial or invalid reversal is unsupported; original evidence remains available.'
        if has_intervening(original, r['timestamp'], r['tx_id']):
            return None, None, 'Full reversal with intervening transfers has ambiguous allocation; original evidence is retained.'
        cancelled.add(ref)
        reversals.append({'reversal_tx_id': str(r['tx_id']), 'original_tx_id': ref,
                          'effective_timestamp': str(r['timestamp']),
                          'observed_at': None if observed is None or pd.isna(observed) else str(observed)})
    result = []
    for r in rows:
        if str(r.get('tx_type', 'TRANSFER')).upper() == 'REVERSAL':
            continue
        if cutoff is not None and when(r['timestamp']) > cutoff:
            continue
        if str(r['tx_id']) in cancelled:
            continue
        status = str(r.get('status', '')).upper()
        if status == 'REVERSED':
            observed = r.get('reversal_observed_at')
            if observed is None or pd.isna(observed):
                if cutoff is not None:
                    return None, None, 'Reversed status lacks an observation time for the cutoff.'
                effective = r.get('reversal_effective_at')
                if effective is None or pd.isna(effective):
                    return None, None, 'Reversed status lacks an effective time; intervening transfers cannot be assessed.'
                if has_intervening(r, effective):
                    return None, None, 'Full reversal with intervening transfers has ambiguous allocation; original evidence is retained.'
                continue
            effective = r.get('reversal_effective_at')
            if cutoff is not None and (effective is None or pd.isna(effective)) and when(observed) <= cutoff:
                return None, None, 'Reversed status lacks an effective time for the historical cutoff.'
            if cutoff is None or (when(observed) <= cutoff and when(effective) <= cutoff):
                if effective is None or pd.isna(effective):
                    return None, None, 'Reversed status lacks an effective time; intervening transfers cannot be assessed.'
                if has_intervening(r, effective):
                    return None, None, 'Full reversal with intervening transfers has ambiguous allocation; original evidence is retained.'
                continue
            status = 'SETTLED'
        if verified_v2 or status in ('SETTLED', 'POSTED'):
            result.append(r)
    return result, reversals, None


def proportional_accounting(transfers, openings, seed_ids, hours=72, max_hops=5,
                            max_events=30000, preindexed=None, cutoff=None,
                            verified_v2=False):
    if not 1 <= hours <= 72 or not 1 <= max_hops <= 5 or max_events <= 0:
        raise ValueError('Invalid bounds')
    if verified_v2:
        from backend.investigation import Investigation
        from backend.verify_integrity import verify
        if not isinstance(preindexed, Investigation) or transfers is not preindexed.transfers or verify()['status'] != 'matched':
            return unavailable('V2 completion assumption requires the verified canonical in-memory ledger.')
    requested = [seed_ids] if isinstance(seed_ids, (str, dict)) else list(seed_ids)
    if any(isinstance(x, dict) for x in requested):
        return unavailable('Partial seed amounts are unsupported; transaction amounts are not silently promoted.')
    seeds = [str(x) for x in requested]
    if not seeds or len(seeds) != len(set(seeds)):
        return unavailable('Seed IDs must be nonempty and unique.')
    rows = preindexed.sorted_records if preindexed is not None else sorted(
        transfers.to_dict('records'), key=lambda r: (when(r['timestamp']), str(r['tx_id'])))
    all_by_id = {str(r['tx_id']): r for r in rows}
    all_ids = set(all_by_id)
    if any(s not in all_ids for s in seeds):
        raise KeyError(next(s for s in seeds if s not in all_ids))
    cutoff = when(cutoff) if cutoff is not None else None
    rows, reversals, error = eligible(rows, cutoff, verified_v2)
    if error:
        return unavailable(error, evidence_seed_ids=seeds, seed_transactions=[{k: all_by_id[s][k] for k in ('tx_id','src_account','dst_account','amount','timestamp')} for s in seeds])
    if not verified_v2:
        allowed = {'SETTLED', 'POSTED', 'PENDING', 'FAILED', 'CANCELLED', 'REVERSED'}
        unknown = sorted({str(r.get('status', '')).upper() for r in rows} - allowed)
        if unknown:
            return None, None, 'Unsupported transaction status: ' + ', '.join(unknown)
    by_id = {str(r['tx_id']): r for r in rows}
    if any(s not in by_id for s in seeds):
        return unavailable('A seed is excluded by status, reversal or cutoff.', evidence_seed_ids=seeds)
    start = min(when(by_id[s]['timestamp']) for s in seeds)
    end = start + pd.Timedelta(hours=hours)
    if any(when(by_id[s]['timestamp']) > end for s in seeds):
        return unavailable('Seeds exceed the investigation horizon.')
    if cutoff is not None:
        end = min(end, cutoff)
    try:
        ledger = {str(a): to_paise(value) for a, value in openings.items()}
    except ValueError:
        return unavailable('Invalid opening balance.')
    accounts = {str(r[k]) for r in rows for k in ('src_account', 'dst_account')}
    unknown = accounts - set(ledger)
    for a in unknown:
        ledger[a] = 0
    initial_ledger_total = sum(ledger.values())
    warnings = []
    simultaneous = []
    for seed in seeds:
        seed_time = when(by_id[seed]['timestamp'])
        if verified_v2:
            stamp = seed_time.tz_localize(None)
            peers = preindexed.sorted_records[bisect_left(preindexed.sorted_times, stamp):
                                               bisect_right(preindexed.sorted_times, stamp)]
        else:
            peers = [row for row in rows if when(row['timestamp']) == seed_time]
        if any(str(row['tx_id']) != seed for row in peers):
            simultaneous.append(seed)
    if simultaneous:
        warnings.append({'kind':'same_time_ordering','seed_ids':simultaneous,
                         'message':'Other transactions share a seed timestamp; their order is unknown and the modeled balance is uncertain.'})
    if unknown:
        warnings.append({'kind': 'missing_opening_balance', 'accounts': sorted(unknown),
                         'message': 'Missing opening balances make this minimum-funding estimate uncertain.'})
    if verified_v2:
        warnings.append({'kind': 'v2_status_assumption',
                         'message': 'Canonical V2 has no status or reversal fields; completion is inferred from synthetic ledger construction.'})
    balances = defaultdict(lambda: defaultdict(int))
    terminal = defaultdict(lambda: defaultdict(int))
    received = defaultdict(lambda: defaultdict(int))
    edges, shortfalls = [], []
    initial, cumulative, last_credit = {}, defaultdict(int), {}
    scanned, truncated = 0, False
    for r in rows:
        ts = when(r.get('_ts', r['timestamp']))
        if ts > end:
            break
        txid, src, dst = str(r['tx_id']), str(r['src_account']), str(r['dst_account'])
        try:
            amount = to_paise(r['amount'])
        except ValueError:
            return unavailable('Invalid or fractional-paise transaction amount.', transaction_id=txid)
        if amount <= 0:
            return unavailable('Nonpositive transaction amount.', transaction_id=txid)
        if ts >= start:
            if scanned >= max_events:
                truncated = True
                break
            scanned += 1
        if ledger[src] < amount:
            deficit = amount - ledger[src]
            ledger[src] += deficit
            shortfalls.append({'account_id': src, 'tx_id': txid, 'amount': rupees(deficit),
                               'message': 'Unobserved funding is untraced; its actual provenance is unknown.'})
        if ts < start:
            ledger[src] -= amount
            ledger[dst] += amount
            continue
        tracked = balances[src]
        if txid in seeds:
            boundary_seeds = {seed for account in terminal.values() for seed, value in account.items() if value}
            if boundary_seeds:
                affected = sorted(boundary_seeds | {txid})
                evidence = [{k: all_by_id[s][k] for k in ('tx_id','src_account','dst_account','amount','timestamp')}
                            for s in affected]
                return unavailable('Seed may overlap attribution beyond the hop boundary.',
                                   transaction_id=txid, affected_seed_ids=affected, seed_transactions=evidence)
        if sum(tracked.values()) and last_credit.get(src) == ts:
            return unavailable('Same-time incoming and outgoing transfers have uncertain order.', transaction_id=txid)
        parts = allocate_proportionally(amount, ledger[src], dict(tracked))
        if txid in seeds and sum(tracked.values()):
            # A positive source balance creates possible overlap even when a
            # fractional proportional share rounds down to zero paise.
            affected = sorted({txid} | {seed for (seed, _), value in tracked.items() if value})
            evidence = [{k: all_by_id[s][k] for k in ('tx_id','src_account','dst_account','amount','timestamp')}
                        for s in affected]
            return unavailable('Seed overlaps attributed funds; adding it risks double counting.',
                               transaction_id=txid, affected_seed_ids=affected, seed_transactions=evidence)
        ledger[src] -= amount
        ledger[dst] += amount
        for (seed, depth), value in parts.items():
            if not value:
                continue
            tracked[(seed, depth)] -= value
            received[dst][seed] += value
            cumulative[seed] += value
            if depth + 1 >= max_hops:
                terminal[dst][seed] += value
            else:
                balances[dst][(seed, depth + 1)] += value
                last_credit[dst] = ts
            edges.append({'tx_id': txid, 'source': src, 'target': dst, 'timestamp': str(r['timestamp']),
                          'amount': rupees(amount), 'estimated_amount': rupees(value),
                          'source_seed_id': seed, 'hop': depth+1, 'at_hop_limit': depth+1 >= max_hops})
        if txid in seeds:
            initial[txid] = amount
            received[dst][txid] += amount
            if max_hops == 1:
                terminal[dst][txid] += amount
            else:
                balances[dst][(txid, 1)] += amount
                last_credit[dst] = ts
    if set(initial) != set(seeds):
        return unavailable('Search truncated before all seeds were processed.', evidence_seed_ids=seeds)
    remaining, by_seed = defaultdict(int), defaultdict(int)
    for account, buckets in balances.items():
        for (seed, _), value in buckets.items():
            remaining[account] += value
            by_seed[seed] += value
    terminal_accounts, terminal_seeds = defaultdict(int), defaultdict(int)
    for account, buckets in terminal.items():
        for seed, value in buckets.items():
            terminal_accounts[account] += value
            terminal_seeds[seed] += value
    origin, active, stopped = sum(initial.values()), sum(remaining.values()), sum(terminal_accounts.values())
    source = {s: {'seed_amount': rupees(initial[s]), 'estimated_remaining': rupees(by_seed[s]),
                  'estimated_at_hop_limit': rupees(terminal_seeds[s]), 'cumulative_movement': rupees(cumulative[s]),
                  'conservation_ok': initial[s] == by_seed[s] + terminal_seeds[s]} for s in seeds}
    first = by_id[seeds[0]]
    return {'available': True, 'status': 'qualified' if warnings or shortfalls or truncated else 'ok',
            'confidence': 'low' if unknown or shortfalls or truncated or simultaneous else 'conditional',
            'method': 'proportional_mixing', 'seed_ids': seeds, 'source_attribution': source,
            'starting_transaction': {'tx_id': str(first['tx_id']), 'source': str(first['src_account']),
                'target': str(first['dst_account']), 'timestamp': str(first['timestamp']), 'amount': rupees(to_paise(first['amount']))},
            'starting_amount': rupees(origin), 'estimated_remaining_in_window': rupees(active),
            'estimated_at_hop_limit': rupees(stopped), 'conservation_total': rupees(active+stopped),
            'conservation_ok': origin == active+stopped,
            'ledger_conservation_ok': sum(ledger.values()) == initial_ledger_total + sum(to_paise(s['amount']) for s in shortfalls),
            'edges': edges,
            'accounts': [{'account_id': a, 'estimated_received': rupees(sum(received[a].values())),
                          'estimated_remaining': rupees(remaining[a]), 'estimated_at_hop_limit': rupees(terminal_accounts[a])}
                         for a in sorted(received)],
            'warnings': warnings, 'shortfalls': shortfalls, 'reversals': reversals,
            'limits': {'hours': hours, 'max_hops': max_hops, 'max_events': max_events,
                       'events_scanned': scanned, 'search_truncated': truncated},
            'assumptions': 'Integer-paise proportional mixing is an estimate, not proof of ownership or recovery. Missing funding is untraced and its actual provenance is unknown; equal-time order is uncertain; hop limits bound attribution.'}



