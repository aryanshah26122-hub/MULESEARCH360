"""Separate temporal graph-topology benchmark on labeled Elliptic transactions."""
import json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import precision_recall_curve, confusion_matrix

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE=ROOT/'benchmarks/elliptic/elliptic.zip'
RESULT=ROOT/'benchmarks/elliptic/results.json'

def topology_features(nodes,edges):
    """At each step count neighbors only at the current or earlier step.

    Same-step edges are assumed observable by the end of that timestep. No
    node labels or node identifiers enter the returned feature columns.
    """
    times=nodes.set_index('tx')['step']
    links=edges.copy();links['src_step']=links['src'].map(times);links['dst_step']=links['dst'].map(times)
    if links[['src_step','dst_step']].isna().any().any(): raise ValueError('Unknown edge endpoint')
    current=links[links.src_step==links.dst_step]
    prior=links[links.src_step<links.dst_step]
    x=nodes.copy().set_index('tx')
    x['incoming_same_step']=current.groupby('dst').size().reindex(x.index,fill_value=0)
    x['outgoing_same_step']=current.groupby('src').size().reindex(x.index,fill_value=0)
    x['incoming_earlier_step']=prior.groupby('dst').size().reindex(x.index,fill_value=0)
    return x.drop(columns=['step']).astype(float)

def evaluate(y,pred):
    tn,fp,fn,tp=confusion_matrix(y,pred,labels=[0,1]).ravel()
    return {'rows':len(y),'tp':int(tp),'tn':int(tn),'fp':int(fp),'fn':int(fn),
            'precision':float(tp/(tp+fp)) if tp+fp else 0.,'recall':float(tp/(tp+fn)) if tp+fn else 0.,
            'f1':float(2*tp/(2*tp+fp+fn)) if 2*tp+fp+fn else 0.,'false_alert_rate':float(fp/(fp+tn)) if fp+tn else 0.}

def run():
    with ZipFile(ARCHIVE) as z:
        directory='elliptic_bitcoin_dataset/'
        nodes=pd.read_csv(z.open(directory+'elliptic_txs_features.csv'),header=None,usecols=[0,1],names=['tx','step'])
        edges=pd.read_csv(z.open(directory+'elliptic_txs_edgelist.csv')).rename(columns={'txId1':'src','txId2':'dst'})
        labels=pd.read_csv(z.open(directory+'elliptic_txs_classes.csv')).rename(columns={'txId':'tx'})
    x=topology_features(nodes,edges); data=nodes.merge(labels,on='tx',validate='one_to_one').set_index('tx')
    labeled=data['class'].isin(['1','2']);train=labeled & data.step.le(34);val=labeled & data.step.between(35,42);test=labeled & data.step.ge(43)
    y=(data['class']=='1').astype(int)
    if any(y.loc[m].nunique()!=2 for m in [train,val,test]): raise ValueError('A temporal split lacks both classes')
    model=LGBMClassifier(n_estimators=120,num_leaves=7,learning_rate=.05,random_state=42,verbosity=-1,n_jobs=1)
    model.fit(x.loc[train],y.loc[train]);vp=model.predict_proba(x.loc[val])[:,1];tp=model.predict_proba(x.loc[test])[:,1]
    precision,recall,thresholds=precision_recall_curve(y.loc[val],vp)
    f=np.divide(2*precision*recall,precision+recall,out=np.zeros_like(precision),where=(precision+recall)!=0)
    threshold=float(thresholds[int(np.argmax(f[:-1]))])
    report={'dataset':'Elliptic Bitcoin transaction graph, separate from V2 and PaySim',
      'source':'https://www.kaggle.com/datasets/ellipticco/elliptic-data-set',
      'target':'Labeled transaction illicit (class 1) versus licit (class 2); unknown labels excluded from scoring.',
      'split':'timesteps 1-34 train, 35-42 validation, 43-49 test',
      'features':list(x.columns),'threshold_selected_on_validation':threshold,
      'training_labeled_rows':int(train.sum()),'validation':evaluate(y.loc[val],vp>=threshold),'test':evaluate(y.loc[test],tp>=threshold),
      'limitations':'Uses only graph degree features. Unknown-label nodes remain in the graph but not metric denominators. Same-timestep edges assumed known at end of each timestep; this is a transductive timestep graph, not transaction-arrival-time deployment. Labels are incomplete and nonrandom. Target and prevalence differ from V2 and PaySim; metrics are not directly comparable.'}
    RESULT.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
if __name__=='__main__':run()
