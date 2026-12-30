# MuleTrace 360

**Human-review decision support only — not proof of wrongdoing. All prototype transaction data is synthetic.**

MuleTrace 360 is a local React/Cytoscape and FastAPI investigation prototype.
Its primary data is the team's **independently generated V2 synthetic dataset**;
it is not the organizer's common graph. No account is blocked automatically.

## Run on Windows

Open PowerShell in the project folder. The existing `.venv` and the frozen
`models/` and `data_v2/` artifacts must be present. If dependencies are missing:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm install
cd ..
```

Open **two PowerShell terminals** in the project folder. In the first:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

In the second:

```powershell
cd frontend
npm run dev
```

Open **http://127.0.0.1:5173/**. The first API request may take a short time as
the model and graph load. Stop each server with Ctrl+C. API documentation is at
http://127.0.0.1:8000/docs. Vite proxies `/api` to the local backend. The
frontend production bundle can be built using `npm run build` in `frontend`.

## Investigation

The alert queue switches between the selected model and the fixed threshold
baseline. Search or select an injected scenario to open an account. The graph
supports account navigation, hidden shared-entity bridges, time-respecting
trails and a replay slider. Cases can be saved locally and exported as PDF/JSON;
GraphML and graph JSON export the bounded ego-network. All graphs and trails
are associations, not proof of attribution of particular funds.

The current score is LightGBM only: validation-selected weights for Isolation
Forest and rules were zero. Their independent observations remain available as
context. SHAP contributions describe LightGBM log-odds. The selected model
and inputs are checked against `models/freeze.json`; do not run the dataset
generation pipeline merely to start the application. Analyst dispositions and
their history are stored in `exports/dispositions.json`. This single-process
local prototype has no authentication or concurrency control: do not expose it
to a public network.

## Tests

```powershell
$env:MULETRACE_DATA_DIR = 'data_v2'
.\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -q
cd frontend
npm test
npm run build
```

See [evaluation and limitations](docs/phase_a_b_notes.md), [benchmark and
adapter notes](docs/benchmark_and_adapter.md), [demo script](docs/demo_script.md)
and [submission checklist](docs/submission_checklist.md).

## Port conflicts and clean shutdown

Before starting, check the two default ports in PowerShell:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000,5173 -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess
```

If a port is occupied, inspect the owning process; do not terminate an unrelated
program. For example, use backend port 8001 in the first terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

Then in the second terminal set the proxy address and choose frontend port 5174:

```powershell
cd frontend
$env:MULETRACE_BACKEND_URL = 'http://127.0.0.1:8001'
npm run dev -- --port 5174
```

Open http://127.0.0.1:5174/ and press Ctrl+C in each terminal to stop only
those servers. Notes persist at `exports/dispositions.json` after restart.
Writes use a same-directory temporary file and atomic replacement; history is
protected within one server process, not across multiple server processes.

Amount-aware trail evidence is available in the existing trails API response as
`amount_evidence`: time gaps, ratios, bounded local incoming/outgoing context
and supporting transaction IDs. These totals are observations, not allocation
of particular funds. Context scans may be truncated and are marked accordingly.
The workbench displays these fields in Amount-aware trails. See [technical report](docs/technical_quality_report.md).

## Investigation workflow

Open Investigate and enter a V2 account ID or transaction ID. A transaction opens a bounded complaint trace; its FIFO allocation is an estimate with unknown opening balances assumed zero, and is not proof of ownership. The trace scans at most 30,000 events within 72 hours and five hops. Check the conservation and truncation notices. Simultaneous receipts are not chained. Estimated received totals can count the same hypothetical funds at successive accounts.

The dataset selector verifies all four canonical V2 CSVs against the installed files before opening the existing V2 screening queue; it does not import or screen an unrelated dataset. The frozen model has not been established as compatible with other datasets. Saved account decisions are in Cases; groups are based on observed cycle links, not proof of criminal rings. Evaluation reports PR-AUC, precision among the top 50 held-out accounts, and the fraction of synthetic manifest groups with a held-out member flagged. The latter uses ground truth only for evaluation and is not independent real-world validation.
