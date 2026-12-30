
from pathlib import Path
import json
import os
import pandas as pd
import numpy as np

DATA = Path(
    os.environ.get(
        "MULETRACE_DATA_DIR",
        Path(__file__).resolve().parents[1] / "data"
    )
)


def test_required_files():
    files = [
        "accounts.csv",
        "transfers.csv",
        "devices.csv",
        "beneficiaries.csv",
        "scenario_manifest.json",
        "account_features.csv",
        "baseline_scores.csv",
        "baseline_metrics.json",
        "evaluation_split.csv"
    ]

    assert all((DATA / file).exists() for file in files)


def test_account_count():
    df = pd.read_csv(DATA / "accounts.csv")
    assert len(df) == 1000
    assert df["account_id"].is_unique


def test_transaction_count():
    df = pd.read_csv(DATA / "transfers.csv")
    assert len(df) >= 30000
    assert df["tx_id"].is_unique


def test_feature_integrity():
    df = pd.read_csv(DATA / "account_features.csv")
    assert len(df) == 1000
    assert df["account_id"].is_unique
    assert df.isna().sum().sum() == 0
    assert np.isfinite(
        df.select_dtypes(include="number").to_numpy()
    ).all()


def test_no_label_columns():
    df = pd.read_csv(DATA / "account_features.csv")
    assert "is_mule" not in df.columns
    assert "ring_id" not in df.columns


def test_velocity_ranges():
    df = pd.read_csv(DATA / "account_features.csv")
    assert df["pass_through_15m"].between(0, 1.000001).all()
    assert df["pass_through_60m"].between(0, 1.000001).all()


def test_ring_grouped_split():
    accounts = pd.read_csv(DATA / "accounts.csv")
    splits = pd.read_csv(DATA / "evaluation_split.csv")

    assert splits["account_id"].is_unique
    assert set(splits["account_id"]) == set(accounts["account_id"])

    merged = accounts.merge(splits, on="account_id")
    mules = merged[merged["is_mule"] == 1]

    assert mules.groupby("ring_id")["split"].nunique().eq(1).all()


def test_baseline_predictions():
    df = pd.read_csv(DATA / "baseline_scores.csv")
    assert len(df) == 1000
    assert df["baseline_alert"].isin([0, 1]).all()


def test_baseline_metrics():
    with open(DATA / "baseline_metrics.json") as file:
        metrics = json.load(file)

    tp = metrics["true_positive"]
    tn = metrics["true_negative"]
    fp = metrics["false_positive"]
    fn = metrics["false_negative"]

    assert tp + tn + fp + fn == metrics["test_accounts"]

    expected_recall = tp / (tp + fn) if tp + fn else 0

    assert np.isclose(
        metrics["recall"], expected_recall
    )


def test_merchant_negative_control():
    with open(DATA / "baseline_metrics.json") as file:
        metrics = json.load(file)

    accounts = pd.read_csv(DATA / "accounts.csv")
    merchant = metrics["busy_merchant"]

    account = accounts[
        accounts["account_id"] == merchant["account_id"]
    ].iloc[0]

    assert account["is_mule"] == 0
    assert merchant["baseline_alert"] == 1
