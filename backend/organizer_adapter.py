"""Read-only adapter for separately supplied organizer graph tables.

Column mapping is explicit: {table: {canonical_name: source_name}}. This
normalizes graph evidence only; the frozen V2 model is not applicable until a
separate compatibility and evaluation study has been performed.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid
import pandas as pd
import numpy as np
import networkx as nx

REQUIRED={'accounts':['account_id'], 'transfers':['tx_id','src_account','dst_account','amount','timestamp'], 'devices':['device_id','account_id','first_seen'], 'beneficiaries':['beneficiary_id','account_id','linked_at']}
DEFAULT_SCHEMA_MAP_PATH=Path(__file__).resolve().parent.parent/'config'/'schema_map.yaml'
EXPLICIT_WARNINGS=[
    'This is external organizer data.',
    'The frozen V2 model has not been validated on this dataset.',
    'Model scoring is unavailable.',
    'Results are graph evidence only.',
    'Any graph association is not proof of wrongdoing.',
]

def load_schema_mapping(config_path=DEFAULT_SCHEMA_MAP_PATH):
    path=Path(config_path)
    if not path.exists():
        raise ValueError(f'Missing schema mapping configuration: {path}')
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
    except Exception as exc:
        raise ValueError(f'Invalid schema mapping configuration {path}: {exc}') from exc
    if not isinstance(data, dict):
        raise ValueError('Schema mapping configuration must be a JSON object')
    missing_tables=[t for t in REQUIRED if t not in data]
    if missing_tables:
        raise ValueError(f'Schema mapping missing tables: {missing_tables}')
    for table, required_cols in REQUIRED.items():
        table_map=data.get(table)
        if not isinstance(table_map, dict):
            raise ValueError(f'Schema mapping for {table} must be an object')
        missing_cols=[c for c in required_cols if c not in table_map]
        if missing_cols:
            raise ValueError(f'Schema mapping for {table} missing columns: {missing_cols}')
        sources=[]
        for canonical, source in table_map.items():
            if not isinstance(canonical, str) or not isinstance(source, str) or not canonical.strip() or not source.strip():
                raise ValueError(f'Schema mapping for {table} must map non-empty strings')
            sources.append(source.strip())
        if len(sources)!=len(set(sources)):
            raise ValueError(f'Schema mapping for {table} contains duplicate source columns')
    return data

def _validate_explicit_mapping(mapping):
    if not isinstance(mapping, dict):
        raise ValueError('Explicit mapping must be a dictionary')
    for table, table_map in mapping.items():
        if not isinstance(table_map, dict):
            raise ValueError(f'Explicit mapping for {table} must be a dictionary')
        sources=[str(s).strip() for s in table_map.values()]
        if any(not s for s in sources):
            raise ValueError(f'Explicit mapping for {table} contains empty source column name')
        if len(sources)!=len(set(sources)):
            raise ValueError(f'Explicit mapping for {table} contains duplicate source columns')
    return mapping

def load_organizer_graph(directory, mapping=None, config_path=DEFAULT_SCHEMA_MAP_PATH):
    directory=Path(directory)
    if mapping is None:
        mapping=load_schema_mapping(config_path)
    else:
        mapping=_validate_explicit_mapping(mapping)
    tables={}
    input_files={}
    fingerprints={}
    for name, required in REQUIRED.items():
        csv=directory/f'{name}.csv'; json_file=directory/f'{name}.json'
        if csv.exists():
            file_path=csv
            fingerprints[name]=hashlib.sha256(file_path.read_bytes()).hexdigest()
            input_files[name]=file_path.name
            try:
                table=pd.read_csv(csv, dtype={mapping.get(name,{}).get(k,k):str for k in required if k not in ('amount',)})
            except Exception as exc:
                raise ValueError(f'Malformed {name} file ({file_path.name}): {exc}') from exc
        elif json_file.exists():
            file_path=json_file
            fingerprints[name]=hashlib.sha256(file_path.read_bytes()).hexdigest()
            input_files[name]=file_path.name
            try:
                table=pd.read_json(json_file,orient='records',dtype=False)
            except Exception as exc:
                raise ValueError(f'Malformed {name} file ({file_path.name}): {exc}') from exc
        else:
            raise ValueError(f'Missing {name}.csv or {name}.json')
        rename={source:canonical for canonical,source in mapping.get(name,{}).items()}
        table=table.rename(columns=rename)
        if table.columns.duplicated().any() or not set(required).issubset(table.columns): raise ValueError(f'Invalid {name} columns; required {required}')
        table=table[required].copy()
        if name in ('accounts','transfers') and table.empty:
            raise ValueError(f'Empty {name} table')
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
    run_id=f'org-{uuid.uuid4().hex[:12]}'
    created_at=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    row_counts={name:int(len(df)) for name,df in tables.items()}
    graph_counts={'nodes':int(graph.number_of_nodes()),'edges':int(graph.number_of_edges())}
    return {
        'run_id':run_id,
        'created_at':created_at,
        'input_files':input_files,
        'fingerprints':fingerprints,
        'row_counts':row_counts,
        'graph_counts':graph_counts,
        'validation':{'status':'valid','errors':[]},
        'warnings':list(EXPLICIT_WARNINGS),
        'tables':tables,
        'graph':graph,
        'scoring_available':False,
        'note':'External data is isolated; frozen V2 model compatibility has not been established.',
    }
