"""Configuration and input boundary for the independent Step 4 rules.

This module does not alter the frozen model feature pipeline. V2's inferred
completion applies only to verified canonical files loaded by this module.
"""
import json
import math
from pathlib import Path
import pandas as pd

from backend.verify_integrity import digest, EXPECTED_FREEZE

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ('accounts.csv', 'transfers.csv', 'devices.csv', 'beneficiaries.csv',
             'scenario_manifest.json', 'balance_audit.csv')
V2_WARNING = ('V2 contains no status or reversal fields; completion is inferred '
              'from its synthetic ledger construction. This is a Step 4 rule-only assumption.')


def load_config(path=None):
    # JSON is a valid subset of YAML 1.2, avoiding an extra runtime dependency.
    config = json.loads(Path(path or ROOT / 'config' / 'rules.yaml').read_text(encoding='utf-8-sig'))
    defaults = {'schema_version', 'alert_threshold', 'candidate_threshold', 'r1_min_senders', 'r1_hours',
                'r1_forward_ratio', 'r2_min_recipients', 'r2_hours', 'r3_ratio', 'r3_minutes',
                'r4_min_edges', 'r4_max_edges', 'r4_hours', 'r4_max_examined_per_anchor',
                'r5_min_edges', 'r5_forward_ratio', 'r5_hours', 'r5_max_examined_per_anchor',
                'r6_min_accounts', 'r6_days', 'r7_limit_paise', 'r7_min_count', 'r7_hours',
                'r7_min_ratio', 'r7_max_ratio', 'r8_inactivity_days', 'r8_new_account_days',
                'r8_baseline_days', 'r8_activation_hours', 'r8_multiplier',
                'r4_neighbourhood_edge_limit', 'r5_neighbourhood_edge_limit'}
    if set(config) != defaults or config['schema_version'] != 1:
        raise ValueError('Invalid or incomplete rule configuration')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in config.values()):
        raise ValueError('Rule configuration must contain numeric values')
    integer_keys = [k for k in config if k.endswith(('_edges', '_senders', '_recipients', '_accounts', '_count', '_paise', '_anchor', '_limit')) or k == 'schema_version']
    if any(not isinstance(config[k], int) for k in integer_keys):
        raise ValueError('Discrete rule limits must be integers')
    if not (0 <= config['candidate_threshold'] <= config['alert_threshold'] <= 1):
        raise ValueError('Invalid risk thresholds')
    if any(not 0 < config[k] <= 1 for k in ('r1_forward_ratio','r3_ratio','r5_forward_ratio','r7_min_ratio','r7_max_ratio')):
        raise ValueError('Invalid rule ratio')
    if config['r7_min_ratio'] > config['r7_max_ratio']:
        raise ValueError('Invalid structuring range')
    if not 3 <= config['r4_min_edges'] <= config['r4_max_edges'] <= 6 or config['r4_hours'] > 72:
        raise ValueError('Invalid cycle limits')
    if any(v <= 0 for k, v in config.items() if k not in ('candidate_threshold',)):
        raise ValueError('Rule limits must be positive')
    return config


def load_verified_v2(root=ROOT):
    """Read canonical V2 only after checking all six frozen file fingerprints.

    Callers cannot extend this exception to a caller-supplied transaction frame.
    """
    root = Path(root)
    freeze_path = root / 'models' / 'freeze.json'
    if digest(freeze_path) != EXPECTED_FREEZE:
        raise ValueError('Freeze manifest does not match the verified baseline')
    freeze = json.loads(freeze_path.read_text(encoding='utf-8'))
    data = {}
    for filename in CANONICAL:
        relative = 'data_v2/' + filename
        path = root / relative
        if relative not in freeze['sha256'] or digest(path) != freeze['sha256'][relative]:
            raise ValueError('Canonical V2 fingerprint mismatch: ' + relative)
    for filename in ('transfers.csv', 'accounts.csv', 'devices.csv', 'beneficiaries.csv'):
        data[filename.removesuffix('.csv')] = pd.read_csv(root / 'data_v2' / filename)
    if 'status' in data['transfers'].columns:
        raise ValueError('Verified V2 status schema differs from expected ledger')
    return data, V2_WARNING


def explicit_status_transfers(frame):
    """Filter explicitly completed records; missing statuses are not inferred."""
    if 'status' not in frame.columns:
        raise ValueError('Transaction status unavailable; rules are not evaluable')
    return frame.loc[frame['status'].astype(str).str.upper().isin(('SETTLED', 'POSTED'))].copy()
