# Temporal cycles and initial model evaluation

All records are synthetic. Human-review decision support only: a chronological
cycle is an observed association, not proof of wrongdoing or attribution of
particular funds. Transfers may overlap with legitimate activity.

`backend.temporal_cycles.detect_temporal_cycles` independently indexes observed
transfers in both directions. Its default interval ends just after the latest
transfer and covers the preceding 30 days. It considers 3-5 edge simple cycles,
strictly increasing times and a 15- or 60-minute elapsed-time window. Reverse
reachability prunes forward searches; each anchor has a separate maximum of
5,000 examined edges. Index construction and output size are not bounded by that
limit. Truncated anchors make the search incomplete. Indexes and candidate
storage can require substantial memory on larger datasets. No scenario labels
or manifest records enter detection. `exports/temporal_cycles_15m.json` holds
candidates saved before manifest comparison. All five documented injected
cycles were recovered in the 15-minute run.

Run the model experiment from the repository root in PowerShell:

```powershell
# The selected model is frozen; this command checks validation sensitivity only.
.\.venv\Scripts\python.exe -m backend.validation_sensitivity
$env:MULETRACE_DATA_DIR = 'data_v2'
.\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -q
```

The study writes a separate `models/sensitivity_latest.json`, reads existing V2 files and does not run the dataset generator. The
selected model and its reports are frozen in `models/freeze.json`; startup
checks their hashes. Do not rerun training over the frozen model. The
existing split is used unchanged. LightGBM and Isolation Forest fit on training
accounts; model settings, mixture and threshold are chosen on validation. The
threshold baseline and selected model are evaluated on the same 200 held-out
accounts. The selected mixture is currently 100% LightGBM, 0% anomaly, 0%
rules. This is not evidence that the other components add predictive value.

The features describe the whole observed graph, including connections across
splits. This is a transductive experiment, not an independent-network or
future-time evaluation. The audit counted 46,908 cross-split transfer records,
32 shared devices and 35 shared beneficiaries spanning splits. Ring grouping
alone does not eliminate these dependencies. Synthetic data and a single test
split limit generalisation; these metrics do not establish real-world accuracy.
The ablation removes the reported burst and pass-through features and evaluates
a separately fitted supervised model; it is a sensitivity check, not a
controlled attribution of causal importance or a comparison of identical models.

The validation-only rerun found F1 0.9189 for each of the tested mixtures:
LightGBM alone and the two non-zero blends tied; neither blend improved on
the selected model. The independently fitted ablation reached validation F1
1.0 after removing burst and pass-through features. This small synthetic
validation set cannot establish real-world generalisation or causal feature
importance. The held-out report is retained unchanged. Merchant ACC-0931 was
in the training split; its model score is approximately 0.0278/100, below the
95/100 threshold, while the fixed baseline flags it. This is an in-sample
negative control, not held-out evidence.
