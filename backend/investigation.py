"""Load frozen synthetic investigation artifacts and explain observed evidence."""
from pathlib import Path
from threading import Lock
from collections.abc import Mapping
import json
import hashlib
import numpy as np
import pandas as pd
import joblib
from backend.graph_intelligence import build_graph, graph_features, account_connections, chronological_trails

ROOT = Path(__file__).resolve().parents[1]
DISCLAIMER = 'Human-review decision support only — not proof of wrongdoing. All prototype transaction data is synthetic.'

class TransactionLookup(Mapping):
    """Project existing indexed ledger records into the evidence API shape."""
    def __init__(self, positions, records):
        self.positions, self.records = positions, records

    def __getitem__(self, tx_id):
        row = self.records[self.positions[tx_id]]
        return {'tx_id': str(row['tx_id']), 'src_account': str(row['src_account']),
                'dst_account': str(row['dst_account']), 'amount': float(row['amount']),
                'timestamp': str(row['timestamp'])}

    def __iter__(self):
        return iter(self.positions)

    def __len__(self):
        return len(self.positions)


class Investigation:
    def __init__(self):
        data = ROOT / 'data_v2'
        freeze = json.loads((ROOT / 'models' / 'freeze.json').read_text(encoding='utf-8'))
        for name, expected in freeze['sha256'].items():
            actual = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            if actual != expected:
                raise RuntimeError(f'Frozen artifact changed: {name}')
        self.bundle = joblib.load(ROOT / 'models' / 'hybrid.joblib')
        if self.bundle['columns'] != freeze['feature_schema'] or list(self.bundle['weights']) != freeze['weights'] or self.bundle['threshold'] != freeze['threshold']:
            raise RuntimeError('Frozen model schema or scoring settings changed')
        self.transfers = pd.read_csv(data / 'transfers.csv')
        self.graph = build_graph(data, transfers=self.transfers)
        self.features = pd.read_csv(data / 'account_features.csv').set_index('account_id')
        self.scores = pd.read_csv(ROOT / 'models' / 'scores.csv').set_index('account_id')
        self.baseline = pd.read_csv(data / 'baseline_scores.csv').set_index('account_id')
        self.openings = pd.read_csv(data / 'balance_audit.csv').set_index('account_id')['opening_balance'].to_dict()
        # Pre-sort and index transfers once for O(1) lookup, trail, FIFO, and taint reuse.
        sorted_df = self.transfers.sort_values(['timestamp', 'tx_id'], kind='stable').reset_index(drop=True)
        self.transfers_sorted = self.transfers if sorted_df.equals(self.transfers) else sorted_df
        self.sorted_records = []
        self.sorted_times = []
        self.tx_pos_by_id = {}
        from collections import defaultdict
        out_idx = defaultdict(list)
        inc_idx = defaultdict(list)
        parsed_ts = pd.to_datetime(sorted_df['timestamp'])
        for idx, (row, ts) in enumerate(zip(sorted_df.to_dict('records'), parsed_ts)):
            tid = str(row['tx_id'])
            src = str(row['src_account'])
            dst = str(row['dst_account'])
            amt = float(row['amount'])
            ts_str = str(row['timestamp'])
            rec = {**row, 'tx_id': tid, 'src_account': src, 'dst_account': dst, '_ts': ts}
            self.sorted_records.append(rec)
            self.sorted_times.append(ts)
            self.tx_pos_by_id[tid] = idx
            ev = {'tx_id': tid, 'source': src, 'target': dst, 'timestamp': ts_str, 'amount': amt}
            out_idx[src].append((ts, ev))
            inc_idx[dst].append((ts, ev))
        self.tx_by_id = TransactionLookup(self.tx_pos_by_id, self.sorted_records)
        self.outgoing_index = {k: ([x[0] for x in v], v) for k, v in out_idx.items()}
        self.incoming_index = {k: ([x[0] for x in v], v) for k, v in inc_idx.items()}
        self.metrics = json.loads((ROOT / 'models' / 'evaluation.json').read_text())
        self.cycles = json.loads((ROOT / 'exports' / 'temporal_cycles_15m.json').read_text())

    def require(self, account):
        if account not in self.features.index:
            raise KeyError(account)

    def row(self, account):
        self.require(account)
        values = self.features.loc[account].to_dict()
        values.update(graph_features(self.graph, account))
        return pd.DataFrame([[values[c] for c in self.bundle['columns']]], columns=self.bundle['columns'])

    def evidence(self, account):
        row = self.row(account)
        x = row.iloc[0]
        prediction = float(self.bundle['model'].predict_proba(row)[0, 1])
        anomaly_raw = -float(self.bundle['anomaly'].score_samples(row)[0])
        anomaly_percentile = float(np.searchsorted(self.bundle['anomaly_reference'], anomaly_raw, side='right') / len(self.bundle['anomaly_reference']))
        # TreeExplainer delegates this model to LightGBM's native Tree SHAP
        # implementation; the last column is the expected raw margin.
        shap_row = self.bundle['model'].booster_.predict(row, pred_contrib=True, num_threads=1)[0]
        base = shap_row[-1]
        contributions = [{'feature': c, 'value': float(x[c]), 'contribution_log_odds': float(v)} for c,v in zip(row.columns, shap_row[:-1])]
        contributions.sort(key=lambda d: abs(d['contribution_log_odds']), reverse=True)
        suspicious, mitigating = [], []
        if x.pass_through_60m >= .5: suspicious.append({'signal':'pass_through_60m', 'value':float(x.pass_through_60m), 'reason':'At least half of eligible incoming value was matched to outgoing activity within one hour by the FIFO heuristic.'})
        if x.tx_burst_zscore >= 3: suspicious.append({'signal':'tx_burst_zscore','value':float(x.tx_burst_zscore),'reason':'Peak daily transaction count was at least three baseline standard-deviation units above the historical mean.'})
        if x.graph_hidden_neighbours > 0: suspicious.append({'signal':'hidden_connections','value':int(x.graph_hidden_neighbours),'reason':'Shared entities connect this account to accounts without an observed direct transfer; such links also occur legitimately.'})
        if x.stable_counterparty_ratio > 0: mitigating.append({'signal':'stable_counterparty_ratio','value':float(x.stable_counterparty_ratio),'reason':'Some recent activity involved historically observed counterparties; this does not establish legitimacy.'})
        if x.recurring_cadence_score > 0: mitigating.append({'signal':'recurring_cadence_score','value':float(x.recurring_cadence_score),'reason':'Some recent activity involved historically recurring counterparties.'})
        if x.pass_through_60m < .5: mitigating.append({'signal':'pass_through_60m','value':float(x.pass_through_60m),'reason':'The one-hour FIFO pass-through measure is below the corroborating rule threshold.'})
        links=account_connections(self.graph,account)
        relevant_cycles=[c for c in self.cycles['cycles'] if any(e['source']==account for e in c)]
        saved=self.scores.loc[account]
        if not np.isclose(prediction*100, float(saved.risk_score), atol=1e-7):
            raise ValueError('Frozen model prediction does not match saved scores')
        acct_tx = self.transfers[(self.transfers.src_account == account) | (self.transfers.dst_account == account)]
        time_range = None
        if not acct_tx.empty:
            time_range = {
                'start': str(acct_tx['timestamp'].min()),
                'end': str(acct_tx['timestamp'].max()),
                'transfer_count': int(len(acct_tx)),
            }
        return {'account_id':account, 'disclaimer':DISCLAIMER, 'score':prediction*100,
                'threshold':float(self.bundle['threshold'])*100, 'alert':bool(saved.alert),
                'split':str(saved['split']), 'baseline_alert':bool(self.baseline.loc[account].baseline_alert),
                'model':'Validation-selected LightGBM',
                'dataset_version':'data_v2 (synthetic, seed 42)',
                'model_version':'LightGBM frozen v1 (31 features, uncalibrated)',
                'investigation_time_range':time_range,
                'shap':{'scale':'raw LightGBM log-odds', 'base_value':float(base), 'contributions':contributions,
                        'note':'These contributions explain LightGBM only; anomaly and rules are separate.',
                        'limitations':'SHAP log-odds contributions explain the frozen LightGBM model output only; they are not percentages of fraud probability and do not establish causality.'},
                'anomaly':{'training_percentile':anomaly_percentile, 'note':'Isolation Forest percentile is independent corroboration, not an alert probability or score component.'},
                'suspicious_evidence':suspicious,'mitigating_evidence':mitigating,
                'graph':{'fan_in':links['fan_in'],'fan_out':links['fan_out'],'shared_entities':links['shared'], 'temporal_cycles_15m':relevant_cycles},
                'transactions':self.replay(account, limit=30)['transactions']}

    def replay(self, account, limit=100):
        self.require(account)
        tx=self.transfers_sorted
        tx=tx[(tx.src_account==account)|(tx.dst_account==account)]
        return {'account_id':account,'total':len(tx),'truncated':len(tx)>limit,'transactions':tx.tail(limit).to_dict(orient='records'), 'note':'Temporal sequence is not proof of fund attribution.'}

    def ego(self, account, limit=80):
        self.require(account)
        neighbors = set(self.graph.predecessors(account)) | set(self.graph.successors(account))
        shared = account_connections(self.graph, account)['shared']
        shared_entities = sorted({x['entity'] for x in shared})
        hidden_accounts = sorted({x['account'] for x in shared if not x['direct_transfer']})
        priority = list(dict.fromkeys(shared_entities + hidden_accounts + sorted(neighbors)))
        selected = [account] + [x for x in priority if x != account][:limit-1]
        sub = self.graph.subgraph(selected)
        nodes = [{'id':n, 'kind':d['kind']} for n,d in sub.nodes(data=True)]
        all_edges = sorted(sub.edges(keys=True, data=True), key=lambda e: (e[3].get('kind') != 'link', str(e[0]), str(e[1]), str(e[2])))
        edges = [{'id':str(k)+'|'+str(u)+'|'+str(v), 'source':u, 'target':v, **d} for u,v,k,d in all_edges[:400]]
        return {'account_id':account,'nodes':nodes,'edges':edges,'truncated':len(priority)>limit-1 or len(all_edges)>400,
                'note':'Graph edges are observed records, not accounting eligibility or proof of fund attribution. Canonical V2 has no status or reversal fields; completion is inferred from its synthetic ledger construction.'}

_instance = None
_instance_lock = Lock()

def get_investigation():
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = Investigation()
    return _instance
