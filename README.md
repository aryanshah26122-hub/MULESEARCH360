# MuleTrace 360

**Human-review decision support only. Alerts and associations are not proof of wrongdoing. All primary prototype transactions are independently generated synthetic data.**

MuleTrace 360 is a local React, Cytoscape and FastAPI investigation prototype. It uses the team's V2 dataset, not the organizer's common graph. It does not connect to banks or block accounts. The current prototype is **not release-ready**: see Known limitations below.

## Windows setup

You need Python 3.11, Node.js and npm, PowerShell, and this repository with its `data_v2/` and `models/` artifacts. Open PowerShell in the project root. These are the intended fresh-install instructions; **a fresh checkout and clean installation have not yet been independently verified**. On the existing Windows environment, Python 3.11.9, Node 24.13.0 and npm 11.6.2 were present.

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

`npm ci` replaces the frontend's existing `node_modules` directory. The pip command was checked with `--dry-run --no-index` in the existing environment; a clean dependency download and installation remain unverified. If an install fails, retain the error message for diagnosis rather than changing package versions blindly.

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

Open <http://127.0.0.1:5173/>. The first request can take time while the graph and model load. The API documentation is at <http://127.0.0.1:8000/docs>. Press **Ctrl+C in each terminal you started** to stop its server.

If a port is occupied, inspect its owner; do not terminate unrelated programs:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000,5173 -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess
```

For example, use `--port 8001` for Uvicorn, then in the frontend terminal run:

```powershell
$env:MULETRACE_BACKEND_URL = 'http://127.0.0.1:8001'
npm run dev -- --port 5174
```

Open <http://127.0.0.1:5174/> in that case. The app is for local use; it has no authentication and must not be exposed publicly.

## Investigate

Enter a transaction ID such as `TX-0000105`, or enter an account ID. The complaint view shows the original transaction, observed chronological associations, the interactive account/device/beneficiary graph, evidence and investigation estimates. Select a connected account to inspect it; the complaint remains the root. The estimated FIFO and proportional views use different assumptions and do not prove ownership or recovery. Observe search and graph truncation notices.

The held-out example `ACC-0251` is flagged by the frozen model. `ACC-0491` is a held-out legitimate high-volume control not flagged by that model, although the threshold baseline flags it. `ACC-0931` is a merchant example from the training subset, not a held-out control. These examples were selected after evaluation and are not a new independent test.

Use Decision to save a local disposition and notes; Cases reopens saved investigations. PDF, JSON and GraphML exports are available. The default local files are `exports/investigations.json` and `exports/dispositions.json`. Storage is designed for one process; it is not a tamper-proof production audit log. The upload control verifies the installed V2 files only; it does not ingest arbitrary datasets.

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

The accepted existing-environment baseline was 55 backend tests, 12 frontend tests and a successful production build. These are regression checks, not proof that the later E1-E9 acceptance tests pass. The build reported a large JavaScript chunk warning. Do not run the dataset-generation pipeline or model-training script merely to start or test the app.

Verify the frozen manifest, its 14 listed artifacts and the PaySim report without rewriting the saved integrity report:

```powershell
.\.venv\Scripts\python.exe -c "from backend.verify_integrity import verify; print(verify())"
```

A matching result says `status: matched`. The verifier covers the files listed in `models/freeze.json`, the freeze manifest itself, and the PaySim report; it is not a checksum for every repository file.

## Known limitations

- The organizer graph is unavailable and not connected to the UI. The independent V2 data is synthetic and not evidence of real-world banking accuracy.
- Manifest-backed scenario selection is unavailable; the workbench can select observed cycle candidates without exposing injected scenario membership. Ground-truth labels remain restricted to local aggregate evaluation.
- The current chronological investigation and cycle limits do not yet meet the v5 contract; one explicitly topological helper ignores timestamps. Full E1-E9 acceptance remains incomplete.
- Proportional mixing supports a single seed and requires a reconciled ledger; shortfalls and reversals do not yet meet the required contract. FIFO and taint values are accounting estimates, not proof of ownership.
- V2 has no status or reversal field. The V2-specific compatibility policy described in [DATA_CARD.md](DATA_CARD.md) is approved in principle for Step 7, not implemented.
- The frozen model is uncalibrated and uses full-graph transductive features with no per-account prediction cutoff. Its synthetic scores are ranking signals, not probabilities of wrongdoing. The 31-feature contract and historical metrics must remain frozen until separately approved versioned work.
- The required R1-R8 engine, four tiers and complete B0-B3 comparison are not implemented. Newly calculated ring recall uses a 50% complete-group criterion; historical any-member and 80% results are not comparable. The exploratory candidate gate is not a validated replacement.
- Case data is local, single-process and not protected for production use. No automatic account restriction is performed.

See [DATA_CARD.md](DATA_CARD.md), [MODEL_CARD.md](MODEL_CARD.md), [THIRD_PARTY.md](THIRD_PARTY.md), [benchmark notes](docs/benchmark_and_adapter.md) and [demo script](docs/demo_script.md). Older reports describe the state at their own dates and may not reflect subsequent changes.
