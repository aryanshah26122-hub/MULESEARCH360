# Data sources, benchmark and organizer adapter

## Primary dataset

The primary dashboard uses the team's independently generated V2 synthetic
accounts, transfers, devices and beneficiaries. It is not the organizer's
common dataset. The model was trained and evaluated only on V2; do not transfer
its scores or metrics to another dataset. Ground-truth scenario membership is
used for demonstration selection and evaluation, never as a model feature.

## PaySim, separately

The official [PaySim Kaggle dataset](https://www.kaggle.com/datasets/ealaxi/paysim1)
is synthetic mobile-money data, not Indian UPI transactions. The archive is
stored separately under `benchmarks/paysim/` and excluded from Git because of
its size. `backend/benchmark_paysim.py` trains separate models; it does not
load, modify, retrain or merge the frozen V2 model or dataset.

The reproducible benchmark uses chronological transaction steps: train through
499, validation 500–599 and test 600 onward. It samples 2% of legitimate
training rows and keeps all fraud training rows; validation and test retain all
records in their time windows. The model uses transaction type, amount and
pre-transaction origin and destination balances. It excludes account IDs,
post-transaction balances, `isFlaggedFraud`, the target and step as predictive
inputs. Thresholds are selected on validation. Scores from the sampled training
distribution are not calibrated probabilities. The selected test window contains
103,591 transactions. Full results and confusion matrices are in
`benchmarks/paysim/results.json`; the dashboard's evaluation view displays a
summary. This is a transaction-level methodological benchmark; accounts may
recur across splits and the result is not an independent-network evaluation.
PaySim supplies no device or beneficiary links for this benchmark and its time
steps are hours, so no minute-level or shared-entity claims are made.

To repeat, retain the official archive at `benchmarks/paysim/paysim_kaggle.zip`
and run `.\.venv\Scripts\python.exe -m backend.benchmark_paysim` from the
project root. The resulting report is separate from V2.

## Organizer adapter

`backend.organizer_adapter.load_organizer_graph(directory, mapping=None, config_path=...)`
reads separate `accounts`, `transfers`, `devices` and `beneficiaries` CSV or JSON
records. When `mapping` is omitted, it automatically loads `config/schema_map.yaml`
and validates all four table mappings without silently inferring source columns.
It validates required columns, missing values, empty identifiers, duplicate
account/transaction IDs, unknown account references, self-transfers, positive
finite amounts, and UTC timestamps, returning normalized tables, a namespaced
NetworkX `MultiDiGraph`, deterministic SHA-256 input file fingerprints, a unique
`run_id`, UTC `created_at` timestamp, row/graph counts, explicit isolation
warnings, and `scoring_available=False`.

Isolated organizer API endpoints in `backend/app.py`:
- `GET /api/organizer/status`: inspects `organizer_data/` and returns availability,
  validation status, `run_id`, fingerprints, row/graph counts, and warnings.
- `POST /api/organizer/load`: loads and validates `organizer_data/` (404 if missing,
  422 if invalid).

The frontend provides an **Organizer data** tab displaying availability,
validation status, `run_id`, row/graph counts, SHA-256 fingerprints, and
explicit warnings that V2 model scoring is unavailable.

The adapter reads inputs only. It does not switch the dashboard dataset, train
or apply a model, infer missing data or claim compatibility with an unknown
organizer schema. When the organizer graph arrives, inspect its actual schema,
confirm timezone and semantics, validate the mapping and run a separate feature
and evaluation study before enabling scores. Empty device or beneficiary tables
still require their column headers.

## Known limits

- V2 evaluation uses a full observed graph with cross-split dependencies and is
  transductive; performance should not be generalized to unseen networks.
- Graphs, exports and searches are bounded and report truncation; an absent
  path or bridge is not proof that none exists.
- Replay uses the most recent 1,000 transactions, when an account has more.
- Temporal paths and the FIFO pass-through heuristic do not trace individual
  currency units and cannot establish wrongdoing.
- Disposition history is a local JSON file for one process, not a tamper-proof
  production audit log. No production security or privacy controls are provided.
