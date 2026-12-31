import hashlib
import json
import pandas as pd
import pytest
from backend.organizer_adapter import load_organizer_graph

def write_inputs(tmp_path, unknown=False):
    pd.DataFrame([{'id':'a'},{'id':'b'}]).to_csv(tmp_path/'accounts.csv',index=False)
    pd.DataFrame([{'id':'t1','from':'a','to':'missing' if unknown else 'b','amount':42,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    pd.DataFrame([{'device_id':'a','account_id':'a','first_seen':'2026-01-01'}]).to_csv(tmp_path/'devices.csv',index=False)
    pd.DataFrame([{'beneficiary_id':'b','account_id':'b','linked_at':'2026-01-01'}]).to_csv(tmp_path/'beneficiaries.csv',index=False)
    return {'accounts':{'account_id':'id'},'transfers':{'tx_id':'id','src_account':'from','dst_account':'to'}}

def write_canonical_inputs(tmp_path):
    pd.DataFrame([{'account_id':'a'},{'account_id':'b'}]).to_csv(tmp_path/'accounts.csv',index=False)
    pd.DataFrame([{'tx_id':'t1','src_account':'a','dst_account':'b','amount':42.5,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    pd.DataFrame([{'device_id':'d1','account_id':'a','first_seen':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'devices.csv',index=False)
    pd.DataFrame([{'beneficiary_id':'ben1','account_id':'b','linked_at':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'beneficiaries.csv',index=False)

def test_adapter_mapping_namespace_and_no_scoring(tmp_path):
    result=load_organizer_graph(tmp_path,write_inputs(tmp_path))
    assert result['graph'].has_edge('account:a','account:b','t1')
    assert result['graph'].nodes['device:a']['kind']=='device'
    assert result['scoring_available'] is False

def test_adapter_rejects_unknown_accounts(tmp_path):
    with pytest.raises(ValueError, match='Unknown account'):
        load_organizer_graph(tmp_path,write_inputs(tmp_path,True))

def test_auto_loads_default_schema_map(tmp_path):
    write_canonical_inputs(tmp_path)
    result=load_organizer_graph(tmp_path)
    assert result['graph'].has_edge('account:a','account:b','t1')
    assert result['scoring_available'] is False
    assert result['validation']['status']=='valid'
    assert len(result['warnings'])>=5

def test_invalid_schema_config_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    bad_cfg=tmp_path/'bad_map.yaml'
    bad_cfg.write_text('{"accounts": {"account_id": "account_id"}}', encoding='utf-8')
    with pytest.raises(ValueError, match='Schema mapping missing tables'):
        load_organizer_graph(tmp_path, config_path=bad_cfg)

def test_missing_table_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    (tmp_path/'devices.csv').unlink()
    with pytest.raises(ValueError, match='Missing devices'):
        load_organizer_graph(tmp_path)

def test_missing_required_columns_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'wrong_col':'a'}]).to_csv(tmp_path/'accounts.csv',index=False)
    with pytest.raises(ValueError, match='Invalid accounts columns'):
        load_organizer_graph(tmp_path)

def test_duplicate_account_ids_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'account_id':'a'},{'account_id':'a'}]).to_csv(tmp_path/'accounts.csv',index=False)
    with pytest.raises(ValueError, match='Duplicate account or transaction ID'):
        load_organizer_graph(tmp_path)

def test_duplicate_tx_ids_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([
        {'tx_id':'t1','src_account':'a','dst_account':'b','amount':10,'timestamp':'2026-01-01T00:00:00Z'},
        {'tx_id':'t1','src_account':'b','dst_account':'a','amount':20,'timestamp':'2026-01-01T01:00:00Z'},
    ]).to_csv(tmp_path/'transfers.csv',index=False)
    with pytest.raises(ValueError, match='Duplicate account or transaction ID'):
        load_organizer_graph(tmp_path)

def test_self_transfer_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'tx_id':'t1','src_account':'a','dst_account':'a','amount':10,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    with pytest.raises(ValueError, match='Self transfer'):
        load_organizer_graph(tmp_path)

@pytest.mark.parametrize('bad_amount', [0, -5, 'not_a_number', float('inf')])
def test_invalid_or_non_positive_amount_rejected(tmp_path, bad_amount):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'tx_id':'t1','src_account':'a','dst_account':'b','amount':bad_amount,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    with pytest.raises(ValueError, match='Invalid amount'):
        load_organizer_graph(tmp_path)

def test_invalid_timestamp_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'tx_id':'t1','src_account':'a','dst_account':'b','amount':10,'timestamp':'not-a-date'}]).to_csv(tmp_path/'transfers.csv',index=False)
    with pytest.raises(ValueError, match='Invalid timestamp'):
        load_organizer_graph(tmp_path)

def test_missing_values_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'account_id':'a'},{'account_id':None}]).to_csv(tmp_path/'accounts.csv',index=False)
    with pytest.raises(ValueError, match='Missing values in accounts'):
        load_organizer_graph(tmp_path)

def test_empty_identifiers_rejected(tmp_path):
    write_canonical_inputs(tmp_path)
    pd.DataFrame([{'tx_id':'   ','src_account':'a','dst_account':'b','amount':10,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    with pytest.raises(ValueError, match='Empty values in transfers'):
        load_organizer_graph(tmp_path)

def test_sha256_fingerprints_and_provenance(tmp_path):
    write_canonical_inputs(tmp_path)
    res1=load_organizer_graph(tmp_path)
    res2=load_organizer_graph(tmp_path)
    expected_acc_hash=hashlib.sha256((tmp_path/'accounts.csv').read_bytes()).hexdigest()
    assert res1['fingerprints']['accounts']==expected_acc_hash
    assert res1['input_files']=={
        'accounts':'accounts.csv',
        'transfers':'transfers.csv',
        'devices':'devices.csv',
        'beneficiaries':'beneficiaries.csv',
    }
    assert res1['run_id'].startswith('org-')
    assert res1['run_id']!=res2['run_id']
    assert res1['created_at'].endswith('Z')

def test_row_and_graph_counts_and_isolation(tmp_path):
    write_canonical_inputs(tmp_path)
    res=load_organizer_graph(tmp_path)
    assert res['row_counts']=={'accounts':2,'transfers':1,'devices':1,'beneficiaries':1}
    # 2 accounts + 1 device + 1 beneficiary = 4 nodes; 1 transfer + 1 device link + 1 beneficiary link = 3 edges
    assert res['graph_counts']=={'nodes':4,'edges':3}
    assert res['scoring_available'] is False
    assert 'external' in res['note'].lower() or 'isolated' in res['note'].lower()
