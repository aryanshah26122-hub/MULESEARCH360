# Local submission preparation

Keep the project directory structure intact. Include `backend/`, `frontend/` source and package lock (including `frontend/public/evaluation/`), `data_v2/`, `models/`, `exports/` required frozen graph artifacts, `results/` reports, `benchmarks/` result reports, `tests/`, `docs/`, `requirements.txt`, and README. Preserve `data/` as the V1 backup. The evaluation JSON copies in `frontend/public/evaluation/` are snapshots of the existing stress and Elliptic reports.

Before sharing, inspect local analyst notes and exports for information that should not be submitted. Do not include `.venv/`, `node_modules/`, build caches or large downloaded benchmark archives unless specifically required. Confirm the organizer's submission rules and any dataset redistribution restrictions. This file is a packaging checklist; no archive has been created or submitted.

Run the checks in the README and start both servers locally. Keep the frozen artifacts together; startup verifies the model manifest. Do not regenerate the V2 dataset or retrain the model to prepare the package.
