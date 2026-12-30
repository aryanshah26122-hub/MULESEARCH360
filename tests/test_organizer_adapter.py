import pandas as pd
import pytest
from backend.organizer_adapter import load_organizer_graph

def write_inputs(tmp_path, unknown=False):
    pd.DataFrame([{'id':'a'},{'id':'b'}]).to_csv(tmp_path/'accounts.csv',index=False)
    pd.DataFrame([{'id':'t1','from':'a','to':'missing' if unknown else 'b','amount':42,'timestamp':'2026-01-01T00:00:00Z'}]).to_csv(tmp_path/'transfers.csv',index=False)
    pd.DataFrame([{'device_id':'a','account_id':'a','first_seen':'2026-01-01'}]).to_csv(tmp_path/'devices.csv',index=False)
    pd.DataFrame([{'beneficiary_id':'b','account_id':'b','linked_at':'2026-01-01'}]).to_csv(tmp_path/'beneficiaries.csv',index=False)
    return {'accounts':{'account_id':'id'},'transfers':{'tx_id':'id','src_account':'from','dst_account':'to'}}

def test_adapter_mapping_namespace_and_no_scoring(tmp_path):
    result=load_organizer_graph(tmp_path,write_inputs(tmp_path))
    assert result['graph'].has_edge('account:a','account:b','t1')
    assert result['graph'].nodes['device:a']['kind']=='device'
    assert result['scoring_available'] is False

def test_adapter_rejects_unknown_accounts(tmp_path):
    with pytest.raises(ValueError, match='Unknown account'):
        load_organizer_graph(tmp_path,write_inputs(tmp_path,True))
