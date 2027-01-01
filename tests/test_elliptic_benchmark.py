import pandas as pd
from backend.benchmark_elliptic import topology_features

def test_elliptic_features_exclude_future_links_and_labels():
    nodes=pd.DataFrame({'tx':[1,2,3],'step':[1,1,2]})
    edges=pd.DataFrame({'src':[1,2,2],'dst':[2,3,1]})
    x=topology_features(nodes,edges)
    assert x.loc[2,'outgoing_same_step']==1
    assert x.loc[3,'incoming_earlier_step']==1
    assert 'tx' not in x.columns and 'step' not in x.columns
