# Third-party software, datasets and development tools

This is an inventory of the inspected existing environment, not legal advice or a grant of rights. The project owner has not supplied a verified project license decision; no project license is asserted here. Check each distribution's full license notices, bundled components and obligations before redistribution. Metadata labels alone do not replace legal review. This list covers the 42 explicitly pinned Python requirements and direct npm dependencies; it is not a complete transitive-license audit.

## Python dependencies

Versions and license labels below were read from installed distribution metadata in the existing `.venv`, against the pins in `requirements.txt`. A license field marked as unverified or pointing to package files requires further review. Some wheels bundle additional libraries under separate terms.

| Distribution | Installed version | Inspected metadata license label |
|---|---|---|
| `annotated-doc` | 0.0.7 | MIT |
| `annotated-types` | 0.8.0 | MIT |
| `anyio` | 4.16.0 | MIT |
| `charset-normalizer` | 3.5.3 | MIT |
| `click` | 8.5.1 | BSD-3-Clause |
| `cloudpickle` | 3.1.3 | BSD-3-Clause |
| `colorama` | 0.4.6 | License :: OSI Approved :: BSD License |
| `fastapi` | 0.168.5 | MIT |
| `h11` | 0.16.0 | MIT |
| `idna` | 3.22 | BSD-3-Clause |
| `iniconfig` | 2.3.1 | MIT |
| `joblib` | 1.6.0 | BSD-3-Clause |
| `lightgbm` | 4.7.0 | MIT |
| `llvmlite` | 0.50.0 | Not specified in inspected metadata |
| `narwhals` | 2.31.0 | MIT |
| `networkx` | 3.6.1 | BSD-3-Clause |
| `numba` | 0.68.1 | BSD |
| `numpy` | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| `opentelemetry-api` | 1.46.2 | Apache-2.0 |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause |
| `pandas` | 3.1.2 | BSD-3-Clause |
| `pillow` | 13.0.0 | MIT-CMU |
| `pluggy` | 1.7.0 | MIT |
| `pydantic` | 2.14.4 | MIT |
| `pydantic_core` | 2.50.5 | MIT |
| `Pygments` | 2.21.1 | BSD-2-Clause |
| `pytest` | 9.2.0 | MIT |
| `python-dateutil` | 4.0.0 | BSD-3-Clause |
| `reportlab` | 5.2.0 | BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc. |
| `scikit-learn` | 1.9.1 | BSD-3-Clause |
| `scipy` | 1.17.1 | See installed package license metadata/files |
| `shap` | 0.51.0 | MIT License |
| `slicer` | 0.0.8 | License :: OSI Approved :: MIT License |
| `starlette` | 1.11.2 | BSD-3-Clause |
| `threadpoolctl` | 3.8.0 | BSD-3-Clause |
| `tqdm` | 4.70.2 | MPL-2.0 AND MIT |
| `typing-inspection` | 0.4.5 | MIT |
| `typing_extensions` | 4.16.0 | PSF-2.0 |
| `tzdata` | 2026.6 | Apache-2.0 |
| `uvicorn` | 0.58.0 | BSD-3-Clause |
| `httpx` | 0.29.0 | BSD-3-Clause |
| `pypdf` | 7.4.2 | BSD-3-Clause |

`httpx` also brings transitive dependencies such as `certifi` and `httpcore`; consult installed metadata and license files for those and all other transitive packages. The UTF-16 encoded requirements file was successfully read by the existing pip in a no-index dry run; fresh installation has not been verified.

## Frontend direct dependencies

Versions and license labels below are recorded in `frontend/package-lock.json` for the direct dependencies in `frontend/package.json`. The lockfile includes additional transitive dependencies which need their own notices reviewed.

| Package | Locked version | Lockfile license label |
|---|---|---|
| `@vitejs/plugin-react` | 4.7.0 | MIT |
| `cytoscape` | 3.35.1 | MIT |
| `lucide-react` | 0.468.0 | ISC |
| `react` | 18.3.1 | MIT |
| `react-dom` | 18.3.1 | MIT |
| `recharts` | 2.15.4 | MIT |
| `vite` | 6.4.6 | MIT |

## External data and benchmarks

- **PaySim:** the separately stored synthetic mobile-money dataset and report are documented in `docs/benchmark_and_adapter.md` and `benchmarks/paysim/results.json`; it is not Indian UPI data. The transaction-level benchmark uses chronological splits and sampled training negatives. Accounts may recur across splits. Its source page is <https://www.kaggle.com/datasets/ealaxi/paysim1>. Access or local possession does not establish redistribution rights; inspect the source's current dataset terms before sharing the archive.
- **Elliptic:** a separate Bitcoin transaction-graph experiment is saved in `benchmarks/elliptic/results.json`; unknown labels are excluded from metric denominators and same-timestep edges are assumed available. The held-out result is poor (precision about 0.0063, recall about 0.0888). Source: <https://www.kaggle.com/datasets/ellipticco/elliptic-data-set>. Check the actual dataset terms before redistribution. Its target differs from V2 and PaySim, so results are not directly comparable.
- **IEEE-CIS Fraud Detection:** the official competition dataset was unavailable to the prior benchmark attempt without authorized access. It remains an unexecuted methodological reference; no result is claimed. Source: <https://www.kaggle.com/c/ieee-fraud-detection/data>. Competition terms and access must be checked separately.
- **Organizer graph:** not supplied or integrated into the current workbench. Do not represent V2 as that graph or redistribute organizer data without confirmed permission.

Do not merge these external datasets into the frozen V2 data or apply the V2 model without a separately established feature contract and evaluation.

## AI development tools

OpenAI Codex/ChatGPT was used in the current development and audit conversation. The supplied assessment states that Antigravity produced earlier audit deliverables; its actual use for other development work has not been independently established here. The team should verify all required tool disclosures against the event's current rules. No external AI service is used by the running investigation application for case summaries.
