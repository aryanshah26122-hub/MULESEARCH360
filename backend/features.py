
from pathlib import Path
from collections import deque
import json
import os
import pandas as pd
import numpy as np

def main():
    DATA_DIR = Path(
        os.environ.get(
            "MULETRACE_DATA_DIR",
            Path(__file__).resolve().parents[1] / "data_v2"
        )
    )

    # Ground-truth labels are deliberately excluded.
    accounts = pd.read_csv(
        DATA_DIR / "accounts.csv",
        usecols=["account_id", "created_at"]
    )

    transfers = pd.read_csv(DATA_DIR / "transfers.csv")
    devices = pd.read_csv(DATA_DIR / "devices.csv")
    beneficiaries = pd.read_csv(DATA_DIR / "beneficiaries.csv")

    with open(DATA_DIR / "scenario_manifest.json") as file:
        manifest = json.load(file)

    START = pd.Timestamp(manifest["historical_start"])
    CUTOFF = pd.Timestamp(manifest["baseline_cutoff"])
    END = START + pd.Timedelta(days=90)

    transfers["timestamp"] = pd.to_datetime(
        transfers["timestamp"], format="mixed"
    )

    accounts["created_at"] = pd.to_datetime(
        accounts["created_at"], format="mixed"
    )

    # Convert transfers into account-level chronological events.
    incoming = transfers[
        ["dst_account", "src_account", "amount", "timestamp"]
    ].rename(columns={
        "dst_account": "account_id",
        "src_account": "counterparty"
    })

    incoming["direction"] = "in"

    outgoing = transfers[
        ["src_account", "dst_account", "amount", "timestamp"]
    ].rename(columns={
        "src_account": "account_id",
        "dst_account": "counterparty"
    })

    outgoing["direction"] = "out"

    events = pd.concat([incoming, outgoing], ignore_index=True)

    # Outgoing events precede incoming events with identical timestamps.
    events["order"] = events["direction"].map({"out": 0, "in": 1})

    events = events.sort_values(["timestamp", "order"])

    event_groups = {
        account: group
        for account, group in events.groupby("account_id")
    }


    # 1. FIFO-based pass-through velocity
    def calculate_velocity(account_events):

        credits = deque()

        matched_15 = 0.0
        matched_60 = 0.0
        eligible_15 = 0.0
        eligible_60 = 0.0
        durations = []

        for row in account_events.itertuples():

            amount = float(row.amount)
            timestamp = row.timestamp

            if row.direction == "in":

                credits.append([timestamp, amount])

                if CUTOFF <= timestamp < END - pd.Timedelta(minutes=15):
                    eligible_15 += amount

                if CUTOFF <= timestamp < END - pd.Timedelta(minutes=60):
                    eligible_60 += amount

            else:

                remaining = amount

                while remaining > 0.000001 and credits:

                    credit_time, credit_amount = credits[0]

                    matched = min(remaining, credit_amount)

                    minutes = (
                        timestamp - credit_time
                    ).total_seconds() / 60

                    if credit_time >= CUTOFF and timestamp < END:

                        durations.append(minutes)

                        if (
                            0 < minutes <= 15
                            and credit_time < END - pd.Timedelta(minutes=15)
                        ):
                            matched_15 += matched

                        if (
                            0 < minutes <= 60
                            and credit_time < END - pd.Timedelta(minutes=60)
                        ):
                            matched_60 += matched

                    remaining -= matched
                    credits[0][1] -= matched

                    if credits[0][1] <= 0.000001:
                        credits.popleft()

        return {
            "pass_through_15m": (
                matched_15 / eligible_15 if eligible_15 else 0
            ),
            "pass_through_60m": (
                matched_60 / eligible_60 if eligible_60 else 0
            ),
            "median_holding_minutes": (
                float(np.median(durations)) if durations else -1
            ),
            "holding_duration_std": (
                float(np.std(durations)) if durations else -1
            ),
            "matched_credit_available": int(bool(durations))
        }


    # 2. Connected entity features
    def shared_degree(dataframe, entity_column):

        entity_accounts = dataframe.groupby(
            entity_column
        )["account_id"].apply(set)

        account_entities = dataframe.groupby(
            "account_id"
        )[entity_column].apply(set)

        result = {}

        for account, entities in account_entities.items():

            neighbours = set()

            for entity in entities:
                neighbours.update(entity_accounts[entity])

            neighbours.discard(account)

            result[account] = len(neighbours)

        return result


    devices["first_seen"] = pd.to_datetime(
        devices["first_seen"], format="mixed"
    )

    beneficiaries["linked_at"] = pd.to_datetime(
        beneficiaries["linked_at"], format="mixed"
    )

    device_degree = shared_degree(
        devices[devices["first_seen"] < END],
        "device_id"
    )

    beneficiary_degree = shared_degree(
        beneficiaries[beneficiaries["linked_at"] < END],
        "beneficiary_id"
    )


    # 3. Account behavioural features
    def calculate_features(account_id, created_at):

        group = event_groups.get(
            account_id, events.iloc[0:0]
        )

        historical = group[
            (group["timestamp"] >= START)
            & (group["timestamp"] < CUTOFF)
        ]

        recent = group[
            (group["timestamp"] >= CUTOFF)
            & (group["timestamp"] < END)
        ]

        inflows = recent[recent["direction"] == "in"]
        outflows = recent[recent["direction"] == "out"]

        history_days = pd.date_range(
            START, periods=60, freq="D"
        )

        recent_days = pd.date_range(
            CUTOFF, periods=30, freq="D"
        )

        historical_counts = historical.groupby(
            historical["timestamp"].dt.normalize()
        ).size().reindex(history_days, fill_value=0)

        historical_volume = historical.groupby(
            historical["timestamp"].dt.normalize()
        )["amount"].sum().reindex(history_days, fill_value=0)

        recent_counts = recent.groupby(
            recent["timestamp"].dt.normalize()
        ).size().reindex(recent_days, fill_value=0)

        recent_volume = recent.groupby(
            recent["timestamp"].dt.normalize()
        )["amount"].sum().reindex(recent_days, fill_value=0)

        baseline_count = historical_counts.mean()
        baseline_volume = historical_volume.mean()

        count_z = (
            recent_counts.max() - baseline_count
        ) / max(historical_counts.std(ddof=0), 1.0)

        volume_z = (
            recent_volume.max() - baseline_volume
        ) / max(historical_volume.std(ddof=0), 100.0)

        # Longest observed inactivity gap before a recent event.
        gap_data = group["timestamp"].diff().dt.total_seconds() / 86400

        recent_gaps = gap_data[
            (group["timestamp"] >= CUTOFF)
            & (group["timestamp"] < END)
        ].dropna()

        dormancy_days = (
            float(recent_gaps.max())
            if not recent_gaps.empty else -1
        )

        # Known counterparty stability
        known_counterparties = set(historical["counterparty"])

        stable_ratio = (
            recent["counterparty"].isin(known_counterparties).mean()
            if len(recent) else 0
        )

        # Recurring historical counterparty activity
        historical_pairs = historical.assign(
            day=historical["timestamp"].dt.normalize()
        )

        recurring = set(
            historical_pairs.groupby("counterparty")["day"]
            .nunique()
            .loc[lambda x: x >= 2]
            .index
        )

        cadence_score = (
            recent["counterparty"].isin(recurring).mean()
            if len(recent) else 0
        )

        values = {
            "account_id": account_id,
            "account_age_days": (END - created_at).days,
            "baseline_avg_amount": (
                historical["amount"].mean() if len(historical) else 0
            ),
            "baseline_tx_per_day": baseline_count,
            "recent_tx_count": len(recent),
            "recent_inflow_count": len(inflows),
            "recent_outflow_count": len(outflows),
            "total_inflow": inflows["amount"].sum(),
            "total_outflow": outflows["amount"].sum(),
            "max_daily_tx_count": recent_counts.max(),
            "max_daily_volume": recent_volume.max(),
            "historical_active_day_ratio": (
                historical_counts.gt(0).sum() / 60
            ),
            "recent_active_day_ratio": (
                recent_counts.gt(0).sum() / 30
            ),
            "dormancy_days": dormancy_days,
            "tx_burst_zscore": count_z,
            "volume_burst_zscore": volume_z,
            "fan_in_degree": inflows["counterparty"].nunique(),
            "fan_out_degree": outflows["counterparty"].nunique(),
            "shared_device_degree": device_degree.get(account_id, 0),
            "shared_beneficiary_degree": beneficiary_degree.get(account_id, 0),
            "stable_counterparty_ratio": stable_ratio,
            "recurring_cadence_score": cadence_score
        }

        values.update(calculate_velocity(group))

        return values


    # 4. Generate account-level feature dataset
    print("\nMULETRACE 360 - FEATURE ENGINEERING")
    print("-" * 50)

    feature_rows = []

    for index, account in enumerate(accounts.itertuples(), start=1):

        feature_rows.append(
            calculate_features(
                account.account_id,
                account.created_at
            )
        )

        if index % 100 == 0:
            print(f"Processed {index}/{len(accounts)} accounts")

    features = pd.DataFrame(feature_rows)

    numeric = features.select_dtypes(include="number")

    assert len(features) == len(accounts)
    assert features["account_id"].is_unique
    assert np.isfinite(numeric.to_numpy()).all()

    assert (
        features["pass_through_15m"].between(0, 1.000001).all()
    )

    assert (
        features["pass_through_60m"].between(0, 1.000001).all()
    )

    assert "is_mule" not in features.columns
    assert "ring_id" not in features.columns

    features.to_csv(
        DATA_DIR / "account_features.csv",
        index=False
    )

    print("\nFEATURE ENGINEERING COMPLETED")
    print(f"Accounts processed : {len(features)}")
    print(f"Numerical features : {len(numeric.columns)}")
    print(f"Missing values     : {features.isna().sum().sum()}")
    print("Ground truth       : Excluded from feature inputs")
    print("Saved to           : data_v2/account_features.csv")


if __name__ == "__main__":
    main()
