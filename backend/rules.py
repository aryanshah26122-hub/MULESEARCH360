
from pathlib import Path
import json
import os
import random
import pandas as pd
from sklearn.metrics import (
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

def main():
    DATA_DIR = Path(
        os.environ.get(
            "MULETRACE_DATA_DIR",
            Path(__file__).resolve().parents[1] / "data_v2"
        )
    )

    SEED = 42
    rng = random.Random(SEED)

    TX_THRESHOLD = 50
    VOLUME_THRESHOLD = 100000

    features = pd.read_csv(DATA_DIR / "account_features.csv")
    accounts = pd.read_csv(DATA_DIR / "accounts.csv")

    with open(DATA_DIR / "scenario_manifest.json") as file:
        manifest = json.load(file)


    # 1. Generate predictions without ground-truth labels
    def threshold_baseline(df):

        result = df[["account_id"]].copy()

        result["frequency_flag"] = (
            df["max_daily_tx_count"] >= TX_THRESHOLD
        ).astype(int)

        result["volume_flag"] = (
            df["max_daily_volume"] >= VOLUME_THRESHOLD
        ).astype(int)

        result["baseline_alert"] = (
            (result["frequency_flag"] == 1)
            | (result["volume_flag"] == 1)
        ).astype(int)

        result["baseline_score"] = (
            result["frequency_flag"] * 50
            + result["volume_flag"] * 50
        )

        return result


    predictions = threshold_baseline(features)

    predictions.to_csv(
        DATA_DIR / "baseline_scores.csv", index=False
    )


    # 2. Ring-grouped train, validation and test split
    splits = {}

    mules = accounts[accounts["is_mule"] == 1].copy()

    mules["family"] = mules["ring_id"].str.rsplit(
        "-", n=1
    ).str[0]

    for family, group in mules.groupby("family"):

        ring_ids = sorted(group["ring_id"].unique())
        rng.shuffle(ring_ids)

        assert len(ring_ids) == 5

        assignments = {
            "train": ring_ids[:3],
            "validation": ring_ids[3:4],
            "test": ring_ids[4:]
        }

        for split, selected_rings in assignments.items():

            selected_accounts = group[
                group["ring_id"].isin(selected_rings)
            ]["account_id"]

            for account in selected_accounts:
                splits[account] = split


    # Split legitimate accounts separately.
    normal_ids = sorted(
        accounts.loc[
            accounts["is_mule"] == 0,
            "account_id"
        ].tolist()
    )

    rng.shuffle(normal_ids)

    n_train = int(len(normal_ids) * 0.6)
    n_validation = int(len(normal_ids) * 0.2)

    for account in normal_ids[:n_train]:
        splits[account] = "train"

    for account in normal_ids[
        n_train:n_train + n_validation
    ]:
        splits[account] = "validation"

    for account in normal_ids[n_train + n_validation:]:
        splits[account] = "test"

    split_df = pd.DataFrame(
        list(splits.items()),
        columns=["account_id", "split"]
    )

    assert len(split_df) == len(accounts)
    assert split_df["account_id"].is_unique

    group_check = mules.merge(
        split_df, on="account_id", validate="one_to_one"
    )

    assert group_check.groupby(
        "ring_id"
    )["split"].nunique().eq(1).all()

    split_df.to_csv(
        DATA_DIR / "evaluation_split.csv",
        index=False
    )


    # 3. Join ground truth only for evaluation
    evaluation = predictions.merge(
        accounts[["account_id", "is_mule"]],
        on="account_id",
        validate="one_to_one"
    ).merge(
        split_df,
        on="account_id",
        validate="one_to_one"
    )

    test = evaluation[evaluation["split"] == "test"]

    y_true = test["is_mule"]
    y_pred = test["baseline_alert"]

    tn, fp, fn, tp = confusion_matrix(
        y_true, y_pred, labels=[0, 1]
    ).ravel()

    precision = precision_score(
        y_true, y_pred, zero_division=0
    )

    recall = recall_score(
        y_true, y_pred, zero_division=0
    )

    f1 = f1_score(
        y_true, y_pred, zero_division=0
    )

    false_alert_rate = fp / (fp + tn) if fp + tn else 0


    # 4. Legitimate merchant negative control
    merchant_id = manifest["busy_merchant"]

    merchant = features.loc[
        features["account_id"] == merchant_id
    ].iloc[0]

    merchant_prediction = predictions.loc[
        predictions["account_id"] == merchant_id
    ].iloc[0]


    # 5. Save evaluation report
    metrics = {
        "model": "Amount and frequency threshold baseline",
        "evaluation": "Ring-grouped synthetic held-out test",
        "random_seed": SEED,
        "test_accounts": len(test),
        "transaction_count_threshold": TX_THRESHOLD,
        "daily_volume_threshold": VOLUME_THRESHOLD,
        "precision": float(precision),
        "recall": float(recall),
        "f1_score": float(f1),
        "false_alert_rate": float(false_alert_rate),
        "true_positive": int(tp),
        "true_negative": int(tn),
        "false_positive": int(fp),
        "false_negative": int(fn),
        "busy_merchant": {
            "account_id": merchant_id,
            "daily_transactions": int(
                merchant["max_daily_tx_count"]
            ),
            "daily_volume": float(
                merchant["max_daily_volume"]
            ),
            "baseline_alert": int(
                merchant_prediction["baseline_alert"]
            ),
            "split": splits[merchant_id]
        }
    }

    with open(DATA_DIR / "baseline_metrics.json", "w") as file:
        json.dump(metrics, file, indent=4)


    # 6. Display actual results
    print("\nMULETRACE 360 - THRESHOLD BASELINE")
    print("-" * 50)

    print("\nDataset split:")
    print(split_df["split"].value_counts().to_string())

    print("\nHeld-out test evaluation:")
    print(f"Test accounts    : {len(test)}")
    print(f"Precision        : {precision:.2%}")
    print(f"Recall           : {recall:.2%}")
    print(f"F1-score         : {f1:.2%}")
    print(f"False-alert rate : {false_alert_rate:.2%}")

    print("\nConfusion matrix:")
    print(f"True positives   : {tp}")
    print(f"True negatives   : {tn}")
    print(f"False positives  : {fp}")
    print(f"False negatives  : {fn}")

    print("\nLegitimate merchant control:")
    print(f"Account ID       : {merchant_id}")
    print(f"Daily peak TX    : {merchant['max_daily_tx_count']}")
    print(f"Daily peak volume: INR {merchant['max_daily_volume']:,.2f}")
    print(
        "Baseline alert   :",
        "FLAGGED" if merchant_prediction["baseline_alert"]
        else "CLEARED"
    )

    print("\nBASELINE EVALUATION COMPLETED")


if __name__ == "__main__":
    main()
