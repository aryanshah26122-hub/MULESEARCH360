# Backend technical quality report

This prototype uses independent synthetic V2 data and supports human review
only. Transaction sequences, amount ratios, shared entities and graph patterns
are associations, not evidence of ownership of particular funds or wrongdoing.

## Full-graph scenario discovery

`backend.scenario_discovery` runs detectors on all observed V2 transactions,
saves candidate evidence, then loads the scenario manifest only for evaluation.
Fan-in requires at least five distinct sources and fan-out at least four distinct
destinations in a 15-minute anchored window. Dormant-to-burst requires an
observed preceding gap of at least 60 days and at least four events in the next
hour. The separate 15-minute temporal-cycle detector requires strictly increasing
times and 3–5 edges. On this dataset, matching documented transaction evidence
recovered **5/5 cycles, 5/5 fan-ins, 5/5 fan-outs and 5/5 dormant groups**.
There were zero truncated star windows and zero truncated cycle anchors. The
9,890 fan-in, 135 fan-out and 25 dormant candidates include overlapping windows
and legitimate behavior; these counts are not distinct fraud cases or false-alert
rates. Complete evaluation of these specific definitions and windows does not
establish that other patterns are absent. Candidate and recovery records are in
`results/technical_quality/`.

## Held-out demonstration accounts

From the unchanged V2 test split, independently generated legitimate account
ACC-0491 scored 0.237839/100 (below the frozen 95 threshold). Its measured peak
recent daily volume was INR 938,872.08, stable-counterparty ratio 0.824645 and
shared-beneficiary degree 3. The synthetic label and prediction were consulted
only after the model was frozen. Test account ACC-0251 is a labeled synthetic
mule correctly flagged at 99.82749/100. ACC-0931 remains the busy-merchant
control but belongs to the training subset and is not held-out evidence. These
accounts were chosen for demonstration after observing outcomes; they do not
form a new unbiased evaluation.

## Frozen-model stress pack

`backend.stress_frozen_model` created `results/stress_seed_2027/` with seed 2027
and changed scenario amount ranges and some timing offsets. It reused the V2
generator structure, feature engineering and observation period, rather than
independent real-world data. The existing model, feature schema and 0.95
threshold were applied without fitting or tuning on the new pack. Across 1,000
synthetic accounts (100 positive): TP 87, TN 900, FP 0, FN 13; precision 1.0,
recall 0.87, F1 0.93048 and false-alert rate 0.0. These results are synthetic
sensitivity evidence and cannot establish real-world or independently generated
robustness. The generator, data, account predictions and report are retained in
the separate stress directory; the runner refuses to overwrite it.

## Amount-aware trails

`GET /api/account/{id}/trails` retains its existing `trails` contract and adds
`amount_evidence`. Each step includes a gap in seconds and ratio to the prior
transaction; each junction includes bounded contemporaneous incoming/outgoing
amounts, transaction IDs, possible split and aggregation flags, and a context
truncation flag. Scans inspect at most 500 incoming and 500 outgoing edges per
junction. A selected path transaction is retained even when its context is
truncated. Totals can include unrelated transactions and can overlap between
alternative paths; they are not a flow allocation or proof of attribution. The
existing visual frontend does not yet display these added context fields.

## Case storage and integrity

The local case file uses a lock for threads in one server process, unique
same-directory temporary files, `flush`, `fsync` and atomic replacement. An
isolated restart test wrote a note, stopped the backend it launched and read the
note after a new backend process started. Multiple independent server processes
sharing one file are not synchronized; the file is not a tamper-proof audit log.
README documents safe port-conflict alternatives and stopping only the servers
started by the user. Vite's backend proxy can be changed with
`MULETRACE_BACKEND_URL`, without changing the dashboard design.

`backend.verify_integrity` matched the pre-existing freeze manifest, all 14
frozen artifacts (including the canonical V2 files, model and reports), and the
pre-existing PaySim results JSON. It writes a separate integrity report; no V2,
model or PaySim evaluation artifact was regenerated.

## Additional reference benchmarks

The [Elliptic Bitcoin transaction graph](https://www.kaggle.com/datasets/ellipticco/elliptic-data-set)
was downloaded separately. `backend.benchmark_elliptic` predicts **labeled
transaction** illicit versus licit status from three graph-degree features, with
steps 1–34 for training, 35–42 for validation and 43–49 for testing. Threshold
selection uses validation only. Unknown labels remain graph nodes but are
excluded from metric denominators. Same-timestep edges are assumed observable
by the end of the timestep; this is not transaction-arrival-time evaluation.
On 6,687 labeled test transactions: TP 15, TN 4,135, FP 2,383, FN 154;
precision 0.00626, recall 0.08876, F1 0.01169 and false-alert rate 0.36560.
This weak result is retained without tuning on the test set. The labels are
incomplete/nonrandom, and this Bitcoin transaction target and prevalence differ
from V2 account labels and PaySim transaction labels; metrics are not directly
comparable. Results are in `benchmarks/elliptic/results.json`, not the main
investigator workspace.

The official [IEEE-CIS competition data](https://www.kaggle.com/c/ieee-fraud-detection/data)
download endpoint returned HTTP 401 without authorized access. Competition data
is subject to its own rules; no terms were accepted and no data or benchmark
results were fabricated. It remains a methodological reference.

## Verification performed

The full backend test suite passed **42 tests** (including the original 33),
and the unchanged frontend test suite passed **4 tests**. The frontend
production build succeeded with an existing large-bundle warning. SHAP and
Starlette emitted dependency warnings during tests. The documented alternate
backend/frontend ports 8001/5174 were started as owned processes; a trails API
request through the Vite proxy returned HTTP 200 with 48 paths and 48 aligned
amount-evidence records. Those test processes were stopped without touching
other listeners. The tests include a real isolated backend restart, atomic write
failure preservation, threaded disposition history, existing API contracts,
scenario recovery artifacts and frozen-model stress-metric recomputation.
