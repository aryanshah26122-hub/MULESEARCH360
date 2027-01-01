import json
from pathlib import Path
import joblib
import pandas as pd
from backend.train_hybrid import metrics

ROOT = Path(__file__).resolve().parents[1]

def test_saved_model_has_no_label_or_identifier_inputs():
    model = joblib.load(ROOT / 'models/hybrid.joblib')
    assert not {'account_id', 'is_mule', 'ring_id', 'split'} & set(model['columns'])
    assert len(model['anomaly_reference']) == 600
    assert model['threshold'] >= 0 and model['threshold'] <= 1

def test_saved_metrics_match_held_out_predictions():
    scores = pd.read_csv(ROOT / 'models/scores.csv')
    labels = pd.read_csv(ROOT / 'data_v2/accounts.csv', usecols=['account_id','is_mule'])
    actual = scores.merge(labels, on='account_id', validate='one_to_one').query("split == 'test'")
    report = json.loads((ROOT / 'models/evaluation.json').read_text())
    assert len(actual) == 200
    assert actual.risk_score.between(0,100).all()
    assert metrics(actual.is_mule, actual.alert) == report['test']
    assert report['entity_split_dependencies']['device_id']['cross_split_entities'] > 0
    assert report['entity_split_dependencies']['beneficiary_id']['cross_split_entities'] > 0
