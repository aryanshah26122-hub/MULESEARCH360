"""Create an isolated, varied-seed synthetic stress pack and score frozen V2 model."""
import json, os, subprocess, sys
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from backend.graph_intelligence import build_graph, graph_features
from backend.train_hybrid import metrics

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'results'/'stress_seed_2027'
DATA=DEST/'data'

def run():
    if DEST.exists(): raise RuntimeError(f'Refusing to overwrite existing stress pack: {DEST}')
    DATA.mkdir(parents=True)
    source=(ROOT/'backend/generate_data_v2.py').read_text(encoding='utf-8-sig')
    changes=[('SEED = 42','SEED = 2027'),('DATA = ROOT / "data_v2"',f'DATA = Path({str(DATA)!r})'),
             ('amount = rng.randint(10000, 20000)','amount = rng.randint(7000, 25000)'),
             ('amount = rng.randint(8000, 18000)','amount = rng.randint(6000, 23000)'),
             ('amount = rng.randint(15000, 40000)','amount = rng.randint(9000, 48000)'),
             ('30000 if group == 0','24000 if group == 0'),
             ('else rng.randint(12000, 30000)','else rng.randint(9000, 35000)'),
             ('2 + i * 3','2 + i * 4')]
    for old,new in changes:
        if old not in source: raise RuntimeError(f'Generator changed; cannot safely apply stress variation: {old}')
        source=source.replace(old,new)
    snapshot=DEST/'stress_generator.py'; snapshot.write_text(source,encoding='utf-8')
    subprocess.run([sys.executable,str(snapshot)],cwd=ROOT,check=True)
    env=os.environ.copy();env['MULETRACE_DATA_DIR']=str(DATA);env['PYTHONDONTWRITEBYTECODE']='1'
    subprocess.run([sys.executable,str(ROOT/'backend/features.py')],cwd=ROOT,env=env,check=True)
    bundle=joblib.load(ROOT/'models/hybrid.joblib')
    features=pd.read_csv(DATA/'account_features.csv'); graph=build_graph(DATA)
    gf=pd.DataFrame([{'account_id':a,**graph_features(graph,a)} for a in features.account_id])
    x=features.merge(gf,on='account_id',validate='one_to_one')
    inputs=x[bundle['columns']]
    if not np.isfinite(inputs.to_numpy()).all(): raise ValueError('Nonfinite stress features')
    score=bundle['model'].predict_proba(inputs)[:,1]
    # Frozen experiment currently has zero anomaly and rule weights.
    if tuple(bundle['weights']) != (1.,0.,0.): raise ValueError('Unexpected frozen mixture; do not change scoring silently')
    truth=pd.read_csv(DATA/'accounts.csv',usecols=['account_id','is_mule'])
    joined=x[['account_id']].merge(truth,on='account_id',validate='one_to_one')
    pred=(score>=bundle['threshold']).astype(int)
    report={'seed':2027,'synthetic_accounts':len(x),'positive_accounts':int(joined.is_mule.sum()),
            'method':'Frozen model, schema and threshold; no fitting or tuning on stress data',
            'variations':'Independent RNG seed; altered cycle, fan-in, fan-out and burst amount ranges and cycle/fan-out offsets.',
            'confusion_and_metrics':metrics(joined.is_mule,pred),
            'limitations':'Shares the V2 generator structure and many behavioral assumptions. Synthetic robustness evidence, not real-world or independent-generator validation.'}
    pd.DataFrame({'account_id':x.account_id,'score':score,'alert':pred}).to_csv(DEST/'scores.csv',index=False)
    (DEST/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))

if __name__=='__main__': run()
