
from pathlib import Path
import json
import os
import pandas as pd
import numpy as np

DATA_DIR = Path(
    os.environ.get(
        "MULETRACE_DATA_DIR",
        Path(__file__).resolve().parents[1] / "data"
    )
)

accounts = pd.read_csv(DATA_DIR / "accounts.csv")
transfers = pd.read_csv(DATA_DIR / "transfers.csv")
devices = pd.read_csv(DATA_DIR / "devices.csv")
beneficiaries = pd.read_csv(DATA_DIR / "beneficiaries.csv")

with open(DATA_DIR / "scenario_manifest.json") as file:
    manifest = json.load(file)

results = []


def check(name, condition):
    passed = bool(condition)
    results.append(passed)
    print(f"[{'PASS' if passed else 'FAIL'}] {name}")


print("\nMULETRACE 360 - DATA VALIDATION")
print("-" * 50)

# 1. Dataset size
check("Exactly 1000 accounts", len(accounts) == 1000)
check("At least 30000 transactions", len(transfers) >= 30000)
check("100 synthetic mule accounts", accounts["is_mule"].sum() == 100)

# 2. Required columns
schemas = {
    "accounts": (
        accounts,
        ["account_id", "created_at", "baseline_avg_amt",
         "baseline_tx_per_day", "is_mule", "ring_id"]
    ),
    "transfers": (
        transfers,
        ["tx_id", "src_account", "dst_account", "amount",
         "timestamp", "tx_type", "channel"]
    ),
    "devices": (
        devices,
        ["device_id", "account_id", "first_seen",
         "last_seen", "os_fingerprint"]
    ),
    "beneficiaries": (
        beneficiaries,
        ["beneficiary_id", "account_id", "linked_at", "bank_code"]
    )
}

for name, (df, columns) in schemas.items():
    check(f"{name}: required columns", set(columns).issubset(df.columns))

    required = [column for column in columns if column != "ring_id"]
    check(f"{name}: no missing required values",
          df[required].notna().all().all())

# 3. Unique identifiers and links
check("Unique account IDs", accounts["account_id"].is_unique)
check("Unique transaction IDs", transfers["tx_id"].is_unique)

check("No duplicate device-account links",
      not devices.duplicated(["device_id", "account_id"]).any())

check("No duplicate beneficiary-account links",
      not beneficiaries.duplicated(
          ["beneficiary_id", "account_id"]
      ).any())

# 4. Referential integrity
valid_accounts = set(accounts["account_id"])

check("Valid source accounts",
      transfers["src_account"].isin(valid_accounts).all())

check("Valid destination accounts",
      transfers["dst_account"].isin(valid_accounts).all())

check("Valid device-account references",
      devices["account_id"].isin(valid_accounts).all())

check("Valid beneficiary-account references",
      beneficiaries["account_id"].isin(valid_accounts).all())

# 5. Transaction validity
amounts = pd.to_numeric(transfers["amount"], errors="coerce")

check("Positive and finite amounts",
      ((amounts > 0) & np.isfinite(amounts)).all())

check("No self-transfers",
      (transfers["src_account"] != transfers["dst_account"]).all())

timestamps = pd.to_datetime(
    transfers["timestamp"], format="mixed", errors="coerce"
)

start = pd.Timestamp(manifest["historical_start"])
end = start + pd.Timedelta(days=90)

check("Valid transaction timestamps", timestamps.notna().all())

check("Transactions inside observation period",
      ((timestamps >= start) & (timestamps < end)).all())

check("Chronologically sorted transactions",
      timestamps.is_monotonic_increasing)

# 6. Device and beneficiary timestamps
first_seen = pd.to_datetime(
    devices["first_seen"], format="mixed", errors="coerce"
)

last_seen = pd.to_datetime(
    devices["last_seen"], format="mixed", errors="coerce"
)

linked_at = pd.to_datetime(
    beneficiaries["linked_at"], format="mixed", errors="coerce"
)

check("Valid device date ranges",
      (first_seen.notna() & last_seen.notna()
       & (first_seen <= last_seen)).all())

check("Valid beneficiary timestamps", linked_at.notna().all())

# 7. Ground-truth integrity
check("Binary ground-truth labels",
      accounts["is_mule"].isin([0, 1]).all())

mules = accounts[accounts["is_mule"] == 1]
normal = accounts[accounts["is_mule"] == 0]

check("All mule accounts assigned to scenario groups",
      mules["ring_id"].notna().all())

check("Legitimate accounts have no mule-ring labels",
      normal["ring_id"].isna().all())

check("20 unique scenario groups",
      mules["ring_id"].nunique() == 20)

expected_scenarios = {
    "Circular ring",
    "Fan-out",
    "Fan-in",
    "Dormant-to-burst"
}

actual_scenarios = {
    scenario["scenario"]
    for scenario in manifest["scenarios"]
}

check("All four fraud scenario types present",
      actual_scenarios == expected_scenarios)

manifest_accounts = [
    account
    for scenario in manifest["scenarios"]
    for account in scenario["accounts"]
]

check("Scenario manifest matches mule labels",
      set(manifest_accounts) == set(mules["account_id"]))

check("No overlapping scenario memberships",
      len(manifest_accounts) == len(set(manifest_accounts)))

# 8. Negative controls and manifest
check("Busy merchant is a legitimate account",
      manifest["busy_merchant"] in set(normal["account_id"]))

check("Manifest transaction count matches CSV",
      manifest["total_transactions"] == len(transfers))

check("Manifest account count matches CSV",
      manifest["total_accounts"] == len(accounts))

# 9. Final validation report
passed = sum(results)
total = len(results)

print("\n" + "-" * 50)
print(f"Passed: {passed}/{total}")
print(f"Failed: {total - passed}/{total}")

if all(results):
    print("\nDATA VALIDATION SUCCESSFUL")
else:
    print("\nDATA VALIDATION FAILED")
    raise SystemExit(1)
