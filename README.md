# MuleTrace 360

## Project Status

Prototype development.

**Human-review decision support only. Alerts and associations are not proof of wrongdoing. All primary prototype transactions are independently generated synthetic data.**

MuleTrace 360 helps financial-crime analysts investigate suspected mule accounts, rapid pass-through transfers, shared device/beneficiary bridges, and temporal cycles. It is a local React, Cytoscape, and FastAPI investigation prototype backed by the team's independently generated V2 synthetic dataset, with an isolated adapter for externally supplied organizer datasets. It does not connect to live banking systems or automatically block accounts.

Use synthetic or explicitly authorised data only. Do not commit confidential financial or personal information.

## System architecture & technology stack

- **Frontend**: React 18, Vite 6, Cytoscape.js (interactive account/device/beneficiary graph), Recharts, Lucide icons.
- **Backend**: FastAPI, Uvicorn, NetworkX (heterogeneous multigraph), Pandas/NumPy, LightGBM (frozen 31-feature model), SHAP (`TreeExplainer`), ReportLab (PDF case exports).
- **Storage**: Local CSV/JSON datasets (`data_v2/`), frozen model artifacts (`models/`), and single-process JSON case/disposition stores (`exports/`).

## Windows setup

You need Python 3.11, Node.js and npm, PowerShell, and this repository with its `data_v2/` and `models/` artifacts. Open PowerShell in the project root. A new virtual environment and frontend dependency installation were verified on Windows with Python 3.11.9, Node 24.13.0 and npm 11.6.2; a separate fresh checkout has not been verified.

Create a virtual environment if `.venv` does not already exist, and activate it:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
```

If PowerShell blocks activation, you can instead call `.\.venv\Scripts\python.exe` in place of `python` in the commands below. Do not create a new environment over an existing one merely to start the application.

Install the backend requirements and the frontend dependencies from the existing lockfile:

```powershell
python -m pip install -r requirements.txt
cd frontend
npm ci
cd ..
```

`npm ci` replaces the frontend's existing `node_modules` directory. If an install fails, retain the error message for diagnosis rather than changing package versions blindly.

## Start and stop the verified existing application

These startup commands were exercised against the existing environment in Step 1. Open two PowerShell terminals in the project root. In terminal 1:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

In terminal 2:

```powershell
cd frontend
npm run dev
```

Open <http://127.0.0.1:5173/>. The first request can take time while the graph and model load. Interactive API documentation is disabled. Press **Ctrl+C in each terminal you started** to stop its server.

If a port is occupied, inspect its owner; do not terminate unrelated programs:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000,5173 -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess
```

For example, use `--port 8001` for Uvicorn, then in the frontend terminal run:

```powershell
$env:MULETRACE_BACKEND_URL = 'http://127.0.0.1:8001'
npm run dev -- --port 5174
```

Open <http://127.0.0.1:5174/> in that case. The app is a local prototype and must not be exposed publicly. `MULETRACE_REQUIRE_AUTH=1` enforces authentication. Otherwise, authentication is enabled when a users file exists unless `MULETRACE_DISABLE_AUTH=1` is set; with no users file, requests are unauthenticated by default. Admin accounts require a second factor. The local file stores and process-local login lockout are not production infrastructure.

## Investigate

Enter a transaction ID such as `TX-0000105`, or enter an account ID. The complaint view shows the original transaction, observed chronological associations (up to 8 hops, 24h per-hop gap, 72h total window), bidirectional forward/backward tracing, temporal cycles (up to 6 edges within 72h), the interactive account/device/beneficiary graph, R1–R8 behavioural rule assessments with four risk tiers, SHAP log-odds explanations, and integer-paise FIFO/proportional taint accounting estimates (with cutoff and reversal handling). Select a connected account to inspect it; the complaint remains the root. Observe search and graph truncation notices.

The held-out example `ACC-0251` is flagged by the frozen model. `ACC-0491` is a held-out legitimate high-volume control not flagged by that model, although the threshold baseline flags it. `ACC-0931` is a merchant example from the training subset, not a held-out control. These examples were selected after evaluation and are not a new independent test.

Use Decision to save a local disposition and notes; Cases reopens saved investigations. PDF, JSON and GraphML exports are available. The default local files are `exports/investigations.json` and `exports/dispositions.json`. Storage is designed for one process; it is not a tamper-proof production audit log. The upload control verifies the installed V2 files only; it does not ingest arbitrary datasets.

## Frozen 31-feature model, V2 dataset & evaluation

- **Frozen model contract**: `models/freeze.json` locks the 31-feature schema, LightGBM model weights, and threshold. Ground-truth labels (`is_mule`, `ring_id`, `role`, `scenario_id`) are never used as detection features or exposed in normal investigation APIs.
- **SHAP explainability**: `shap.TreeExplainer` provides per-feature log-odds contributions aligned to the 31-feature vector, with explicit limitations disclosed in the UI and API.
- **V2 synthetic dataset & evaluation**: `data_v2/` is an independently generated synthetic dataset split into train, validation, and held-out test sets (`evaluation_split.csv`). Thresholds and weights are selected on validation and evaluated on held-out test data. Synthetic metrics do not establish real-world fraud detection accuracy.

## Organizer dataset integration

An isolated organizer adapter (`backend/organizer_adapter.py`) loads externally supplied `accounts`, `transfers`, `devices`, and `beneficiaries` CSV/JSON tables from `organizer_data/` using `config/schema_map.yaml` (when no explicit mapping is passed). It validates schemas, identifiers, references, positive finite amounts, and UTC timestamps, and computes deterministic SHA-256 fingerprints, a unique `run_id`, and row/graph counts.

- **API endpoints**: `GET /api/organizer/status` and `POST /api/organizer/load`.
- **Frontend**: The **Organizer data** tab displays availability, validation status, `run_id`, counts, SHA-256 fingerprints, and explicit model-isolation warnings (`scoring_available = false`).
- **Pending validation**: Actual organizer dataset validation is **pending** because real organizer data has not yet been supplied.

## Tests and integrity

From the project root:

```powershell
$env:MULETRACE_DATA_DIR = 'data_v2'
$env:PYTHONDONTWRITEBYTECODE = '1'
.\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -q
cd frontend
npm test
npm run build
cd ..
```

The local verification passed **179 Python tests**, **12 frontend tests** (`node --test`), and a **frontend production build** (`npm run build`, with a large JavaScript chunk warning). Do not run the dataset-generation pipeline or model-training script merely to start or test the app.

Verify the frozen manifest, its 14 listed artifacts and the PaySim report without rewriting the saved integrity report:

```powershell
.\.venv\Scripts\python.exe -c "from backend.verify_integrity import verify; print(verify())"
```

A matching result says `status: matched`. The verifier covers the files listed in `models/freeze.json`, the freeze manifest itself, and the PaySim report; it is not a checksum for every repository file.

## Known limitations

- **Organizer dataset validation is pending**: Actual organizer data has not yet been supplied. External organizer data is isolated from V2 scoring (`scoring_available = false`).
- **Synthetic data only**: The independent V2 data is synthetic and not evidence of real-world banking accuracy.
- **Model & evaluation**: The frozen V2 model is uncalibrated and uses full-graph transductive features. Its synthetic scores are ranking signals, not probabilities of wrongdoing.
- **Accounting & graph bounds**: FIFO and proportional taint values are accounting estimates, not proof of ownership or recovery. Graph, trail, and cycle searches are bounded and report truncation.
- **Local prototype**: Case data is local, single-process (`exports/investigations.json`, `exports/dispositions.json`), and not protected for production use. No automatic account restriction is performed.

## Project structure

```text
MULESEARCH360/
├── backend/          # FastAPI app, graph intelligence, tracing, cycles, accounting, organizer adapter
├── config/           # Schema mapping (schema_map.yaml) and rule configuration
├── data_v2/          # Frozen V2 synthetic dataset
├── docs/             # Benchmark, adapter, and demo documentation
├── exports/          # Local case/disposition stores and precomputed cycle exports
├── frontend/         # React + Vite + Cytoscape dashboard and frontend tests
├── models/           # Frozen LightGBM model artifacts and freeze.json
├── organizer_data/   # Git-ignored directory for external organizer datasets
└── tests/            # Pytest suite for backend, accounting, graph, and organizer adapter
```

See [DATA_CARD.md](DATA_CARD.md), [MODEL_CARD.md](MODEL_CARD.md), [THIRD_PARTY.md](THIRD_PARTY.md), [benchmark notes](docs/benchmark_and_adapter.md), [demo script](docs/demo_script.md), and [PostgreSQL deployment readiness](docs/postgres_deployment_readiness.md). Older reports describe the state at their own dates and may not reflect subsequent changes.
