
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter
import json
import random
import pandas as pd

# Configuration
SEED = 42
rng = random.Random(SEED)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

START = datetime(2026, 9, 28)
HISTORY_END = START + timedelta(days=60)

account_ids = [f"ACC-{i:04d}" for i in range(1, 1001)]
rng.shuffle(account_ids)

retail = account_ids[:800]
merchants = account_ids[800:850]
payroll = account_ids[850:900]
mules = account_ids[900:]

labels = {account: 0 for account in account_ids}
rings = {account: "" for account in account_ids}

transfers = []
devices = []
beneficiaries = []
scenarios = []


def add_transfer(src, dst, amount, timestamp):
    if src == dst:
        return

    transfers.append({
        "src_account": src,
        "dst_account": dst,
        "amount": round(amount, 2),
        "timestamp": timestamp,
        "tx_type": "TRANSFER",
        "channel": rng.choice(["UPI", "IMPS", "NEFT"])
    })


def random_time(day):
    return START + timedelta(
        days=day,
        minutes=rng.randint(0, 1439)
    )


def register_scenario(name, ring_id, members, timestamp):
    for account in members:
        labels[account] = 1
        rings[account] = ring_id

    scenarios.append({
        "scenario": name,
        "ring_id": ring_id,
        "accounts": members,
        "timestamp": timestamp.isoformat()
    })


# 1. Normal retail transactions
for _ in range(30000):
    src, dst = rng.sample(retail, 2)

    add_transfer(
        src,
        dst,
        rng.uniform(50, 8000),
        random_time(rng.randrange(90))
    )


# 2. Legitimate merchant controls
for index, merchant in enumerate(merchants):
    customer_count = 150 if index == 0 else 20
    customers = rng.sample(retail, customer_count)
    supplier = rng.choice(retail)

    for day in range(90):
        daily_total = 0

        for customer in customers:
            if index != 0 and rng.random() > 0.35:
                continue

            amount = rng.uniform(100, 3500)

            add_transfer(
                customer,
                merchant,
                amount,
                START + timedelta(
                    days=day,
                    hours=9,
                    minutes=rng.randrange(480)
                )
            )

            daily_total += amount

        # Delayed routine settlement
        if daily_total > 0 and day < 88:
            add_transfer(
                merchant,
                supplier,
                daily_total * 0.8,
                START + timedelta(days=day + 2, hours=8)
            )


# 3. Legitimate payroll controls
for employee in payroll:
    employer, landlord, utility = rng.sample(retail, 3)

    for day in [5, 35, 65]:
        add_transfer(
            employer,
            employee,
            rng.uniform(25000, 60000),
            START + timedelta(days=day, hours=10)
        )

        add_transfer(
            employee,
            landlord,
            rng.uniform(7000, 15000),
            START + timedelta(days=day + 2)
        )

        add_transfer(
            employee,
            utility,
            rng.uniform(500, 2500),
            START + timedelta(days=day + 4)
        )


# 4. Historical activity for synthetic mule accounts
for account in mules:
    for _ in range(12):
        counterparty = rng.choice(retail)
        src, dst = (
            (account, counterparty)
            if rng.random() < 0.5
            else (counterparty, account)
        )

        add_transfer(
            src,
            dst,
            rng.uniform(100, 5000),
            random_time(rng.randrange(20))
        )


# 5. Inject four synthetic fraud-pattern families
cursor = 0

for group in range(5):
    event_time = START + timedelta(days=82 + group, hours=10)

    # A. Circular transaction ring
    members = mules[cursor:cursor + 4]
    cursor += 4

    register_scenario(
        "Circular ring", f"R-CYCLE-{group}", members, event_time
    )

    for i, account in enumerate(members):
        add_transfer(
            account,
            members[(i + 1) % len(members)],
            25000,
            event_time + timedelta(minutes=i * 3)
        )

    # B. Fan-out pattern
    members = mules[cursor:cursor + 5]
    cursor += 5

    register_scenario(
        "Fan-out", f"R-OUT-{group}", members, event_time
    )

    source = members[0]

    for i, destination in enumerate(members[1:]):
        add_transfer(
            source,
            destination,
            15000,
            event_time + timedelta(minutes=i * 3)
        )

    # C. Fan-in pattern
    members = mules[cursor:cursor + 6]
    cursor += 6

    register_scenario(
        "Fan-in", f"R-IN-{group}", members, event_time
    )

    collector = members[-1]

    for i, source in enumerate(members[:-1]):
        add_transfer(
            source,
            collector,
            12000,
            event_time + timedelta(minutes=i * 2)
        )

    # D. Dormant-to-burst pattern
    members = mules[cursor:cursor + 5]
    cursor += 5

    register_scenario(
        "Dormant-to-burst",
        f"R-BURST-{group}",
        members,
        event_time
    )

    for account in members:
        for i in range(6):
            add_transfer(
                account,
                rng.choice(retail),
                30000,
                event_time + timedelta(minutes=i * 9)
            )


# 6. Devices and beneficiaries
shared_devices = {}

for i, account in enumerate(account_ids):
    devices.append({
        "device_id": f"DEV-{i + 1:04d}",
        "account_id": account,
        "first_seen": START,
        "last_seen": START + timedelta(days=89),
        "os_fingerprint": rng.choice(["Android", "iOS", "Windows"])
    })

    beneficiaries.append({
        "beneficiary_id": f"BEN-{i + 1:04d}",
        "account_id": account,
        "linked_at": START,
        "bank_code": rng.choice(["BANK-A", "BANK-B", "BANK-C"])
    })

for index, scenario in enumerate(scenarios):
    device_id = f"D-SHARED-{index:03d}"
    beneficiary_id = f"B-SHARED-{index:03d}"

    for account in scenario["accounts"]:
        devices.append({
            "device_id": device_id,
            "account_id": account,
            "first_seen": scenario["timestamp"],
            "last_seen": scenario["timestamp"],
            "os_fingerprint": "Android"
        })

        beneficiaries.append({
            "beneficiary_id": beneficiary_id,
            "account_id": account,
            "linked_at": scenario["timestamp"],
            "bank_code": "BANK-A"
        })


# 7. Calculate historical account baselines
history = {}

for tx in transfers:
    if tx["timestamp"] < HISTORY_END:
        for account in [tx["src_account"], tx["dst_account"]]:
            history.setdefault(account, []).append(tx["amount"])

accounts = []

for account in sorted(account_ids):
    amounts = history.get(account, [])

    accounts.append({
        "account_id": account,
        "created_at": START - timedelta(
            days=rng.randint(30, 730)
        ),
        "baseline_avg_amt": round(
            sum(amounts) / len(amounts), 2
        ) if amounts else 0,
        "baseline_tx_per_day": round(len(amounts) / 60, 4),
        "is_mule": labels[account],
        "ring_id": rings[account]
    })


# 8. Save the four canonical CSV files
tx_df = pd.DataFrame(transfers)
tx_df = tx_df.sort_values("timestamp").reset_index(drop=True)

tx_df.insert(
    0, "tx_id",
    [f"TX-{i + 1:07d}" for i in range(len(tx_df))]
)

pd.DataFrame(accounts).to_csv(
    DATA_DIR / "accounts.csv", index=False
)

tx_df.to_csv(DATA_DIR / "transfers.csv", index=False)

pd.DataFrame(devices).to_csv(
    DATA_DIR / "devices.csv", index=False
)

pd.DataFrame(beneficiaries).to_csv(
    DATA_DIR / "beneficiaries.csv", index=False
)


# 9. Transparent synthetic scenario manifest
manifest = {
    "project": "MuleTrace 360",
    "data_type": "Fully synthetic",
    "random_seed": SEED,
    "historical_start": START.isoformat(),
    "baseline_cutoff": HISTORY_END.isoformat(),
    "total_accounts": len(accounts),
    "total_transactions": len(tx_df),
    "mule_accounts": sum(labels.values()),
    "retail_accounts": len(retail),
    "merchant_accounts": len(merchants),
    "payroll_accounts": len(payroll),
    "busy_merchant": merchants[0],
    "scenario_counts": dict(
        Counter(s["scenario"] for s in scenarios)
    ),
    "scenarios": scenarios,
    "disclaimer": (
        "Synthetic data only. "
        "Alerts support human review and are not proof of wrongdoing."
    )
}

with open(DATA_DIR / "scenario_manifest.json", "w") as file:
    json.dump(manifest, file, indent=4)


# 10. Print summary
print("\nMULETRACE 360 - DATA GENERATION")
print("-" * 40)
print(f"Total accounts       : {len(accounts)}")
print(f"Total transactions   : {len(tx_df)}")
print(f"Synthetic mules      : {sum(labels.values())}")
print(f"Legitimate accounts  : {1000 - sum(labels.values())}")
print(f"Injected scenarios   : {len(scenarios)}")
print(f"Device links         : {len(devices)}")
print(f"Beneficiary links    : {len(beneficiaries)}")
print(f"Output directory     : {DATA_DIR}")
print("\nDataset generation completed.")
