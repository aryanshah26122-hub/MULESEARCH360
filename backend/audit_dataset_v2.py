
from pathlib import Path
from collections import Counter
import json
import pandas as pd
import networkx as nx

DATA = Path(__file__).resolve().parents[1] / "data_v2"

accounts = pd.read_csv(DATA / "accounts.csv")
transfers = pd.read_csv(DATA / "transfers.csv")
devices = pd.read_csv(DATA / "devices.csv")
beneficiaries = pd.read_csv(DATA / "beneficiaries.csv")
audit = pd.read_csv(DATA / "balance_audit.csv")

with open(DATA / "scenario_manifest.json") as file:
    manifest = json.load(file)

transfers["timestamp"] = pd.to_datetime(
    transfers["timestamp"], format="mixed"
)

results = []


def check(name, condition):
    passed = bool(condition)
    results.append(passed)
    print(f"[{'PASS' if passed else 'FAIL'}] {name}")


print("\nMULETRACE 360 - ADVANCED DATASET AUDIT")
print("=" * 55)

# 1. Dataset integrity
valid_accounts = set(accounts["account_id"])

check("Exactly 1000 accounts", len(accounts) == 1000)
check("Unique account IDs", accounts["account_id"].is_unique)
check("Unique transaction IDs", transfers["tx_id"].is_unique)
check("Minimum 30000 transactions", len(transfers) >= 30000)
check("Positive transaction values", transfers["amount"].gt(0).all())

check(
    "All source accounts valid",
    transfers["src_account"].isin(valid_accounts).all()
)

check(
    "All destination accounts valid",
    transfers["dst_account"].isin(valid_accounts).all()
)

check(
    "No self-transfers",
    (transfers["src_account"] != transfers["dst_account"]).all()
)

check(
    "Chronologically sorted transactions",
    transfers["timestamp"].is_monotonic_increasing
)

# 2. Independently reconstruct account balances
check(
    "Complete and unique ledger accounts",
    audit["account_id"].is_unique
    and set(audit["account_id"]) == valid_accounts
)

opening = {
    row.account_id: int(round(row.opening_balance * 100))
    for row in audit.itertuples()
}

expected_closing = {
    row.account_id: int(round(row.closing_balance * 100))
    for row in audit.itertuples()
}

balances = opening.copy()
negative_events = 0

for tx in transfers.itertuples():

    amount = int(round(tx.amount * 100))

    balances[tx.src_account] -= amount
    balances[tx.dst_account] += amount

    if balances[tx.src_account] < 0:
        negative_events += 1

check(
    "Nonnegative opening balances",
    min(opening.values()) >= 0
)

check(
    "No negative balances during transaction replay",
    negative_events == 0
)

check(
    "Reconstructed balances match exported ledger",
    balances == expected_closing
)

check(
    "Total funds conserved",
    sum(opening.values()) == sum(balances.values())
)

# 3. Ground-truth and scenario integrity
mule_ids = set(
    accounts.loc[
        accounts["is_mule"] == 1, "account_id"
    ]
)

legitimate_ids = valid_accounts - mule_ids

check("100 synthetic mule accounts", len(mule_ids) == 100)
check("900 legitimate accounts", len(legitimate_ids) == 900)

scenarios = manifest["scenarios"]

counts = Counter(
    scenario["scenario"] for scenario in scenarios
)

check(
    "Five examples of each scenario type",
    counts == {
        "Circular ring": 5,
        "Fan-out": 5,
        "Fan-in": 5,
        "Dormant-to-burst": 5
    }
)

all_members = [
    account
    for scenario in scenarios
    for account in scenario["accounts"]
]

check(
    "Scenario memberships match ground truth",
    set(all_members) == mule_ids
)

check(
    "No overlapping mule scenario groups",
    len(all_members) == len(set(all_members))
)

tx_lookup = transfers.set_index("tx_id")

all_scenario_ids = [
    tx_id
    for scenario in scenarios
    for tx_id in scenario["transaction_ids"]
]

check(
    "Every documented scenario transaction exists",
    set(all_scenario_ids).issubset(tx_lookup.index)
)

check(
    "No overlapping scenario transaction identifiers",
    len(all_scenario_ids) == len(set(all_scenario_ids))
)

# 4. Verify injected graph patterns
topology_checks = []

for scenario in scenarios:

    members = set(scenario["accounts"])

    tx = tx_lookup.loc[
        scenario["transaction_ids"]
    ].reset_index()

    internal = tx[
        tx["src_account"].isin(members)
        & tx["dst_account"].isin(members)
    ]

    graph = nx.DiGraph()
    graph.add_nodes_from(members)

    graph.add_edges_from(
        zip(
            internal["src_account"],
            internal["dst_account"]
        )
    )

    name = scenario["scenario"]

    if name == "Circular ring":
        passed = nx.is_strongly_connected(graph)

    elif name == "Fan-out":
        passed = max(
            dict(graph.out_degree()).values()
        ) >= 4

    elif name == "Fan-in":
        passed = max(
            dict(graph.in_degree()).values()
        ) >= 5

    else:
        passed = True

        for account in members:

            activity = transfers[
                (transfers["src_account"] == account)
                | (transfers["dst_account"] == account)
            ]["timestamp"].sort_values()

            gaps = (
                activity.diff()
                .dt.total_seconds() / 86400
            )

            if gaps.max() < 60:
                passed = False

    topology_checks.append(passed)

    check(
        f"{scenario['ring_id']}: expected pattern",
        passed
    )

# 5. Verify legitimate shared-entity overlap
def shared_accounts(df, entity_column):

    shared = df.groupby(
        entity_column
    )["account_id"].nunique()

    shared_ids = shared[shared > 1].index

    return set(
        df.loc[
            df[entity_column].isin(shared_ids),
            "account_id"
        ]
    )


shared_device = shared_accounts(devices, "device_id")

shared_beneficiary = shared_accounts(
    beneficiaries, "beneficiary_id"
)

check(
    "Legitimate accounts share devices",
    bool(shared_device & legitimate_ids)
)

check(
    "Synthetic mules share devices",
    bool(shared_device & mule_ids)
)

check(
    "Some synthetic mules have no shared device",
    bool(mule_ids - shared_device)
)

check(
    "Legitimate accounts share beneficiaries",
    bool(shared_beneficiary & legitimate_ids)
)

check(
    "Synthetic mules share beneficiaries",
    bool(shared_beneficiary & mule_ids)
)

check(
    "Some synthetic mules have no shared beneficiary",
    bool(mule_ids - shared_beneficiary)
)

# 6. Verify legitimate negative controls
dormant_controls = set(
    manifest["legitimate_dormant_controls"]
)

check(
    "25 legitimate dormant controls",
    len(dormant_controls) == 25
    and dormant_controls.issubset(legitimate_ids)
)

dormancy_verified = True

for account in dormant_controls:

    activity = transfers[
        (transfers["src_account"] == account)
        | (transfers["dst_account"] == account)
    ]["timestamp"].sort_values()

    gaps = activity.diff().dt.total_seconds() / 86400

    if not (gaps.max() >= 60):
        dormancy_verified = False

check(
    "Legitimate controls show 60-day inactivity",
    dormancy_verified
)

merchant_id = manifest["busy_merchant"]

merchant_inflows = transfers[
    transfers["dst_account"] == merchant_id
]

daily_counts = merchant_inflows.groupby(
    merchant_inflows["timestamp"].dt.normalize()
).size()

check(
    "Busy merchant is legitimate",
    merchant_id in legitimate_ids
)

check(
    "Busy merchant reaches 150 daily inflows",
    not daily_counts.empty and daily_counts.max() >= 150
)

# 7. Display shared-entity distributions
print("\nSHARED-ENTITY OVERLAP")
print("-" * 55)

print(
    "Legitimate accounts with shared devices:",
    len(shared_device & legitimate_ids)
)

print(
    "Mule accounts with shared devices:",
    len(shared_device & mule_ids)
)

print(
    "Legitimate accounts with shared beneficiaries:",
    len(shared_beneficiary & legitimate_ids)
)

print(
    "Mule accounts with shared beneficiaries:",
    len(shared_beneficiary & mule_ids)
)

# 8. Save audit report
report = {
    "dataset_version": "2.0",
    "checks_passed": sum(results),
    "checks_total": len(results),
    "checks_failed": len(results) - sum(results),
    "negative_balance_events": negative_events,
    "balance_conserved": (
        sum(opening.values()) == sum(balances.values())
    ),
    "scenario_patterns_verified": sum(topology_checks),
    "legitimate_shared_device_accounts": len(
        shared_device & legitimate_ids
    ),
    "mule_shared_device_accounts": len(
        shared_device & mule_ids
    ),
    "legitimate_shared_beneficiary_accounts": len(
        shared_beneficiary & legitimate_ids
    ),
    "mule_shared_beneficiary_accounts": len(
        shared_beneficiary & mule_ids
    )
}

with open(DATA / "dataset_audit.json", "w") as file:
    json.dump(report, file, indent=4)

print("\n" + "=" * 55)
print(f"Passed: {sum(results)}/{len(results)}")
print(f"Failed: {len(results) - sum(results)}")

if all(results):
    print("ADVANCED DATASET AUDIT SUCCESSFUL")
else:
    print("ADVANCED DATASET AUDIT FAILED")
    raise SystemExit(1)
