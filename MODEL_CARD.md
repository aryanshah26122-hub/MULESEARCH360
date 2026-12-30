# Model card: frozen V2 account ranking model

## Intended use and scope

The selected model is an existing frozen LightGBM account classifier stored in `models/hybrid.joblib`. It supports human prioritisation of independently generated V2 synthetic accounts; it does not prove wrongdoing, ownership or real-world fraud performance. The UI displays a model ranking score out of 100. The stored threshold is 0.95 in model units, equivalent to 95/100 in the UI. Its output is **not calibrated** and should not be described as a probability of wrongdoing.

The selected weights are LightGBM 1.0, Isolation Forest 0.0 and behavioural rule component 0.0. Tested nonzero mixtures did not outperform the selected model on validation. Isolation Forest's training-reference percentile and behavioural/graph signals remain separate investigation context. SHAP contributions explain the LightGBM output in raw log-odds; they do not explain the separate anomaly and rule signals.

## Frozen feature contract

The model's ordered 31-feature contract in `models/freeze.json` is:

1. `account_age_days`
2. `baseline_avg_amount`
3. `baseline_tx_per_day`
4. `recent_tx_count`
5. `recent_inflow_count`
6. `recent_outflow_count`
7. `total_inflow`
8. `total_outflow`
9. `max_daily_tx_count`
10. `max_daily_volume`
11. `historical_active_day_ratio`
12. `recent_active_day_ratio`
13. `dormancy_days`
14. `tx_burst_zscore`
15. `volume_burst_zscore`
16. `fan_in_degree`
17. `fan_out_degree`
18. `shared_device_degree`
19. `shared_beneficiary_degree`
20. `stable_counterparty_ratio`
21. `recurring_cadence_score`
22. `pass_through_15m`
23. `pass_through_60m`
24. `median_holding_minutes`
25. `holding_duration_std`
26. `matched_credit_available`
27. `graph_fan_in`
28. `graph_fan_out`
29. `graph_shared_devices`
30. `graph_shared_beneficiaries`
31. `graph_hidden_neighbours`

Account identifiers, `is_mule`, `ring_id`, scenario labels and manifest membership are excluded from those inputs. This schema exclusion does not establish cutoff invariance or absence of every leakage mechanism. Scenario APIs no longer expose synthetic manifest membership; the ordinary workbench uses observed cycle candidates.

## Split, selection and existing held-out results

The saved ring-grouped split contains 600 training, 200 validation and 200 test accounts. The chosen threshold and mixture were selected on validation; the saved test outputs are historical and have already been examined. Results below come from `models/evaluation.json`, using V2 seed 42 and full-graph transductive features. They are uncalibrated and potentially optimistic; the feature calculation has no arbitrary per-account prediction cutoff. The existing graph spans splits: the report records 46,908 cross-split transfer edges, 32 shared devices and 35 shared beneficiaries. Unlabeled cross-split graph context is a transductive limitation, not by itself proof of label leakage. Future-data invariance has not been established.

| Held-out V2 measure | Frozen LightGBM | Fixed amount/frequency baseline |
|---|---:|---:|
| Precision | 1.0000 | 0.5833 |
| Recall | 0.8500 | 0.3500 |
| F1 | 0.9189 | 0.4375 |
| False-alert rate | 0.0000 | 0.0278 |
| TP / TN / FP / FN | 17 / 180 / 0 / 3 | 7 / 175 / 5 / 13 |

The baseline flags a maximum daily transaction count of at least 50 or maximum daily volume of at least INR 100,000. The held-out results do not demonstrate real-world accuracy. Calibration, class weighting, validation early stopping, the exact v5 cutoff protocol and an identical-protocol B0-B3 comparison remain incomplete. The saved sensitivity study removes burst/pass-through features; it is not the missing behaviour-only B2 comparison.

## Exploratory candidate gate

The fixed post-hoc investigation gate is model alert OR burst with rapid pass-through OR burst with a hidden shared entity. On the previously evaluated V2 test split it reports TP 18, FP 8, FN 2, TN 172: recall 0.90, precision 0.6923, false-alert rate 0.0444. Rules alone report TP 10, FP 8, FN 10, TN 172. These signals may be correlated, the analysis is exploratory and not preregistered, and held-out outcomes had already been seen. Legitimate high-volume ACC-0491 is nominated by the expanded gate even though the frozen model does not flag it. This is not the required tier-based candidate gate and is not real-world validation. See `docs/engineering_update_v2.md`.

## Separate benchmarks and safeguards

The stress pack uses seed 2027 and changed synthetic scenario parameters but shares the generator family; it is not independent real-world validation. PaySim and Elliptic are separate transaction-level experiments with different targets and populations; see `THIRD_PARTY.md` and their saved reports. IEEE-CIS has not been run. Do not compare these metrics as equivalent tasks.

`models/freeze.json` records the feature order, threshold, weights and artifact hashes. The existing model, schema, scores and reports must not be overwritten for a new experiment. Retraining, calibration and replacement of freeze metadata require separate explicit approval and versioned outputs. The full-graph and cutoff limitations and incomplete temporal/taint correctness prevent a release-ready claim.

## Step 3 aggregate evaluation

The shared count-based metrics use 0.0 when a denominator is zero, including false discovery rate (FDR). Applying FDR to the saved V2 test confusion counts gives model FDR 0/17 = 0.0 and baseline FDR 5/12 = 0.4167. The saved report is not modified.

The newly calculated ring recall uses synthetic labeled groups and frozen held-out predictions: 3 detected / 4 complete test groups = 0.75; no groups touching test were excluded as incomplete. A group is detected when at least 50% of its labeled members are flagged. Groups touching the split are excluded if any labeled member lacks a prediction or is assigned elsewhere; groups with no member known to be in the split are outside its denominator. Membership is not included in aggregate responses. This differs from the historical any-member and 80% definitions; neither is overwritten. These are synthetic scenario groups, not independently discovered criminal rings. B2 remains pending separate Step 10 training approval.
