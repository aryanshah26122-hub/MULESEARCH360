
from pathlib import Path
import os
import pandas as pd
import numpy as np
from sklearn.metrics import roc_auc_score

DATA = Path(
    os.environ.get(
        "MULETRACE_DATA_DIR",
        Path(__file__).resolve().parents[1] / "data_v2"
    )
)

features = pd.read_csv(DATA / "account_features.csv")
accounts = pd.read_csv(DATA / "accounts.csv")
splits = pd.read_csv(DATA / "evaluation_split.csv")

print("\nMULETRACE 360 - FEATURE BIAS AUDIT")
print("=" * 60)
print(f"Dataset directory: {DATA}")

# Direct ground-truth leakage checks
forbidden = {
    "is_mule",
    "ring_id",
    "scenario",
    "scenario_id",
    "label",
    "target",
    "split"
}

assert not forbidden.intersection(features.columns)
assert features["account_id"].is_unique
assert len(features) == 1000

feature_columns = [
    col for col in features.columns
    if col != "account_id"
]

assert all(
    pd.api.types.is_numeric_dtype(features[col])
    for col in feature_columns
)

assert np.isfinite(
    features[feature_columns].to_numpy()
).all()

print("[PASS] No direct ground-truth feature columns")
print("[PASS] Account IDs excluded from numerical inputs")
print("[PASS] All feature values are finite")

# Only use training accounts to inspect predictive strength.
# Held-out test accounts are not used for feature selection.
train = features.merge(
    splits, on="account_id"
).merge(
    accounts[["account_id", "is_mule"]],
    on="account_id"
)

train = train[train["split"] == "train"]

y = train["is_mule"]

results = []

for column in feature_columns:

    values = train[column]

    legitimate = train.loc[
        train["is_mule"] == 0, column
    ]

    mule = train.loc[
        train["is_mule"] == 1, column
    ]

    auc = roc_auc_score(y, values)

    # Capture predictive strength in either direction.
    strength = max(auc, 1 - auc)

    if values.nunique() <= 1:
        status = "CONSTANT"

    elif strength >= 0.95:
        status = "HIGH - REVIEW"

    elif strength >= 0.85:
        status = "STRONG - REVIEW"

    else:
        status = "OK"

    results.append({
        "feature": column,
        "legitimate_median": legitimate.median(),
        "mule_median": mule.median(),
        "roc_auc": round(auc, 4),
        "predictive_strength": round(strength, 4),
        "status": status
    })

report = pd.DataFrame(results).sort_values(
    "predictive_strength", ascending=False
)

report.to_csv(
    DATA / "feature_bias_audit.csv",
    index=False
)

print("\nTRAINING DATA FEATURE ANALYSIS")
print("-" * 60)

print(
    report[
        ["feature", "predictive_strength", "status"]
    ].to_string(index=False)
)

print("\nSUMMARY")
print(f"Training accounts : {len(train)}")
print(f"Features analysed : {len(feature_columns)}")

print(
    "High-strength features:",
    (report["status"] == "HIGH - REVIEW").sum()
)

print(
    "Strong features:",
    (report["status"] == "STRONG - REVIEW").sum()
)

print(
    "Constant features:",
    (report["status"] == "CONSTANT").sum()
)

print("\nFEATURE BIAS AUDIT COMPLETED")
