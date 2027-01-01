"""Pre-specified corroboration gate. No labels or scenario membership enter nominations."""
from backend.graph_intelligence import account_connections


def candidates(features, scores, graph):
    rows=[]
    for account,row in scores.iterrows():
        f=features.loc[account]; burst=float(f['tx_burst_zscore'])>=3; rapid=float(f['pass_through_60m'])>=.5
        hidden=any(not x['direct_transfer'] for x in account_connections(graph,account)['shared']) if burst else False
        reasons=[]
        if burst and rapid: reasons.append('activity burst and rapid pass-through')
        if burst and hidden: reasons.append('activity burst and hidden shared-entity connection')
        if bool(row['alert']) or reasons: rows.append({'account_id':account,'model_alert':bool(row['alert']),'score':float(row['risk_score']),'reasons':reasons})
    return rows


def measure(items, labels, splits):
    test=labels.loc[splits[splits=='test'].index]; selected={x['account_id'] for x in items}
    y=test.astype(int); p=y.index.isin(selected); tp=int(((y==1)&p).sum()); fp=int(((y==0)&p).sum()); fn=int(((y==1)&~p).sum());tn=int(((y==0)&~p).sum())
    return {'tp':tp,'fp':fp,'fn':fn,'tn':tn,'candidate_recall':tp/(tp+fn) if tp+fn else 0,'precision':tp/(tp+fp) if tp+fp else 0,'false_alert_rate':fp/(fp+tn) if fp+tn else 0,'false_alert_count':fp,'note':'Exploratory frozen-model OR fixed two-signal gate, defined after prior held-out results were already known and evaluated on that same synthetic split; it is not preregistered. Signals can be correlated; transductive graph visibility applies. One row per account.'}
