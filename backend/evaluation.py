"""Local aggregate evaluation only. Never return group membership to investigators."""

def metrics_from_counts(tp, fp, fn, tn):
    """Rates use zero when their denominator is zero, including F1 and FDR."""
    if any(int(x) != x or x < 0 for x in (tp, fp, fn, tn)):
        raise ValueError('Confusion counts must be non-negative integers')
    tp, fp, fn, tn = map(int, (tp, fp, fn, tn))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {'precision': precision, 'recall': recall,
            'f1': 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
            'false_alert_rate': fp / (fp + tn) if fp + tn else 0.0,
            'false_positive_rate': fp / (fp + tn) if fp + tn else 0.0,
            'false_discovery_rate': fp / (fp + tp) if fp + tp else 0.0,
            'tp': tp, 'tn': tn, 'fp': fp, 'fn': fn}

def ring_recall(labels, predictions, split='test'):
    """Aggregate ring recovery; exclude groups crossing split or missing a prediction.

    labels: rows with account_id, is_mule and ring_id; predictions: account_id,
    split and alert. Ring labels are never included in the returned aggregate.
    Only rings touching the requested split are considered; a complete ring has
    every labeled member assigned to that split and one prediction per member.
    A complete ring is detected when at least half of its members are flagged.
    """
    if labels['account_id'].duplicated().any() or predictions['account_id'].duplicated().any():
        raise ValueError('Duplicate account IDs')
    members = labels[(labels['is_mule'] == 1) & labels['ring_id'].notna() & (labels['ring_id'].astype(str).str.strip() != '')]
    pred = predictions.set_index('account_id')
    evaluated = detected = incomplete = 0
    for _, group in members.groupby('ring_id'):
        ids = list(group['account_id'])
        available = pred.reindex(ids)
        if not available['split'].eq(split).any():
            continue
        if not available['split'].eq(split).all() or available['alert'].isna().any():
            incomplete += 1
            continue
        alerts=available['alert']
        if not alerts.isin([0, 1, False, True]).all():
            raise ValueError('Alerts must be binary')
        evaluated += 1
        detected += int(int(alerts.astype(int).sum()) * 2 >= len(ids))
    return {'split':split, 'detected_rings':detected, 'evaluated_rings':evaluated,
            'excluded_incomplete_rings':incomplete,
            'ring_recall':detected / evaluated if evaluated else None,
            'criterion':'At least 50% of all labeled members flagged',
            'incomplete_policy':'Exclude groups touching the split if any labeled member is missing, unscored or assigned elsewhere.',
            'note':'New aggregate from frozen V2 predictions; synthetic injected groups, full-graph transductive features, not independent real-world validation.'}


def frozen_aggregate_report(root):
    """Evaluate frozen V2 labels locally and return only aggregate metrics."""
    from pathlib import Path
    import pandas as pd
    from sklearn.metrics import average_precision_score
    root=Path(root)
    labels=pd.read_csv(root/'data_v2'/'accounts.csv',usecols=['account_id','is_mule','ring_id'])
    scores=pd.read_csv(root/'models'/'scores.csv',usecols=['account_id','split','alert','risk_score'])
    test=scores[scores['split']=='test'].merge(labels[['account_id','is_mule']],on='account_id',validate='one_to_one')
    ranked=test.sort_values('risk_score',ascending=False)
    return {'pr_auc':float(average_precision_score(test.is_mule,test.risk_score)),
            'top_50_precision':float(ranked.head(50).is_mule.mean()),
            'top_50_count':min(50,len(ranked)),
            'ring_recovery':ring_recall(labels,scores,split='test'),
            'note':'Frozen V2 synthetic held-out scores; uncalibrated full-graph transductive features. Previously reported any-member ring rate is historical and not used here.'}

if __name__ == '__main__':
    import json
    from pathlib import Path
    print(json.dumps(frozen_aggregate_report(Path(__file__).resolve().parents[1])))
