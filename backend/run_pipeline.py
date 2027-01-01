
from pathlib import Path
import subprocess
import hashlib
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DATA = ROOT / "data_v2"

def main():
    env = os.environ.copy()
    env["MULETRACE_DATA_DIR"] = str(DATA)

    start = time.perf_counter()

    FILES = [
        "accounts.csv",
        "transfers.csv",
        "devices.csv",
        "beneficiaries.csv",
        "scenario_manifest.json",
        "balance_audit.csv"
    ]


    def run(stage, arguments):

        print(f"\nSTAGE: {stage}", flush=True)

        result = subprocess.run(
            [sys.executable, *arguments],
            cwd=ROOT,
            env=env
        )

        if result.returncode != 0:
            raise SystemExit(f"FAILED: {stage}")

        print(f"SUCCESS: {stage}", flush=True)


    def hashes():

        return {
            file: hashlib.sha256(
                (DATA / file).read_bytes()
            ).hexdigest()
            for file in FILES
        }


    print("=" * 60)
    print("MULETRACE 360 - FINAL V2 PIPELINE")
    print("=" * 60)

    run(
        "Enhanced Dataset Generation",
        [str(BACKEND / "generate_data_v2.py")]
    )

    before = hashes()

    run(
        "Reproducibility Verification",
        [str(BACKEND / "generate_data_v2.py")]
    )

    after = hashes()

    if before != after:
        raise SystemExit("FAILED: Dataset reproducibility")

    print("\nPASS: All six dataset files are identical.")

    stages = [
        ("Standard Data Validation", "validate_data.py"),
        ("Advanced Dataset Audit", "audit_dataset_v2.py"),
        ("Behavioural Feature Engineering", "features.py"),
        ("Threshold Baseline Evaluation", "rules.py"),
        ("Feature Bias Audit", "audit_features.py")
    ]

    for name, script in stages:
        run(name, [str(BACKEND / script)])

    run(
        "Automated Testing",
        ["-m", "pytest", "tests/", "-v"]
    )

    elapsed = time.perf_counter() - start

    print("\n" + "=" * 60)
    print("ALL V2 PIPELINE STAGES PASSED")
    print(f"Total execution time: {elapsed:.2f} seconds")
    print(f"Dataset location: {DATA}")
    print("=" * 60)


if __name__ == "__main__":
    main()
