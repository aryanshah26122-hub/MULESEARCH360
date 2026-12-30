
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter, defaultdict
import random
import json
import pandas as pd

SEED = 2027
rng = random.Random(SEED)

ROOT = Path(__file__).resolve().parents[1]
DATA = Path('C:\\Users\\HP\\Desktop\\MULETRACE-360\\results\\stress_seed_2027\\data')
DATA.mkdir(exist_ok=True)

START = datetime(2026, 9, 28)
CUTOFF = START + timedelta(days=60)
END = START + timedelta(days=90)

ids = [f"ACC-{i:04d}" for i in range(1, 1001)]
rng.shuffle(ids)

retail = ids[:800]
merchants = ids[800:850]
payroll = ids[850:900]
mules = ids[900:]

labels = {a: int(a in mules) for a in ids}
rings = {a: "" for a in ids}

planned = []
scenarios = []
devices = []
beneficiaries = []

# Allocate the four scenario families.
groups = []
cursor = 0

for i in range(5):
    for name, size in [
        ("Circular ring", 4),
        ("Fan-out", 5),
        ("Fan-in", 6),
        ("Dormant-to-burst", 5)
    ]:
        members = mules[cursor:cursor + size]
        cursor += size
        groups.append((name, i, members))

dormant_mules = [
    a for name, _, members in groups
    if name == "Dormant-to-burst"
    for a in members
]

dormant_normal = rng.sample(retail, 25)

regular_retail = [
    a for a in retail if a not in dormant_normal
]

active_accounts = regular_retail + [
    a for a in mules if a not in dormant_mules
]

reserve_accounts = rng.sample(regular_retail, 12)

# Balances are tracked internally in integer paise.
opening = {
    a: rng.randint(25000000, 90000000)
    for a in ids
}

for a in reserve_accounts:
    opening[a] = 1000000000

balances = opening.copy()


def add(src, dst, amount, timestamp,
        required=False, scenario=None):

    if src == dst:
        return

    assert START <= timestamp < END

    planned.append({
        "src_account": src,
        "dst_account": dst,
        "amount_paise": int(round(amount * 100)),
        "timestamp": timestamp,
        "required": required,
        "scenario": scenario
    })


def random_time(day):
    return START + timedelta(
        days=day,
        minutes=rng.randrange(1440)
    )


# 1. Varied normal account behaviour
counterparties = {
    a: rng.sample(
        [b for b in active_accounts if b != a],
        15
    )
    for a in active_accounts
}

for _ in range(38000):
    src = rng.choice(active_accounts)

    dst = (
        rng.choice(counterparties[src])
        if rng.random() < 0.75
        else rng.choice(active_accounts)
    )

    add(
        src, dst,
        rng.uniform(50, 8000),
        random_time(rng.randrange(90))
    )


# 2. Merchant transactions and delayed settlements
for i, merchant in enumerate(merchants):

    busy = i == 0
    customer_count = 150 if busy else rng.randint(15, 30)

    customers = rng.sample(
        regular_retail, customer_count
    )

    supplier = rng.choice(reserve_accounts)

    for day in range(90):

        daily_total = 0

        for customer in customers:

            if not busy and rng.random() > 0.35:
                continue

            amount = rng.uniform(100, 3500)

            add(
                customer, merchant, amount,
                START + timedelta(
                    days=day,
                    hours=9,
                    minutes=rng.randrange(480)
                )
            )

            daily_total += amount

        if daily_total > 0 and day < 88:

            add(
                merchant,
                supplier,
                daily_total * 0.8,
                START + timedelta(
                    days=day + 2,
                    hours=8
                )
            )


# 3. Payroll and legitimate recurring payments
for employee in payroll:

    employer = rng.choice(reserve_accounts)

    landlord, utility = rng.sample(
        regular_retail, 2
    )

    for day in [5, 35, 65]:

        add(
            employer, employee,
            rng.uniform(25000, 60000),
            START + timedelta(days=day, hours=10)
        )

        add(
            employee, landlord,
            rng.uniform(7000, 15000),
            START + timedelta(days=day + 2)
        )

        add(
            employee, utility,
            rng.uniform(500, 2500),
            START + timedelta(days=day + 4)
        )


# 4. Dormant account historical activity
# Both legitimate and synthetic suspicious accounts.
for account in dormant_normal + dormant_mules:

    partners = rng.sample(regular_retail, 5)

    for _ in range(rng.randint(8, 15)):

        partner = rng.choice(partners)

        src, dst = (
            (account, partner)
            if rng.random() < 0.5
            else (partner, account)
        )

        add(
            src, dst,
            rng.uniform(200, 5000),
            random_time(rng.randrange(20))
        )

    # Legitimate reactivation controls
    if account in dormant_normal:

        timestamp = START + timedelta(
            days=rng.randint(81, 87),
            hours=10
        )

        payer = rng.choice(reserve_accounts)
        amount = rng.randint(20000, 150000)

        add(payer, account, amount, timestamp)

        add(
            account,
            rng.choice(partners),
            amount * rng.uniform(0.25, 0.7),
            timestamp + timedelta(hours=rng.randint(3, 24))
        )


# 5. Legitimate rapid and batch payment controls
for source in rng.sample(regular_retail, 25):

    timestamp = START + timedelta(
        days=rng.randint(65, 85), hours=11
    )

    for index, destination in enumerate(
        rng.sample(regular_retail, 5)
    ):

        add(
            source, destination,
            rng.uniform(1500, 10000),
            timestamp + timedelta(minutes=index * 5)
        )


# 6. Inject documented synthetic scenarios
prefixes = {
    "Circular ring": "CYCLE",
    "Fan-out": "OUT",
    "Fan-in": "IN",
    "Dormant-to-burst": "BURST"
}

for name, group, members in groups:

    ring_id = f"R-{prefixes[name]}-{group}"

    timestamp = START + timedelta(
        days=82 + group,
        hours=rng.randint(9, 15)
    )

    for account in members:
        rings[account] = ring_id

    scenarios.append({
        "scenario": name,
        "ring_id": ring_id,
        "accounts": members,
        "timestamp": timestamp.isoformat()
    })

    payer = rng.choice(reserve_accounts)
    receiver = rng.choice(regular_retail)

    def event(src, dst, amount, offset):
        add(
            src, dst, amount,
            timestamp + timedelta(minutes=offset),
            required=True,
            scenario=ring_id
        )

    if name == "Circular ring":

        amount = rng.randint(9000, 48000)

        event(payer, members[0], amount, 0)

        for i, account in enumerate(members):
            event(
                account,
                members[(i + 1) % len(members)],
                amount,
                2 + i * 4
            )

    elif name == "Fan-out":

        amount = rng.randint(7000, 25000)

        event(payer, members[0], amount * 4, 0)

        for i, account in enumerate(members[1:]):

            event(
                members[0], account,
                amount, 2 + i * 4
            )

            event(
                account,
                receiver,
                amount * 0.85,
                20 + i * 5
            )

    elif name == "Fan-in":

        amount = rng.randint(6000, 23000)
        collector = members[-1]

        for i, account in enumerate(members[:-1]):

            event(payer, account, amount, i * 2)

            event(
                account, collector,
                amount, 2 + i * 2
            )

        event(
            collector, receiver,
            amount * 5 * 0.85, 25
        )

    elif name == "Dormant-to-burst":

        for account in members:

            amount = (
                24000 if group == 0
                else rng.randint(9000, 35000)
            )

            event(payer, account, amount * 6, 0)

            for i in range(6):

                event(
                    account,
                    rng.choice(regular_retail),
                    amount,
                    3 + i * 8
                )


# 7. Process transactions chronologically.
# Prevent negative balances and preserve funds.
planned.sort(key=lambda x: x["timestamp"])

transfers = []
scenario_transactions = defaultdict(list)

adjusted = 0
skipped = 0

for tx in planned:

    src = tx["src_account"]
    dst = tx["dst_account"]
    requested = tx["amount_paise"]

    if tx["required"] and balances[src] < requested:
        raise RuntimeError(
            f"Insufficient balance in required scenario: {src}"
        )

    amount = min(requested, balances[src])

    if amount < requested:
        adjusted += 1

    if amount < 100:
        skipped += 1
        continue

    balances[src] -= amount
    balances[dst] += amount

    assert balances[src] >= 0

    tx_id = f"TX-{len(transfers) + 1:07d}"

    transfers.append({
        "tx_id": tx_id,
        "src_account": src,
        "dst_account": dst,
        "amount": amount / 100,
        "timestamp": tx["timestamp"],
        "tx_type": "TRANSFER",
        "channel": rng.choice(["UPI", "IMPS", "NEFT"])
    })

    if tx["scenario"]:
        scenario_transactions[
            tx["scenario"]
        ].append(tx_id)

assert sum(opening.values()) == sum(balances.values())
assert min(balances.values()) >= 0


# 8. Base devices and beneficiaries
for i, account in enumerate(ids):

    devices.append({
        "device_id": f"DEV-{i:04d}",
        "account_id": account,
        "first_seen": START,
        "last_seen": END - timedelta(days=1),
        "os_fingerprint": rng.choice(
            ["Android", "iOS", "Windows"]
        )
    })

    beneficiaries.append({
        "beneficiary_id": f"BEN-{i:04d}",
        "account_id": account,
        "linked_at": START,
        "bank_code": rng.choice(
            ["BANK-A", "BANK-B", "BANK-C"]
        )
    })


def shared_links(members, index, mode, timestamp):

    if mode in ["device", "both"]:

        for account in members:

            devices.append({
                "device_id": f"D-SHARED-{index:04d}",
                "account_id": account,
                "first_seen": timestamp,
                "last_seen": END - timedelta(minutes=1),
                "os_fingerprint": "Android"
            })

    if mode in ["beneficiary", "both"]:

        for account in members:

            beneficiaries.append({
                "beneficiary_id": f"B-SHARED-{index:04d}",
                "account_id": account,
                "linked_at": timestamp,
                "bank_code": "BANK-A"
            })


# Shared entities among suspicious scenarios.
for i, scenario in enumerate(scenarios):

    mode = ["device", "beneficiary", "both", "none"][i % 4]

    shared_links(
        scenario["accounts"],
        i,
        mode,
        pd.Timestamp(scenario["timestamp"])
    )

    scenario["entity_link_mode"] = mode

    scenario["transaction_ids"] = scenario_transactions[
        scenario["ring_id"]
    ]


# Shared entities among legitimate accounts.
legitimate_groups = rng.sample(
    regular_retail + payroll,
    240
)

for i in range(60):

    members = legitimate_groups[i * 4:(i + 1) * 4]

    mode = rng.choice(
        ["device", "beneficiary", "both"]
    )

    shared_links(
        members,
        100 + i,
        mode,
        START + timedelta(days=rng.randint(0, 85))
    )


# 9. Historical baselines
history = defaultdict(list)

for tx in transfers:
    if tx["timestamp"] < CUTOFF:

        history[tx["src_account"]].append(tx["amount"])
        history[tx["dst_account"]].append(tx["amount"])

accounts = []

for account in sorted(ids):

    amounts = history[account]

    accounts.append({
        "account_id": account,
        "created_at": START - timedelta(
            days=rng.randint(30, 730)
        ),
        "baseline_avg_amt": (
            round(sum(amounts) / len(amounts), 2)
            if amounts else 0
        ),
        "baseline_tx_per_day": round(
            len(amounts) / 60, 4
        ),
        "is_mule": labels[account],
        "ring_id": rings[account]
    })


# 10. Export canonical CSV files
pd.DataFrame(accounts).to_csv(
    DATA / "accounts.csv", index=False
)

pd.DataFrame(transfers).to_csv(
    DATA / "transfers.csv", index=False
)

pd.DataFrame(devices).to_csv(
    DATA / "devices.csv", index=False
)

pd.DataFrame(beneficiaries).to_csv(
    DATA / "beneficiaries.csv", index=False
)

# Separate ledger audit; not an ML input.
pd.DataFrame([
    {
        "account_id": a,
        "opening_balance": opening[a] / 100,
        "closing_balance": balances[a] / 100
    }
    for a in sorted(ids)
]).to_csv(DATA / "balance_audit.csv", index=False)


# 11. Detailed scenario manifest
manifest = {
    "project": "MuleTrace 360",
    "dataset_version": "2.0",
    "data_type": "Fully synthetic",
    "random_seed": SEED,
    "historical_start": START.isoformat(),
    "baseline_cutoff": CUTOFF.isoformat(),
    "total_accounts": len(accounts),
    "total_transactions": len(transfers),
    "mule_accounts": sum(labels.values()),
    "retail_accounts": len(retail),
    "merchant_accounts": len(merchants),
    "payroll_accounts": len(payroll),
    "busy_merchant": merchants[0],
    "legitimate_dormant_controls": dormant_normal,
    "legitimate_shared_entity_groups": 60,
    "scenario_counts": dict(
        Counter(s["scenario"] for s in scenarios)
    ),
    "scenarios": scenarios,
    "balance_conservation": (
        sum(opening.values()) == sum(balances.values())
    ),
    "negative_balances": sum(
        value < 0 for value in balances.values()
    ),
    "adjusted_transactions": adjusted,
    "skipped_transactions": skipped,
    "disclaimer": (
        "Fully synthetic data for human-review decision support. "
        "Not actual banking records or proof of wrongdoing."
    )
}

with open(DATA / "scenario_manifest.json", "w") as file:
    json.dump(manifest, file, indent=4)


print("\nMULETRACE 360 - ENHANCED DATASET V2")
print("-" * 50)
print(f"Total accounts              : {len(accounts)}")
print(f"Total transactions          : {len(transfers)}")
print(f"Synthetic mules             : {sum(labels.values())}")
print(f"Legitimate accounts         : {1000 - sum(labels.values())}")
print(f"Injected scenarios          : {len(scenarios)}")
print(f"Device links                : {len(devices)}")
print(f"Beneficiary links           : {len(beneficiaries)}")
print(f"Legitimate dormant controls : {len(dormant_normal)}")
print(f"Legitimate shared groups    : 60")
print(f"Adjusted transactions       : {adjusted}")
print(f"Skipped transactions        : {skipped}")
print(f"Balance conserved           : {manifest['balance_conservation']}")
print(f"Negative balances           : {manifest['negative_balances']}")
print(f"Output directory            : {DATA}")
print("\nENHANCED DATASET V2 GENERATED")
