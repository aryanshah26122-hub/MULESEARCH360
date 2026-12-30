"""Reproducible transductive synthetic benchmark; test split is report-only."""
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.ensemble import IsolationForest
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from backend.graph_intelligence import build_graph, graph_features

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data_v2'
OUTPUT = ROOT / 'models'
SEED = 42


def metrics(y, prediction):
    tn, fp, fn, tp = confusion_matrix(y, prediction, labels=[0, 1]).ravel()
    return {'precision': precision_score(y, prediction, zero_division=0),
            'recall': recall_score(y, prediction, zero_division=0),
            'f1': f1_score(y, prediction, zero_division=0),
            'false_alert_rate': float(fp / (fp + tn)) if fp + tn else 0.,
            'tn': int(tn), 'fp': int(fp), 'fn': int(fn), 'tp': int(tp)}


def train():
    if (OUTPUT / 'freeze.json').exists():
        raise RuntimeError('Selected model is frozen; remove the freeze only for a separately authorised experiment.')
    feature_table = pd.read_csv(DATA / 'account_features.csv')
    accounts = pd.read_csv(DATA / 'accounts.csv', usecols=['account_id', 'is_mule'])
    split = pd.read_csv(DATA / 'evaluation_split.csv')
    graph = build_graph(DATA)
    graph_table = pd.DataFrame([{'account_id': a, **graph_features(graph, a)} for a in feature_table.account_id])
    table = feature_table.merge(graph_table, on='account_id', validate='one_to_one').merge(accounts, on='account_id', validate='one_to_one').merge(split, on='account_id', validate='one_to_one')
    columns = [c for c in table if c not in ('account_id', 'is_mule', 'split')]
    assert np.isfinite(table[columns].to_numpy()).all()
    train_idx = table['split'].eq('train'); val_idx = table['split'].eq('validation'); test_idx = table['split'].eq('test')
    y = table.is_mule.astype(int)

    def fit_experiment(cols):
        X = table[cols]
        anomaly = IsolationForest(n_estimators=100, random_state=SEED, n_jobs=1).fit(X.loc[train_idx])
        train_anomaly = np.sort(-anomaly.score_samples(X.loc[train_idx]))
        anomaly_score = np.searchsorted(train_anomaly, -anomaly.score_samples(X), side='right') / len(train_anomaly)
        # Rules use fixed feature-based quantities; thresholds and mixture are validation-selected.
        rule = ((table.pass_through_60m >= .5).astype(float) + (table.tx_burst_zscore >= 3).astype(float) + (table.graph_hidden_neighbours > 0).astype(float)) / 3
        best = None
        for leaves in (7, 15):
            model = LGBMClassifier(n_estimators=120, num_leaves=leaves, learning_rate=.05, random_state=SEED, verbosity=-1, n_jobs=1)
            model.fit(X.loc[train_idx], y.loc[train_idx])
            supervised = model.predict_proba(X)[:, 1]
            for weights in ((1.,0.,0.),(.7,.2,.1),(.5,.3,.2)):
                scores = weights[0]*supervised + weights[1]*anomaly_score + weights[2]*rule
                for threshold in np.linspace(.05,.95,91):
                    value = f1_score(y.loc[val_idx], (scores[val_idx] >= threshold).astype(int), zero_division=0)
                    candidate = (value, threshold, weights, model, scores)
                    if best is None or candidate[:2] > best[:2]: best = candidate
        value, threshold, weights, model, scores = best
        pred = (scores >= threshold).astype(int)
        return {'model': model, 'anomaly': anomaly, 'anomaly_reference': train_anomaly,
                'columns': cols, 'weights': weights, 'threshold': threshold,
                'validation': metrics(y.loc[val_idx], pred[val_idx]),
                'test': metrics(y.loc[test_idx], pred[test_idx]), 'scores': scores, 'predictions': pred}

    main = fit_experiment(columns)
    # Remove strong synthetic velocity/burst features for a transparent sensitivity check.
    removed = [c for c in columns if c.startswith(('pass_through_', 'tx_burst_', 'volume_burst_'))]
    # Rule components must also exclude the ablated signals.
    # The model ablation below reports supervised-only performance instead of a hybrid.
    ablated_cols = [c for c in columns if c not in removed]
    ablated = LGBMClassifier(n_estimators=120, num_leaves=7, learning_rate=.05, random_state=SEED, verbosity=-1, n_jobs=1)
    ablated.fit(table.loc[train_idx, ablated_cols], y.loc[train_idx])
    ap = ablated.predict_proba(table[ablated_cols])[:,1]
    at = max(np.linspace(.05,.95,91), key=lambda t: (f1_score(y.loc[val_idx], (ap[val_idx]>=t).astype(int), zero_division=0), t))
    baseline = pd.read_csv(DATA / 'baseline_scores.csv')
    actual = table[['account_id','is_mule','split']].merge(baseline[['account_id','baseline_alert']],on='account_id',validate='one_to_one')
    transfer = pd.read_csv(DATA / 'transfers.csv', usecols=['src_account','dst_account'])
    split_map = split.set_index('account_id')['split']
    cross = split_map.reindex(transfer.src_account).to_numpy() != split_map.reindex(transfer.dst_account).to_numpy()
    entity_audit = {}
    for filename, entity in [('devices.csv', 'device_id'), ('beneficiaries.csv', 'beneficiary_id')]:
        links = pd.read_csv(DATA / filename, usecols=[entity, 'account_id'])
        links['split'] = links['account_id'].map(split_map)
        split_counts = links.groupby(entity)['split'].nunique()
        entity_audit[entity] = {'total_entities': int(len(split_counts)),
                                'cross_split_entities': int((split_counts > 1).sum())}
    report = {'entity_split_dependencies': entity_audit, 'evaluation': 'Synthetic ring-grouped held-out test; full-graph transductive features',
              'validation_selected_weights': main['weights'], 'validation_selected_threshold': main['threshold'],
              'validation': main['validation'], 'test': main['test'],
              'baseline_test': metrics(actual.loc[test_idx,'is_mule'], actual.loc[test_idx,'baseline_alert']),
              'cross_split_transfer_edges': int(cross.sum()), 'total_transfer_edges': len(transfer),
              'ablation': {'removed': removed, 'method': 'supervised-only model, threshold selected on validation', 'threshold': float(at),
                           'test': metrics(y.loc[test_idx], (ap[test_idx] >= at).astype(int))}}
    OUTPUT.mkdir(exist_ok=True)
    joblib.dump({k:v for k,v in main.items() if k not in ('scores','predictions','validation','test')}, OUTPUT / 'hybrid.joblib')
    (OUTPUT / 'evaluation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    pd.DataFrame({'account_id':table.account_id, 'split':table.split, 'risk_score':main['scores']*100, 'alert':main['predictions']}).to_csv(OUTPUT / 'scores.csv',index=False)
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    train()
