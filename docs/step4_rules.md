# Step 4 behavioural rules: Policy C2 and validation

## Policy C2 correction: Model-Gated Critical Escalation (supersedes Master v5.0 Section 6.2)

Master v5.0 Section 6.2 originally defined `High` as `Critical rule OR score >= t_alert (excluding Critical)`, allowing R4 or R5 alone to flag an account as `High` and admit it to batch investigation. On the V2 validation split (`N = 200`: 20 synthetic positives, 180 legitimate accounts), R4 hit `105/180` (`58.3%`) legitimate accounts and R5 hit `83/180` (`46.1%`) legitimate accounts (`140/180` distinct legitimate accounts, `77.78%` FPR), because ordinary chronological cycles and 6-hour FIFO payment chains occur naturally in dense 1,000-account synthetic graphs.

To eliminate this false-alert burden without altering R1–R8 definitions or temporal search algorithms, **Policy C2 (Model-Gated Critical Escalation)** is approved as a controlled deviation from Master v5.0 Section 6.2:

- **Critical**: `critical_rule_hit AND (score is not None and score >= t_alert)` → **Flagged** (`batch_candidate = True`)
- **High**: Not Critical, and `(score is not None and score >= t_alert) OR (critical_rule_hit AND score is not None and score >= t_candidate)` → **Flagged** (`batch_candidate = True`)
- **Medium**: Not Critical or High, and `(critical_rule_hit OR normal_rule_hit OR (score is not None and score >= t_candidate))` → **Watchlist, not flagged** (`batch_candidate = True` only if `score is not None and score >= t_candidate`)
- **Low**: All remaining accounts → **Not flagged** (`batch_candidate = False`)

**Missing-score fallback**: When `score is None` (e.g., historical-cutoff requests or unavailable model features), an uncorroborated Critical rule hit remains `Medium` (watchlist) with an explicit `Model score is unavailable; uncorroborated critical rule hits remain Medium watchlist.` warning. Missing scores are never converted to zero, and bounded manual account lookup remains available for any valid account regardless of tier or candidate status.

**Provisional thresholds and Step 10**: `t_alert = 0.95` and `t_candidate = 0.005930501683070532` (in unit scale, selected on validation data) remain provisional uncalibrated values until Step 10 calibration and held-out evaluation.

### Validation-only policy comparison (`data_v2`, seed 42, `N = 200`: 20 pos, 180 leg)

| Policy | TP | FP | FN | TN | Precision | Recall | F1 | FPR | FDR | Batch Candidates |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Policy A (Frozen Model >= 0.95)** | 17 | 0 | 3 | 180 | 1.0000 | 0.8500 | 0.9189 | 0.0000 | 0.0000 | 22 (20 pos, 2 leg) |
| **Policy B (Original Combined Tier)** | 20 | 140 | 0 | 40 | 0.1250 | 1.0000 | 0.2222 | 0.7778 | 0.8750 | 160 (20 pos, 140 leg) |
| **Policy C2 (Approved Model-Gated)** | 20 | 2 | 0 | 178 | 0.9091 | 1.0000 | 0.9524 | 0.0111 | 0.0909 | 22 (20 pos, 2 leg) |

Under Policy C2 on validation, tier counts are **17 Critical, 5 High, 152 Medium, 26 Low** (`0` truncated searches; `NOT_EVALUABLE`: R6 = 4, R8 = 200). These are synthetic, uncalibrated validation results and must not be presented as real-world banking accuracy.

### Step 4 verification outcomes

- **Focused Step 4 & evaluation suite** (`test_step4_components.py`, `test_step4_rules_partial.py`, `test_step4_search_corrections.py`, `test_evaluation_contract.py` with `OMP_NUM_THREADS=1` outside sandbox for `TestClient` socket support): **41 passed** in 22.15s.
- **Complete backend suite** (`pytest -q --tb=short` with `OMP_NUM_THREADS=1` outside sandbox): **99 passed** in 143.87s.
- **Frontend tests & build**: **12/12** tests passed; `vite build` succeeded.
- **Artifact integrity**: **14/14** `models/freeze.json` SHA-256 hashes matched; `benchmarks/paysim/results.json` SHA-256 verified (`393f1cded738ad2d48c599ae6a3ba257abab26c4021fce90d66a4a01b3cd4274`).

## Search correction: current validation (supersedes the earlier snapshot below)

The earlier 500-edge neighbourhood construction was exhausted by every validation account: 16 at the account itself and 184 on the next expansion. It inspected 101,325 edge rows in this diagnostic, including 1,125 duplicate rows on the second expansion, before applying the temporal cycle test. The earlier counts below are retained as historical context, not current results.

R4 now searches cycles containing the requested account using its outgoing transaction anchors, sorted incoming/outgoing indexes and timestamp windows. A simple cycle containing the account has exactly one outgoing edge at that account; rotating the edge sequence permits one chronological wrap and then checks strict timestamp order. Cutoff-aware topological reverse reachability prunes only impossible closures. A verified cycle is reused for its participants. One verified cycle proves a HIT; other evidence is not exhaustively enumerated. Negative results require all eligible anchors to finish. Per-anchor limits remain in place; exhaustion produces NOT EVALUABLE unless a valid HIT has already been verified. Search truncation and cache reuse are reported separately.

R5 now assigns observed outgoing amounts to observed incoming credits using a six-hour FIFO association. An outgoing amount is allocated at most once per account, and each intermediate credit must have at least 60% allocated onward. The exact allocated amounts and supporting transaction IDs are available in rule evidence. This credits-only accounting association does not establish which funds moved: opening balances and missing transactions are not incorporated. An R5 NO HIT means no chain under this FIFO convention; it does not rule out other possible allocations. Verified paths are reused for their intermediate accounts. The layer predecessor search is limited to the actual six-hour timestamp range. The old 500-edge neighbourhood limits are no longer used by R4 or R5; the 2,000-examination per-anchor limits are unchanged.

A sequential run on the 200 validation accounts in saved-score order, on Windows 10 build 26300, AMD64 Family 23 Model 24, eight logical CPUs, took 54.58 seconds including 2.93 seconds to load and verify V2; the backend regression suite and focused tests ran concurrently for part of this measurement. R4: 121 HIT, 79 NO HIT, zero NOT EVALUABLE, zero searches reported truncated, 1,475,384 forward edge examinations, 10,192 anchors, 3,841,692 topological predecessor links examined, and 33 cached hits. R5: 98 HIT, 102 NO HIT, zero NOT EVALUABLE, zero searches reported truncated, 631 eligible path examinations, 1,075 anchors, 109,253 allocation input events, and 12 cached hits. These are search statistics, not counts of distinct fraud cases. Cache hits avoid repeated searches; work counts are execution-order dependent.

Using the unchanged validation-selected candidate threshold and provisional alert threshold, score-only admission remains 22 accounts: 20 positives and two legitimate accounts. Combined admission is 160: 20 positives and 140 legitimate accounts, giving candidate recall 20/20 and legitimate candidate burden 140/180. The combined tiers are 17 Critical, 143 High, 14 Medium and 26 Low. The provisional model-alert false-positive rate is 0/180; the combined Critical/High false-positive rate is 140/180 (77.78%). There were zero unresolved critical-rule evaluations in this run. This is synthetic validation evidence, not held-out or real-world performance, and the substantial false-alert burden is a serious practical limitation. Thresholds were not tuned on test data.

On the held-out examples, ACC-0251 is Critical with R4 and R5 hits; ACC-0491 is High with R4 and R5 hits despite its legitimate label. Training-subset merchant ACC-0931 is High due to R4 despite its legitimate control role. These are combined-rule results; the frozen model's own scores and alerts remain unchanged. A 72-hour chronological cycle demonstrates an association only, not common ownership or a traced flow, and ordinary synthetic transaction paths can satisfy the broad critical rule. This makes the current combined gate unsuitable for high-confidence operational prioritisation without further approved design work.

## Earlier Step 4 snapshot (historical)

This independent rule layer does not change the frozen 31-feature model. The model's ranking score and each rule are separate observations; neither establishes wrongdoing. This work has not passed Step 4 acceptance because local network searches are frequently truncated. A missing pattern in an incomplete search is not a confirmed absence.

## Input and cutoff

Explicit transaction inputs must include a status; only SETTLED and POSTED are considered. Missing statuses make the rules not evaluable. Full reversal processing is deferred to Step 7. For the verified canonical V2 files only, the rule layer checks all six SHA-256 values against the unchanged frozen manifest, and checks the manifest against its baseline hash before loading. V2 has no status or reversal fields: completion is inferred in memory from its synthetic balance-ledger construction. No status is added to the CSVs. This is a narrow Step 4 rule exception, not the full Step 7 status or reversal policy.

Rules exclude transactions later than the requested cutoff. Historical-cutoff requests cannot use the frozen model score: that model's features were not built as of arbitrary historical cutoffs. V2 observation begins 28 September 2026, as specified by its generator. Its last available transaction is the default rule cutoff. V2 timestamps are timezone-naive; UTC normalization is a comparison convention, not a verified timezone.

## Rules and limits

- R1: five distinct incoming senders in 24 hours and at least 60% of that value forwarded within 24 hours. Forwarding uses a bounded FIFO allocation so outgoing value is not counted repeatedly. R2: five distinct recipients in six hours. R3: at least 80% of one credit forwarded within 60 minutes, with outgoing value used at most once.
- R4: strictly chronological simple directed cycles of three to six edges and at most 72 hours. R5: at least three chronological edges, with at least 60% of each intermediate credit followed by observed outgoing value within six hours; only intermediate accounts qualify. Aggregate outgoing value is an association, not proof that the particular credit funded it.
- R6: at least three accounts with device or beneficiary link timestamps within seven days, corroborated by another hit. Device first-seen and beneficiary linked-at are observations, not proof of common control. Later device co-use is not evaluated, so the rule can miss associations.
- R7: four outgoing transfers within 24 hours, each between 90% and 99.9% inclusive of a configured INR 100,000 limit. This is a synthetic prototype setting, not a verified banking, UPI or regulatory limit.
- R8: 24-hour inflow at least five times the 30-day mean daily baseline, following at least 30 days inactive or an account age of at most 30 days. For dormancy the baseline precedes the inactive period. Zero days inside observed history count; missing history does not. Incomplete or zero baselines and incomplete activation windows are not evaluable. Genuinely new accounts generally lack the required 30-day history.

R4 and R5 are critical; other rules are normal. The local neighbourhood is capped at 500 transaction edges, with up to 2,000 examinations per anchor. These limits make responses bounded but frequently incomplete on V2. Search truncation is exposed and an absent finding in a truncated search is marked NOT_EVALUABLE. These limits are provisional and should not be mistaken for complete coverage. R1 and R3 use separate accounting allocations and are not evidence of ownership.

## Provisional tiers and candidate admission

Critical means a critical rule and model score at least 0.95; High means either, excluding Critical; Medium means another hit or score at least the candidate threshold, excluding higher tiers; Low covers the remainder. Only Critical and High are flagged. A Medium classification is a watchlist; a normal-rule-only Medium account is not automatically admitted to batch investigation. Batch admission includes flagged accounts plus scores at or above the candidate threshold. Missing scores are not replaced by zero; incomplete rules are reported. A tier with incomplete rules must not be interpreted as a clean bill of health.

The alert threshold is provisional at 0.95 (95/100), independent of the frozen alert field. The full-precision candidate threshold is 0.005930501683070532 (approximately 0.5931/100), selected using maximum candidate F1 on validation, ties to the higher threshold. This threshold is not a probability or an automatic alert. The previously measured score-only validation set contains 22 candidates, 20 labelled positives and 2 legitimate accounts; recall is 20/20 and legitimate burden is 2/180.

The combined exploratory calculation on the same validation split processed 200 accounts: 20 positives and 180 legitimate. It found 31 candidates, including 20 positives and 11 legitimate accounts; candidate recall was 20/20 and legitimate candidate burden 11/180. There were 3 Critical, 26 High, 96 Medium and 75 Low accounts. Model-score alerts alone produced 0/180 false positives; Critical/High classifications produced 9/180 (5%). R4 was not evaluable for 198 accounts and R5 for 187 because searches were incomplete; searches with positive findings can also have been truncated. Thus the combined figures describe the bounded implementation only; missed critical-rule findings may change them. They are not held-out results and were not used to tune thresholds.

Existing held-out model and baseline metrics, frozen artifacts, model feature schema, PaySim and Elliptic reports remain unchanged. Further validation must address network-search completeness and the remaining acceptance tests before Step 4 can be accepted.
