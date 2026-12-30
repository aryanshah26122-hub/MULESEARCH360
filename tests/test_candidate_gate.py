import networkx as nx
import pandas as pd
from backend.candidate_gate import candidates,measure


def test_gate_uses_corroboration_and_deduplicates():
    graph=nx.MultiDiGraph(); graph.add_nodes_from([('a',{'kind':'account'}),('b',{'kind':'account'}),('d',{'kind':'device'})]);graph.add_edge('a','d',kind='link');graph.add_edge('b','d',kind='link')
    features=pd.DataFrame([{'id':'a','tx_burst_zscore':3,'pass_through_60m':.5},{'id':'b','tx_burst_zscore':0,'pass_through_60m':0}]).set_index('id')
    scores=pd.DataFrame([{'id':'a','alert':0,'risk_score':1},{'id':'b','alert':1,'risk_score':99}]).set_index('id')
    rows=candidates(features,scores,graph);assert len(rows)==2 and len(next(x for x in rows if x['account_id']=='a')['reasons'])==2
    m=measure(rows,pd.Series({'a':0,'b':1}),pd.Series({'a':'test','b':'test'}));assert m['tp']==1 and m['fp']==1 and m['candidate_recall']==1
