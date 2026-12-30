# Step 5: Investigator Case and Explainability

## Case Response Contract

The `/api/account/{account}/explain` endpoint (and `/api/export/{account}/json`) returns the complete investigator case payload (`build_case_payload` in `backend/app.py`):

- **Account & Provenance (`provenance`)**:
  - `dataset_version`: `data_v2 (synthetic, seed 42)`
  - `model_version`: `LightGBM frozen v1 (31 features, uncalibrated)`
  - `prediction_cutoff`: default V2 observation end timestamp (or explicit historical cutoff)
  - `cutoff_is_snapshot`: `true` when using the dataset-end snapshot (`cutoff is None`)
  - `cutoff_note`: discloses that historical per-account cutoffs are pending Step 9
  - `investigation_time_range`: earliest and latest observed transfer timestamps and count for the account
  - `model_score_available`: boolean indicating whether a LightGBM score is available
- **Risk Assessment (`rule_assessment.classification`)**:
  - Uses Policy C2 (`backend/risk_tiers.py`) without duplicating logic in the frontend.
  - Tiers: `Critical` (flagged), `High` (flagged), `Medium` (watchlist, not flagged), `Low` (not flagged).
  - `batch_candidate`: `true` for flagged accounts or `score >= t_candidate` (`0.005930501683070532`).
  - `thresholds`: provisional `t_alert = 0.95` and `t_candidate = 0.005930501683070532`.
- **Behavioural Rule Evidence (`rule_assessment.rules`)**:
  - All 8 rules (`R1`–`R8`) include `rule_id`, `rule_name`, `severity`, `status` (`HIT`, `NO_HIT`, `NOT_EVALUABLE`), `triggered_condition`, `reason`, `evidence_tx_ids`, `evidence_transactions` (with `tx_id`, `src_account`, `dst_account`, `amount`, `timestamp`), `caveat`, and `warnings`.
  - `NOT_EVALUABLE` is never presented as `NO_HIT`. In particular, `R8` is `NOT_EVALUABLE` across all 200 V2 validation accounts due to insufficient pre-inactivity baseline history within the V2 observation window.
- **SHAP Model Explanations (`shap`)**:
  - `scale`: `raw LightGBM log-odds` (not fraud probability percentages)
  - `base_value`, `contributions` (with feature value, log-odds contribution, and direction), and `limitations` (explains LightGBM output only; does not establish causality).
- **Mitigating Evidence (`mitigating_evidence`)**:
  - Genuine observed signals (`stable_counterparty_ratio`, `recurring_cadence_score`, `pass_through_60m < 0.5`). Never fabricated and never derived from ground-truth labels.
- **Case Summary (`case_summary`)**:
  - Deterministic template (`backend/case_summary.py`, no external LLM) covering: risk tier & reason, strongest behavioural evidence, model contribution, network context, mitigating evidence, missing data & limitations, and human-review priority.
- **Warnings (`warnings`)**:
  - Aggregates rule-engine warnings (e.g., V2 inferred completion) and classification warnings (e.g., unavailable model score).

## Exports and Analyst Review

- `/api/export/{account}/json` and `/api/export/{account}/pdf` use `build_case_payload(account)` so exported reports contain risk tier, provenance, case summary, rule hits (`HIT` / `NOT_EVALUABLE`) with transaction IDs, mitigating observations, warnings, and analyst disposition.
- Graph exports (`/api/export/{account}/graph.json`, `/api/export/{account}/graphml`) remain bounded and exclude ground-truth labels (`is_mule`, `ring_id`, `scenario_id`, `role`).

## Alerts Endpoint & Tier Filtering Semantics (`/api/alerts`)

- **Policy C2 Flagged Alerts (default, `tier` omitted, `model_only=false`)**: Returns all accounts flagged under Policy C2 (`Critical` + `High`), sorted by `risk_score_desc`. Because only accounts with `score >= t_candidate` (or unavailable score) can be `Critical` or `High`, the endpoint evaluates the complete candidate pool and returns an exact `total` (`total_is_exact: true`, `103` accounts on V2: `94` Critical + `9` High, including `ACC-0031`).
- **Legacy Model-Only Alerts (`model_only=true`)**: Preserves the legacy `s.scores.alert == 1` (`score >= 95`) view (`94` accounts on V2).
- **Tier-Specific Filtering (`tier=Critical|High|Medium|Low`)**:
  - `Critical` and `High`: evaluate the complete `score >= t_candidate` pool (`total_is_exact: true`).
  - `Medium`: evaluates in `risk_score_desc` order with `offset + limit + 1` lookahead.
  - `Low`: filters to `score < t_candidate` (or unavailable score) and evaluates in `risk_score_asc` order with `offset + limit + 1` lookahead, still requiring full `RuleEngine.evaluate()` and Policy C2 classification so below-candidate accounts with rule hits (e.g., `ACC-0491`, `ACC-0931`) remain `Medium`.
- **Pagination & Total Counts**: Responses include `returned`, `offset`, `limit`, `has_more`, `total`, `total_is_exact`, and `sort_order`. When `Medium` or `Low` stops early via lookahead, `total` is `null` and `total_is_exact` is `false` rather than reporting the page cap as an exact total.
- **Remaining Performance Limitation (Step 6)**: Because ~87% of V2 accounts trigger at least one rule (R1–R6), `Low` tier queries with large page sizes (e.g., `limit=100`) still require hundreds of uncached `RuleEngine.evaluate()` calls and exceed 60s (`limit=25` completes in ~79.9s; `limit=10` in ~12.4s). Full rule/dataset caching and indexing remain deferred to Step 6.
- **Browser Verification Status**: Automated Chrome DevTools verification remains `BLOCKED` (`DevToolsActivePort` unavailable); manual verification instructions are provided for `http://127.0.0.1:5173`.

## Deferred Limitations Carried Forward

- `R8` remains `NOT_EVALUABLE` across V2 validation accounts.
- Model thresholds (`t_alert = 0.95`, `t_candidate = 0.005930501683070532`) remain provisional and uncalibrated until Step 10.
- Performance optimization (Step 6), multi-seed/shortfall/reversal taint corrections (Step 7), organizer ingestion (Step 8), and historical per-account cutoffs / trail limit updates (Step 9) remain pending.
- All data and metrics are from synthetic V2 (`seed 42`) and do not establish real-world banking accuracy.
