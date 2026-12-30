import pandas as pd
from backend.benchmark_paysim import features, threshold_f1, result

def test_paysim_features_exclude_labels_ids_and_post_transaction_balances():
    row=pd.DataFrame([{'type':'TRANSFER','amount':100,'oldbalanceOrg':200,'oldbalanceDest':0,'isFraud':1,'nameOrig':'secret','newbalanceOrig':100}])
    x=features(row)
    assert 'type_TRANSFER' in x and x.loc[0,'type_TRANSFER']==1
    assert not {'isFraud','nameOrig','newbalanceOrig'} & set(x.columns)

def test_threshold_and_confusion_metrics():
    labels=[0,0,1,1]; scores=[.1,.2,.8,.9]; threshold=threshold_f1(labels,scores)
    metrics=result(labels,[s>=threshold for s in scores])
    assert metrics['tp']==2 and metrics['fp']==0 and metrics['f1']==1
