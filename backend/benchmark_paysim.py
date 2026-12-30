"""Separate PaySim transaction benchmark. Never uses or writes V2 artifacts."""
import json
import time
import zipfile
from pathlib import Path
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_recall_curve, confusion_matrix

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE=ROOT/'benchmarks/paysim/paysim_kaggle.zip'
RESULT=ROOT/'benchmarks/paysim/results.json'
CATEGORIES=['CASH_IN','CASH_OUT','DEBIT','PAYMENT','TRANSFER']
USE=['step','type','amount','oldbalanceOrg','oldbalanceDest','isFraud']
SEED=42

def features(df):
    x=pd.DataFrame(index=df.index)
    for col in ['amount','oldbalanceOrg','oldbalanceDest']:
        x['log_'+col]=np.log1p(df[col].clip(lower=0).astype(float))
    for name in CATEGORIES: x['type_'+name]=(df['type']==name).astype('int8')
    return x

def read_chunks(archive=ARCHIVE):
    with zipfile.ZipFile(archive) as z:
        members=[x for x in z.namelist() if x.lower().endswith('.csv')]
        if len(members)!=1: raise ValueError('Expected one PaySim CSV in the archive')
        with z.open(members[0]) as raw:
            yield from pd.read_csv(raw,usecols=USE,chunksize=200000)

def threshold_f1(y,score):
    p,r,t=precision_recall_curve(y,score)
    f=np.divide(2*p*r,p+r,out=np.zeros_like(p),where=(p+r)!=0)
    if not len(t): raise ValueError('No validation thresholds')
    i=int(np.argmax(f[:-1])); return float(t[i])

def result(y,pred):
    tn,fp,fn,tp=confusion_matrix(y,pred,labels=[0,1]).ravel()
    return {'rows':int(len(y)), 'positive':int(sum(y)), 'tp':int(tp),'tn':int(tn),'fp':int(fp),'fn':int(fn),
            'precision':float(tp/(tp+fp)) if tp+fp else 0.,'recall':float(tp/(tp+fn)) if tp+fn else 0.,
            'f1':float(2*tp/(2*tp+fp+fn)) if 2*tp+fp+fn else 0., 'false_alert_rate':float(fp/(fp+tn)) if fp+tn else 0.}

def run():
    start=time.perf_counter(); rng=np.random.default_rng(SEED); training=[]; validation=[]; testing=[]; train_population=0
    for df in read_chunks():
        if not df.isFraud.isin([0,1]).all(): raise ValueError('Invalid target')
        train=df[df.step<=499]; val=df[(df.step>=500)&(df.step<=599)]; test=df[df.step>=600]
        train_population+=len(train)
        keep=(train.isFraud.to_numpy()==1)|(rng.random(len(train))<.02)
        if len(train): training.append(train.loc[keep])
        if len(val): validation.append(val)
        if len(test): testing.append(test)
    train=pd.concat(training,ignore_index=True); val=pd.concat(validation,ignore_index=True); test=pd.concat(testing,ignore_index=True)
    if min(val.isFraud.sum(),test.isFraud.sum())==0 or train.isFraud.nunique()<2: raise ValueError('Insufficient positives in temporal splits')
    x=features(train); xv=features(val); xt=features(test)
    model=LGBMClassifier(n_estimators=100,num_leaves=15,learning_rate=.05,random_state=SEED,n_jobs=1,verbosity=-1)
    model.fit(x,train.isFraud); vp=model.predict_proba(xv)[:,1]; tp=model.predict_proba(xt)[:,1]
    threshold=threshold_f1(val.isFraud,vp)
    normal=x[train.isFraud.eq(0)].sample(n=min(20000,int(train.isFraud.eq(0).sum())),random_state=SEED)
    forest=IsolationForest(n_estimators=50,max_samples=256,random_state=SEED,n_jobs=1).fit(normal)
    av=-forest.score_samples(xv); at=-forest.score_samples(xt); ath=threshold_f1(val.isFraud,av)
    report={'dataset':'PaySim synthetic mobile-money transaction benchmark, separate from V2; not Indian UPI data',
      'source':'https://www.kaggle.com/datasets/ealaxi/paysim1','split':'chronological: train step <=499, validation 500-599, test >=600',
      'training_population':int(train_population),'training_sample_rows':int(len(train)),'training_positive_rows':int(train.isFraud.sum()),
      'training_sampling':'All positive training rows plus a seeded 2% sample of negatives; validation/test retain all rows. Scores are not calibrated probabilities.',
      'inputs':['type','amount','oldbalanceOrg','oldbalanceDest'], 'excluded':'account identifiers, target, isFlaggedFraud, post-transaction balances, and step as model input',
      'lightgbm':{'threshold_selected_on_validation':threshold,'validation':result(val.isFraud,vp>=threshold),'test':result(test.isFraud,tp>=threshold)},
      'isolation_forest':{'threshold_selected_on_validation':ath,'validation':result(val.isFraud,av>=ath),'test':result(test.isFraud,at>=ath)},
      'limitations':'Synthetic data, reused accounts across temporal splits and only transaction-level inputs; no device, beneficiary or minute-level claims. Threshold selection uses validation only.',
      'runtime_seconds':round(time.perf_counter()-start,3)}
    RESULT.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
if __name__=='__main__': run()
