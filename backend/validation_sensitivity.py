"""Validation-only sensitivity study; does not refit the frozen selected model."""
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import f1_score
from backend.graph_intelligence import build_graph, graph_features
from backend.train_hybrid import metrics
ROOT=Path(__file__).resolve().parents[1]

def run():
    data=ROOT/'data_v2'; bundle=joblib.load(ROOT/'models/hybrid.joblib')
    f=pd.read_csv(data/'account_features.csv'); g=build_graph(data)
    graph=pd.DataFrame([{'account_id':a,**graph_features(g,a)} for a in f.account_id])
    t=f.merge(graph,on='account_id',validate='one_to_one').merge(pd.read_csv(data/'accounts.csv',usecols=['account_id','is_mule']),on='account_id',validate='one_to_one').merge(pd.read_csv(data/'evaluation_split.csv'),on='account_id',validate='one_to_one')
    cols=bundle['columns']; tr=t['split'].eq('train'); va=t['split'].eq('validation'); X=t[cols]; y=t.is_mule
    p=bundle['model'].predict_proba(X)[:,1]
    anomaly=np.searchsorted(bundle['anomaly_reference'],-bundle['anomaly'].score_samples(X),side='right')/len(bundle['anomaly_reference'])
    rule=((t.pass_through_60m>=.5).astype(float)+(t.tx_burst_zscore>=3).astype(float)+(t.graph_hidden_neighbours>0).astype(float))/3
    blends=[]
    for w in [(1.,0.,0.),(.7,.2,.1),(.5,.3,.2)]:
        v=w[0]*p+w[1]*anomaly+w[2]*rule
        threshold=max(np.linspace(.05,.95,91),key=lambda z:(f1_score(y[va],(v[va]>=z).astype(int),zero_division=0),z))
        blends.append({'weights':w,'threshold':float(threshold),'validation':metrics(y[va],(v[va]>=threshold).astype(int))})
    removed=[c for c in cols if c.startswith(('pass_through_','tx_burst_','volume_burst_'))]
    keep=[c for c in cols if c not in removed]
    ablation=LGBMClassifier(n_estimators=120,num_leaves=7,learning_rate=.05,random_state=42,verbosity=-1,n_jobs=1)
    ablation.fit(X.loc[tr,keep],y[tr]); ap=ablation.predict_proba(X.loc[va,keep])[:,1]
    threshold=max(np.linspace(.05,.95,91),key=lambda z:(f1_score(y[va],(ap>=z).astype(int),zero_division=0),z))
    result={'method':'Train/validation only; frozen selected model unchanged', 'candidate_mixtures':blends,
            'ablation':{'removed':removed,'threshold':float(threshold),'validation':metrics(y[va],(ap>=threshold).astype(int)), 'caveat':'Separate LightGBM fitted on training data; sensitivity, not causal importance.'}}
    (ROOT/'models/sensitivity_latest.json').write_text(json.dumps(result,indent=2),encoding='utf-8'); print(json.dumps(result,indent=2))
if __name__=='__main__': run()
