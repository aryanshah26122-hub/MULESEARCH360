"""Verify frozen experiment artifacts and the unchanged existing PaySim report."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
EXPECTED_FREEZE='e01b35a13bf2d17bce0833fcb0f76b0d1bf0173809ad81348f61365336a7846a'
EXPECTED_PAYSIM='393f1cded738ad2d48c599ae6a3ba257abab26c4021fce90d66a4a01b3cd4274'

def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def verify():
    freeze_path=ROOT/'models/freeze.json';freeze_hash=digest(freeze_path)
    if freeze_hash!=EXPECTED_FREEZE: raise ValueError('Freeze manifest differs from the baseline')
    freeze=json.loads(freeze_path.read_text(encoding='utf-8'))
    mismatches=[name for name,value in freeze['sha256'].items() if digest(ROOT/name)!=value]
    paysim_hash=digest(ROOT/'benchmarks/paysim/results.json')
    if paysim_hash!=EXPECTED_PAYSIM: mismatches.append('benchmarks/paysim/results.json')
    if mismatches: raise ValueError(f'Frozen artifact mismatch: {mismatches}')
    return {'status':'matched','frozen_manifest_sha256':freeze_hash,'frozen_artifact_count':len(freeze['sha256']),'paysim_report_sha256':paysim_hash,'mismatches':mismatches}

if __name__=='__main__':
    result=verify();out=ROOT/'results/technical_quality/integrity.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
