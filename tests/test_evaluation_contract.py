import os
import subprocess
import sys
from pathlib import Path
import pytest
import pandas as pd
from backend.evaluation import metrics_from_counts, ring_recall

ROOT = Path(__file__).resolve().parents[1]

def test_exact_confusion_fixture():
    m=metrics_from_counts(8,2,4,86)
    assert m['precision']==pytest.approx(.8)
    assert m['recall']==pytest.approx(2/3)
    assert m['false_alert_rate']==pytest.approx(2/88)
    assert m['false_positive_rate']==pytest.approx(2/88)
    assert m['false_discovery_rate']==pytest.approx(.2)
    assert m['f1']==pytest.approx(8/11)

def test_zero_denominators_and_invalid_counts():
    m=metrics_from_counts(0,0,0,0)
    assert all(m[k]==0 for k in ('precision','recall','f1','false_alert_rate','false_discovery_rate'))
    assert metrics_from_counts(0,0,4,86)['false_discovery_rate']==0
    with pytest.raises(ValueError): metrics_from_counts(-1,0,0,0)

def test_ring_threshold_and_incomplete_policy():
    labels=pd.DataFrame([{'account_id':f'{g}{i}','is_mule':1,'ring_id':g} for g in ['below','equal','above','partial','outside'] for i in range(4)])
    predictions=pd.DataFrame([{'account_id':f'{g}{i}','split':('train' if g=='outside' or (g=='partial' and i==3) else 'test'),'alert':i < {'below':1,'equal':2,'above':3,'partial':3,'outside':4}[g]} for g in ['below','equal','above','partial','outside'] for i in range(4)])
    r=ring_recall(labels,predictions)
    assert (r['detected_rings'],r['evaluated_rings'],r['excluded_incomplete_rings'])==(2,3,1)
    assert r['ring_recall']==pytest.approx(2/3)
    assert 'equal' not in str(r) and 'partial0' not in str(r)

def test_empty_rings_and_missing_prediction():
    labels=pd.DataFrame([{'account_id':'a','is_mule':1,'ring_id':'r'},{'account_id':'b','is_mule':1,'ring_id':'r'}])
    pred=pd.DataFrame([{'account_id':'a','split':'test','alert':True}])
    r=ring_recall(labels,pred);assert r['evaluated_rings']==0 and r['excluded_incomplete_rings']==1 and r['ring_recall'] is None

def test_imports_do_not_read_missing_inputs_or_generate_outputs(tmp_path):
    env=os.environ.copy();env['PYTHONDONTWRITEBYTECODE']='1';env['MULETRACE_DATA_DIR']=str(tmp_path);env['PYTHONPATH']=str(ROOT)
    result=subprocess.run([sys.executable,'-c','import backend.features, backend.rules, backend.run_pipeline; print("imports safe")'],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0, result.stderr
    assert result.stdout.strip()=='imports safe'
    assert not list(tmp_path.iterdir())
