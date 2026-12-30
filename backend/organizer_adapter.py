"""Read-only adapter for separately supplied organizer graph tables.

Column mapping is explicit: {table: {canonical_name: source_name}}. This
normalizes graph evidence only; the frozen V2 model is not applicable until a
separate compatibility and evaluation study has been performed.
"""
from pathlib import Path
import pandas as pd
import numpy as np
import networkx as nx

REQUIRED={'accounts':['account_id'], 'transfers':['tx_id','src_account','dst_account','amount','timestamp'], 'devices':['device_id','account_id','first_seen'], 'beneficiaries':['beneficiary_id','account_id','linked_at']}

def load_organizer_graph(directory, mapping=None):
    directory=Path(directory); mapping=mapping or {}; tables={}
    for name, required in REQUIRED.items():
        csv=directory/f'{name}.csv'; json_file=directory/f'{name}.json'
        if csv.exists(): table=pd.read_csv(csv, dtype={mapping.get(name,{}).get(k,k):str for k in required if k not in ('amount',)})
        elif json_file.exists(): table=pd.read_json(json_file,orient='records',dtype=False)
        else: raise ValueError(f'Missing {name}.csv or {name}.json')
        rename={source:canonical for canonical,source in mapping.get(name,{}).items()}
        table=table.rename(columns=rename)
        if table.columns.duplicated().any() or not set(required).issubset(table.columns): raise ValueError(f'Invalid {name} columns; required {required}')
        table=table[required].copy()
        if table.isna().any().any(): raise ValueError(f'Missing values in {name}')
        for col in required:
            if col!='amount': table[col]=table[col].astype(str).str.strip()
        if any(table[c].eq('').any() for c in required if c!='amount'): raise ValueError(f'Empty values in {name}')
        tables[name]=table
    a,t,d,b=(tables[x] for x in ('accounts','transfers','devices','beneficiaries'))
    if a.account_id.duplicated().any() or t.tx_id.duplicated().any(): raise ValueError('Duplicate account or transaction ID')
    ids=set(a.account_id)
    if not set(t.src_account).issubset(ids) or not set(t.dst_account).issubset(ids) or not set(d.account_id).issubset(ids) or not set(b.account_id).issubset(ids): raise ValueError('Unknown account reference')
    if (t.src_account==t.dst_account).any(): raise ValueError('Self transfer')
    t['amount']=pd.to_numeric(t.amount,errors='coerce')
    if not (np.isfinite(t.amount) & t.amount.gt(0)).all(): raise ValueError('Invalid amount')
    for table,col in [(t,'timestamp'),(d,'first_seen'),(b,'linked_at')]:
        parsed=pd.to_datetime(table[col],format='mixed',errors='coerce',utc=True)
        if parsed.isna().any(): raise ValueError(f'Invalid {col}')
        table[col]=parsed.dt.strftime('%Y-%m-%dT%H:%M:%SZ')
    graph=nx.MultiDiGraph()
    graph.add_nodes_from((x,{'kind':'account'}) for x in ids)
    # Namespace external identifiers so account, device and beneficiary IDs cannot collide.
    graph=nx.relabel_nodes(graph,{x:'account:'+x for x in ids})
    for r in t.itertuples(index=False): graph.add_edge('account:'+r.src_account,'account:'+r.dst_account,key=r.tx_id,kind='transfer',tx_id=r.tx_id,amount=float(r.amount),timestamp=r.timestamp)
    for table,col,kind,time in [(d,'device_id','device','first_seen'),(b,'beneficiary_id','beneficiary','linked_at')]:
        for r in table.to_dict('records'):
            node=kind+':'+r[col]; graph.add_node(node,kind=kind); graph.add_edge('account:'+r['account_id'],node,kind='link',timestamp=r[time])
    return {'tables':tables,'graph':graph,'scoring_available':False,'note':'External data is isolated; frozen V2 model compatibility has not been established.'}
