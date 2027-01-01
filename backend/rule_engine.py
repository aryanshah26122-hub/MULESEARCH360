"""Independent behavioural rules. Does not modify frozen model features."""
from bisect import bisect_left, bisect_right
from collections import OrderedDict, defaultdict, deque
from decimal import Decimal
import hashlib
import json
from threading import Lock
import pandas as pd
from backend.rule_inputs import load_config, load_verified_v2, explicit_status_transfers, V2_WARNING
from backend.rule_temporal import AccountCycleSearch, LayerSearch


class RuleEngine:
    def __init__(self, transfers, accounts=None, devices=None, beneficiaries=None, observation_start=None):
        self.warnings = []
        self.status_incomplete = False
        self.unknown_status_times = []
        self.unknown_status_undated = False
        self.config = load_config()
        input_times = pd.to_datetime(transfers['timestamp'], utc=True, errors='coerce')
        self.input_default_cutoff = input_times.max() if not input_times.empty and input_times.notna().any() else None
        if 'status' not in transfers.columns:
            self.available = False
            self.warnings.append('Missing transaction status; completed transfers cannot be identified.')
            transfers = transfers.iloc[0:0].copy()
        else:
            self.available = True
            unknown = transfers['status'].isna() | (transfers['status'].astype(str).str.strip() == '')
            self.status_incomplete = bool(unknown.any())
            if self.status_incomplete:
                unknown_times = pd.to_datetime(transfers.loc[unknown, 'timestamp'], utc=True, errors='coerce')
                self.unknown_status_undated = bool(unknown_times.isna().any())
                self.unknown_status_times = list(unknown_times.dropna())
            transfers = explicit_status_transfers(transfers)
            self.warnings.append('Only explicit SETTLED and POSTED transactions are considered; reversal processing is deferred.')
        self._initialize(transfers, accounts, devices, beneficiaries, observation_start)

    @classmethod
    def from_v2(cls):
        data, warning = load_verified_v2()
        engine = cls.__new__(cls)
        engine.warnings, engine.config, engine.available = [warning, 'V2 timestamps have no timezone; UTC normalization is a comparison convention, not a verified timezone.'], load_config(), True
        engine.status_incomplete = False
        engine.unknown_status_times, engine.unknown_status_undated = [], False
        engine.input_default_cutoff = None
        # These are verified observed files, never a caller-provided frame.
        engine._initialize(data['transfers'], data['accounts'], data['devices'], data['beneficiaries'], '2026-09-28')
        return engine

    def _initialize(self, transfers, accounts, devices, beneficiaries, observation_start):
        self.accounts = accounts if accounts is not None else pd.DataFrame()
        self.devices = devices if devices is not None else pd.DataFrame()
        self.beneficiaries = beneficiaries if beneficiaries is not None else pd.DataFrame()
        self.observation_start = pd.to_datetime(observation_start, utc=True) if observation_start is not None else None
        self.incoming, self.outgoing, self.activity = defaultdict(list), defaultdict(list), defaultdict(list)
        self.edges = []
        transfers = transfers.copy()
        if 'tx_id' not in transfers.columns and 'txn_id' in transfers.columns:
            transfers = transfers.rename(columns={'txn_id': 'tx_id'})
        transfers['timestamp'] = pd.to_datetime(transfers['timestamp'], utc=True)
        for row in transfers.to_dict('records'):
            row = dict(row)
            row['paise'] = int((Decimal(str(row['amount'])) * 100).quantize(Decimal('1')))
            if row['paise'] <= 0:
                continue
            self.edges.append(row)
        self.edges.sort(key=lambda r: (r['timestamp'], r['tx_id']))
        for row in self.edges:
            self.outgoing[row['src_account']].append(row)
            self.incoming[row['dst_account']].append(row)
            self.activity[row['src_account']].append(row)
            self.activity[row['dst_account']].append(row)
        self.cycles = AccountCycleSearch(self.edges)
        self.layers = LayerSearch(self.incoming, self.outgoing, self.config['r5_forward_ratio'], self.config['r5_hours'])
        self.default_cutoff = self.input_default_cutoff if self.input_default_cutoff is not None else self.edges[-1]['timestamp'] if self.edges else None
        # Pre-index device and beneficiary link rows once to avoid repeated pd.to_datetime calls in R6.
        self._link_index = []
        self._missing_link_sources = []
        for frame, entity_col, time_col in ((self.devices, 'device_id', 'first_seen'),
                                             (self.beneficiaries, 'beneficiary_id', 'linked_at')):
            if frame.empty or not {'account_id', entity_col, time_col}.issubset(frame.columns):
                self._missing_link_sources.append(entity_col)
                continue
            by_entity = defaultdict(list)
            by_account = defaultdict(set)
            parsed = pd.to_datetime(frame[time_col], utc=True, errors='coerce')
            for acct, ent, tval in zip(frame['account_id'], frame[entity_col], parsed):
                by_account[acct].add(ent)
                if pd.notna(tval):
                    by_entity[ent].append((tval, acct))
            for ent in by_entity:
                by_entity[ent].sort(key=lambda x: x[0])
            self._link_index.append((entity_col, dict(by_account), dict(by_entity)))
        self._eval_cache = OrderedDict()
        self._eval_cache_lock = Lock()
        self._eval_cache_maxsize = 2048

    def clear_cache(self):
        with self._eval_cache_lock:
            self._eval_cache.clear()

    def _cache_key(self, account, cutoff):
        cfg_hash = hashlib.sha256(json.dumps(self.config, sort_keys=True).encode('utf-8')).hexdigest()[:16]
        return (cfg_hash, len(self.edges), str(self.observation_start), self.available, account, str(cutoff))

    def evaluate(self, account, cutoff=None):
        cfg = self.config
        cutoff = pd.to_datetime(cutoff, utc=True) if cutoff is not None else self.default_cutoff
        if cutoff is None:
            return [self._result(i, None, [], None, 'No transaction observation is available.', ['No observation cutoff.']) for i in range(1, 9)]
        cache_key = self._cache_key(account, cutoff)
        with self._eval_cache_lock:
            cached = self._eval_cache.get(cache_key)
            if cached is not None:
                self._eval_cache.move_to_end(cache_key)
                return [dict(r, evaluated_window=dict(r['evaluated_window']), evidence_tx_ids=list(r['evidence_tx_ids']), warnings=list(r['warnings'])) for r in cached]
        inc = [e for e in self.incoming.get(account, []) if e['timestamp'] <= cutoff]
        out = [e for e in self.outgoing.get(account, []) if e['timestamp'] <= cutoff]
        results = []
        if not self.available:
            return [self._result(i, None, [], cutoff, 'Completed transaction status is unavailable.', self.warnings) for i in range(1, 9)]
        # Allocate each outgoing rupee at most once, FIFO over still-eligible credits.
        def allocate(hours):
            queue = deque()
            used = defaultdict(list)
            events = sorted([(e['timestamp'], 0, e) for e in inc] + [(e['timestamp'], 1, e) for e in out], key=lambda v:(v[0],v[1],v[2]['tx_id']))
            for when, kind, tx in events:
                if kind == 0:
                    queue.append([tx, tx['paise']])
                    continue
                while queue and when - queue[0][0]['timestamp'] > pd.Timedelta(hours=hours):
                    queue.popleft()
                remaining = tx['paise']
                for item in queue:
                    if remaining <= 0:
                        break
                    if when <= item[0]['timestamp'] or not item[1]:
                        continue
                    value = min(remaining, item[1])
                    item[1] -= value
                    remaining -= value
                    used[item[0]['tx_id']].append((tx, value))
            return used
        allocations = allocate(cfg['r1_hours'])
        hit, evidence = False, []
        inc_times = [e['timestamp'] for e in inc]
        for index, anchor in enumerate(inc):
            lower = bisect_left(inc_times, anchor['timestamp'])
            upper = bisect_right(inc_times, anchor['timestamp'] + pd.Timedelta(hours=cfg['r1_hours']))
            window = inc[lower:upper]
            total = sum(e['paise'] for e in window)
            forwarded = sum(v for e in window for _,v in allocations[e['tx_id']])
            if len({e['src_account'] for e in window}) >= cfg['r1_min_senders'] and total and forwarded / total >= cfg['r1_forward_ratio']:
                evidence = window + [o for e in window for o,_ in allocations[e['tx_id']]]
                hit = True
                break
        results.append(self._result(1, hit, evidence, cutoff, 'Multiple senders and rapid forwarding observed.' if hit else 'Required fan-in and forwarding combination was not observed.'))
        hit, evidence = False, []
        out_times = [e['timestamp'] for e in out]
        r2_delta = pd.Timedelta(hours=cfg['r2_hours'])
        for index, anchor in enumerate(out):
            upper = bisect_right(out_times, anchor['timestamp'] + r2_delta)
            window = out[index:upper]
            if len({e['dst_account'] for e in window}) >= cfg['r2_min_recipients']:
                hit, evidence = True, window
                break
        results.append(self._result(2, hit, evidence, cutoff, 'Transfers to multiple recipients observed.' if hit else 'Required fan-out was not observed.'))
        rapid = allocate(cfg['r3_minutes'] / 60)
        hit, evidence = False, []
        for e in inc:
            if sum(v for _,v in rapid[e['tx_id']]) / e['paise'] >= cfg['r3_ratio']:
                hit, evidence = True, [e] + [o for o,_ in rapid[e['tx_id']]]
                break
        results.append(self._result(3, hit, evidence, cutoff, 'An incoming credit was followed by rapid outgoing value.' if hit else 'Required rapid pass-through was not observed.'))
        results.extend(self._network_rules(account, cutoff))
        results.append(self._result(6, None, [], cutoff, 'Shared infrastructure corroboration is not yet integrated.', ['Infrastructure rule not evaluated.']))
        hit, evidence = False, []
        qualifying = [e for e in out if Decimal(str(cfg['r7_min_ratio'])) * cfg['r7_limit_paise'] <= e['paise'] <= Decimal(str(cfg['r7_max_ratio'])) * cfg['r7_limit_paise']]
        for anchor in qualifying:
            window = [e for e in qualifying if anchor['timestamp'] <= e['timestamp'] <= anchor['timestamp'] + pd.Timedelta(hours=cfg['r7_hours'])]
            if len(window) >= cfg['r7_min_count']:
                hit, evidence = True, window
                break
        results.append(self._result(7, hit, evidence, cutoff, 'Repeated transfers near the configured synthetic limit.' if hit else 'Structuring threshold was not observed.', ['The INR 100,000 limit is a synthetic prototype configuration, not a banking or regulatory limit.']))
        # A complete observed baseline and a completed activation window are
        # mandatory; unavailable history must not become a negative result.
        r8_hit, r8_evidence, r8_reason = None, [], 'No sufficiently observed baseline and activation window.'
        r8_warnings = []
        created = None
        if not self.accounts.empty and {'account_id', 'created_at'}.issubset(self.accounts.columns):
            rows = self.accounts.loc[self.accounts['account_id'] == account, 'created_at']
            if not rows.empty:
                created = pd.to_datetime(rows.iloc[0], utc=True, errors='coerce')
                if pd.isna(created):
                    created = None
        if created is None or self.observation_start is None:
            r8_warnings.append('Account creation time or observation start is unavailable.')
        else:
            history = [e for e in self.activity.get(account, []) if e['timestamp'] <= cutoff]
            history_times = [e['timestamp'] for e in history]
            evaluable = False
            for credit in inc:
                start = credit['timestamp']
                if start + pd.Timedelta(hours=cfg['r8_activation_hours']) > cutoff:
                    continue
                previous_index = bisect_left(history_times, start) - 1
                previous = history_times[previous_index] if previous_index >= 0 else None
                dormant = previous is not None and start - previous >= pd.Timedelta(days=cfg['r8_inactivity_days'])
                new_account = pd.Timedelta(0) <= start-created <= pd.Timedelta(days=cfg['r8_new_account_days'])
                if not (dormant or new_account):
                    continue
                base_end = previous if dormant else start
                base_start = base_end - pd.Timedelta(days=cfg['r8_baseline_days'])
                if base_start < self.observation_start or base_start < created:
                    r8_warnings.append('Baseline history is incomplete; it is not treated as zero activity.')
                    continue
                baseline = sum(e['paise'] for e in inc if base_start <= e['timestamp'] and (e['timestamp'] <= base_end if dormant else e['timestamp'] < base_end)) / cfg['r8_baseline_days']
                if baseline <= 0:
                    r8_warnings.append('Baseline inflow is zero; the multiplier is undefined.')
                    continue
                evaluable = True
                activation = [e for e in inc if start <= e['timestamp'] <= start + pd.Timedelta(hours=cfg['r8_activation_hours'])]
                if sum(e['paise'] for e in activation) >= cfg['r8_multiplier'] * baseline:
                    r8_hit, r8_evidence = True, activation
                    r8_reason = 'Inflow rose after observed dormancy or a recent account opening.'
                    break
            if r8_hit is None and evaluable and not r8_warnings:
                r8_hit, r8_reason = False, 'No qualifying activation was observed in evaluable windows.'
            elif r8_hit is None and not r8_warnings:
                r8_warnings.append('No completed activation window with a qualifying observed baseline.')
        results.append(self._result(8, r8_hit, r8_evidence, cutoff, r8_reason, r8_warnings))
        # Shared entities are corroboration, never an independent hit.
        corroborating = [r for r in results if r['rule_id'] != 'R6' and r['hit'] is True]
        links_available = bool(self._link_index)
        missing_link_sources = list(self._missing_link_sources)
        shared = []
        r6_delta = pd.Timedelta(days=cfg['r6_days'])
        for _, by_account, by_entity in self._link_index:
            for entity in by_account.get(account, ()):
                rows = [item for item in by_entity.get(entity, ()) if item[0] <= cutoff]
                anchor_times = [t for t, a in rows if a == account]
                for anchor in anchor_times:
                    others = [(t, a) for t, a in rows if anchor - r6_delta <= t <= anchor + r6_delta]
                    for idx, (t, _) in enumerate(others):
                        group_accounts = {a for t2, a in others[idx:] if t2 <= t + r6_delta}
                        if account in group_accounts and len(group_accounts) >= cfg['r6_min_accounts']:
                            shared.append(str(entity))
                            break
                    if shared:
                        break
        if not links_available:
            r6 = self._result(6, None, [], cutoff, 'Shared-entity data are unavailable.', ['Infrastructure data missing.'])
        elif shared and corroborating:
            evidence_ids = list(dict.fromkeys(x for r in corroborating for x in r['evidence_tx_ids']))
            r6 = self._result(6, True, [], cutoff, 'Shared infrastructure is corroborated by another observed rule.')
            r6['evidence_tx_ids'], r6['entity_ids'] = evidence_ids, shared
        elif missing_link_sources or (shared and any(r['hit'] is None for r in results if r['rule_id'] != 'R6')):
            r6 = self._result(6, None, [], cutoff, 'Infrastructure data or corroborating rules are incomplete.', ['A negative conclusion is not supported by the available data.'])
            r6['entity_ids'] = shared
        else:
            r6 = self._result(6, False, [], cutoff, 'No corroborated shared infrastructure was observed.')
        if missing_link_sources:
            r6['warnings'].append('Unavailable infrastructure sources: ' + ', '.join(missing_link_sources))
        if not self.devices.empty and 'last_seen' in self.devices.columns:
            r6['warnings'].append('Device comparison uses first_seen only; later shared activity may be missed.')
        results[5] = r6
        missing_by_cutoff = self.status_incomplete and (self.unknown_status_undated or any(t <= cutoff for t in self.unknown_status_times))
        if missing_by_cutoff:
            for result in results:
                result['warnings'].append('Some transaction statuses are missing; a negative rule result cannot be confirmed.')
                if result['hit'] is False:
                    result['hit'], result['status'] = None, 'NOT_EVALUABLE'
                    result['reason'] = 'An absence cannot be confirmed because transaction statuses are missing.'
        with self._eval_cache_lock:
            self._eval_cache[cache_key] = [dict(r, evaluated_window=dict(r['evaluated_window']), evidence_tx_ids=list(r['evidence_tx_ids']), warnings=list(r['warnings'])) for r in results]
            if len(self._eval_cache) > self._eval_cache_maxsize:
                self._eval_cache.popitem(last=False)
        return results

    def _network_rules(self, account, cutoff):
        cfg = self.config
        cycle = self.cycles.find(account, cutoff, cfg['r4_max_examined_per_anchor'])
        cycle_hit = True if cycle['cycle'] else False if cycle['complete'] else None
        cycle_warnings = ['Some cycle branches reached their limit; verified evidence remains valid, but unsearched alternatives are unknown.'] if cycle['truncated'] else []
        r4 = self._result(4, cycle_hit, cycle['cycle'] or [], cutoff,
                          'Strictly chronological cycle observed.' if cycle_hit else 'No cycle found in the completed search.' if cycle_hit is False else 'Cycle search incomplete.', cycle_warnings)
        r4['search_truncated'] = cycle['truncated']
        r4['search_stats'] = {k: cycle[k] for k in ('edges_examined', 'anchors_examined', 'topology_links_examined', 'cache_hit')}
        layer = self.layers.find(account, cutoff, cfg['r5_max_examined_per_anchor'])
        layer_hit = True if layer['evidence'] else False if layer['complete'] else None
        layer_warnings = ['Some layer branches reached their limit; verified evidence remains valid, but unsearched alternatives are unknown.'] if layer['truncated'] else []
        r5 = self._result(5, layer_hit, layer['evidence'] or [], cutoff,
                          'A chronological chain has qualifying FIFO-estimated onward allocations.' if layer_hit else 'No qualifying chain found under the documented FIFO association.' if layer_hit is False else 'Layer search incomplete.', layer_warnings)
        r5['caveat'] = 'FIFO uses observed credits only and ignores unknown balances or missing transactions; allocations are associations, not proof that a credit funded a specific transfer.'
        r5['allocation_evidence'] = layer['allocations']
        r5['search_truncated'] = layer['truncated']
        r5['search_stats'] = {k: layer[k] for k in ('edges_examined', 'anchors_examined', 'allocation_events', 'cache_hit')}
        return [r4, r5]

    def _result(self, rule, hit, evidence, cutoff, reason, warnings=None):
        cfg = self.config
        durations = {1: cfg['r1_hours'], 2: cfg['r2_hours'], 3: cfg['r3_minutes'] / 60,
                     4: cfg['r4_hours'], 5: cfg['r5_hours'], 6: cfg['r6_days'] * 24,
                     7: cfg['r7_hours'], 8: cfg['r8_activation_hours']}
        times = [e['timestamp'] for e in evidence]
        return {'rule_id': f'R{rule}', 'hit': hit, 'status': 'NOT_EVALUABLE' if hit is None else 'HIT' if hit else 'NO_HIT',
                'severity': 'critical' if rule in (4, 5) else 'normal',
                'evaluated_window': {'observation_start': str(self.observation_start) if self.observation_start is not None else None,
                                     'cutoff': str(cutoff) if cutoff is not None else None,
                                     'duration_hours': durations[rule],
                                     'evidence_start': str(min(times)) if times else None,
                                     'evidence_end': str(max(times)) if times else None},
                'evidence_tx_ids': list(dict.fromkeys(e['tx_id'] for e in evidence)),
                'reason': reason, 'caveat': 'Observed associations are not proof of ownership or wrongdoing.',
                'warnings': list(self.warnings) + (warnings or [])}
