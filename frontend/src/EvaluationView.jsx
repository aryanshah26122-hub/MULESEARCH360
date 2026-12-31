import React from 'react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend
} from 'recharts';
import { fmtInt, fmtFixed, percent } from './utils';

function calcFdr(d) {
  if (!d) return null;
  if (d.false_discovery_rate != null) return Number(d.false_discovery_rate);
  if (d.fp != null && d.tp != null) {
    const denom = Number(d.fp) + Number(d.tp);
    return denom > 0 ? Number(d.fp) / denom : 0;
  }
  return null;
}

function calcAccuracy(d) {
  if (!d || d.tp == null || d.tn == null || d.fp == null || d.fn == null) return null;
  const total = Number(d.tp) + Number(d.tn) + Number(d.fp) + Number(d.fn);
  return total > 0 ? (Number(d.tp) + Number(d.tn)) / total : null;
}

function sampleCount(d) {
  if (!d) return null;
  if (d.rows != null) return Number(d.rows);
  if (d.tp != null && d.tn != null && d.fp != null && d.fn != null) {
    return Number(d.tp) + Number(d.tn) + Number(d.fp) + Number(d.fn);
  }
  return null;
}

function metricPct(val) {
  return val == null || !Number.isFinite(Number(val)) ? null : Number((Number(val) * 100).toFixed(1));
}

function SectionStatus({ status, label, onRetry }) {
  if (status?.loading) {
    return <div className="section-state" role="status">Loading {label}…</div>;
  }
  if (status?.error) {
    return (
      <div className="section-state error-state" role="alert">
        <span className="error-message">{status.error}</span>
        {onRetry && <button type="button" className="btn" onClick={onRetry}>Retry</button>}
      </div>
    );
  }
  return null;
}

function ConfusionMatrix({ title, subtitle, data }) {
  if (!data || data.tp == null || data.tn == null || data.fp == null || data.fn == null) {
    return (
      <div className="cm-box">
        <div className="cm-head">
          <h4>{title}</h4>
          {subtitle && <small className="muted">{subtitle}</small>}
        </div>
        <div className="section-state">Confusion counts unavailable.</div>
      </div>
    );
  }
  const tp = Number(data.tp), fn = Number(data.fn), fp = Number(data.fp), tn = Number(data.tn);
  const actualPos = tp + fn;
  const actualNeg = fp + tn;
  const total = actualPos + actualNeg;
  return (
    <div className="cm-box">
      <div className="cm-head">
        <h4>{title}</h4>
        {subtitle && <small className="muted tabular">{subtitle} · N = {fmtInt(total)}</small>}
      </div>
      <div className="table-wrap">
        <table className="cm-table">
          <thead>
            <tr>
              <th scope="col">Actual \ Predicted</th>
              <th scope="col" className="num">Predicted Positive</th>
              <th scope="col" className="num">Predicted Negative</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Actual Positive <small className="muted tabular">({fmtInt(actualPos)})</small></th>
              <td className="cm-cell cm-good">
                <strong className="tabular">{fmtInt(tp)}</strong>
                <small className="tabular">TP · {actualPos > 0 ? percent(tp / actualPos) : '—'}</small>
              </td>
              <td className="cm-cell cm-bad">
                <strong className="tabular">{fmtInt(fn)}</strong>
                <small className="tabular">FN · {actualPos > 0 ? percent(fn / actualPos) : '—'}</small>
              </td>
            </tr>
            <tr>
              <th scope="row">Actual Negative <small className="muted tabular">({fmtInt(actualNeg)})</small></th>
              <td className="cm-cell cm-warn">
                <strong className="tabular">{fmtInt(fp)}</strong>
                <small className="tabular">FP · {actualNeg > 0 ? percent(fp / actualNeg) : '—'}</small>
              </td>
              <td className="cm-cell cm-neutral">
                <strong className="tabular">{fmtInt(tn)}</strong>
                <small className="tabular">TN · {actualNeg > 0 ? percent(tn / actualNeg) : '—'}</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

const CHART_TOOLTIP_STYLE = {
  backgroundColor: '#FFFFFF',
  border: '1px solid #CBD5E1',
  borderRadius: '2px',
  fontSize: '12px',
  color: '#0F1B2D'
};

export default function EvaluationView({
  metrics, metricsStatus, onRetryMetrics,
  stress, stressStatus, onRetryStress,
  paysim, paysimStatus, onRetryPaysim,
  elliptic, ellipticStatus, onRetryElliptic,
  ranking, rankingStatus, onRetryRanking,
  recovery, recoveryStatus, onRetryRecovery,
  gate, gateStatus, onRetryGate
}) {
  const v2Test = metrics?.test || null;
  const v2Base = metrics?.baseline_test || null;
  const v2Count = sampleCount(v2Test);
  const v2Acc = calcAccuracy(v2Test);
  const v2Fdr = calcFdr(v2Test);
  const baseFdr = calcFdr(v2Base);

  const comparisonChartData = (v2Test && v2Base) ? [
    { metric: 'Precision', model: metricPct(v2Test.precision), baseline: metricPct(v2Base.precision) },
    { metric: 'Recall', model: metricPct(v2Test.recall), baseline: metricPct(v2Base.recall) },
    { metric: 'F1 score', model: metricPct(v2Test.f1), baseline: metricPct(v2Base.f1) },
    { metric: 'False-alert rate', model: metricPct(v2Test.false_alert_rate), baseline: metricPct(v2Base.false_alert_rate) },
    { metric: 'False discovery', model: metricPct(v2Fdr), baseline: metricPct(baseFdr) }
  ] : [];

  const stressMetrics = stress?.confusion_and_metrics || null;
  const stressFdr = calcFdr(stressMetrics);
  const stressChartData = stressMetrics ? [
    { metric: 'Precision', value: metricPct(stressMetrics.precision) },
    { metric: 'Recall', value: metricPct(stressMetrics.recall) },
    { metric: 'F1 score', value: metricPct(stressMetrics.f1) },
    { metric: 'False-alert rate', value: metricPct(stressMetrics.false_alert_rate) },
    { metric: 'False discovery', value: metricPct(stressFdr) }
  ] : [];

  const gateChartData = (gate?.test && gate?.rules_only_test) ? [
    { metric: 'Precision', gate: metricPct(gate.test.precision), rulesOnly: metricPct(gate.rules_only_test.precision) },
    { metric: 'Recall', gate: metricPct(gate.test.candidate_recall), rulesOnly: metricPct(gate.rules_only_test.candidate_recall) },
    { metric: 'False-alert rate', gate: metricPct(gate.test.false_alert_rate), rulesOnly: metricPct(gate.rules_only_test.false_alert_rate) }
  ] : [];

  const paysimTest = paysim?.lightgbm?.test || null;
  const ellipticTest = elliptic?.test || null;

  const externalRows = [
    {
      key: 'paysim',
      name: 'PaySim (LightGBM)',
      sourceType: paysimStatus?.loading ? 'Loading…' : paysimStatus?.error ? 'API error' : paysim?.available === false ? 'Unavailable' : 'Chronological synthetic mobile-money',
      split: paysim?.split || '—',
      n: sampleCount(paysimTest),
      positives: paysimTest?.positive ?? null,
      data: paysimTest,
      status: paysimStatus,
      onRetry: onRetryPaysim,
      note: 'Separate mobile-money transactions; accounts may recur across time splits; not Indian UPI data.'
    },
    {
      key: 'elliptic',
      name: 'Elliptic (Graph-degree)',
      sourceType: ellipticStatus?.loading ? 'Loading…' : ellipticStatus?.error ? 'Asset error' : 'Bitcoin transaction graph (static asset)',
      split: elliptic?.split || '—',
      n: sampleCount(ellipticTest),
      positives: ellipticTest ? Number(ellipticTest.tp) + Number(ellipticTest.fn) : null,
      data: ellipticTest,
      status: ellipticStatus,
      onRetry: onRetryElliptic,
      note: elliptic?.limitations || 'Incomplete nonrandom labels; same-timestep edges assumed available.'
    },
    {
      key: 'ieee',
      name: 'IEEE-CIS',
      sourceType: 'External competition dataset',
      split: '—',
      n: null,
      positives: null,
      data: null,
      status: null,
      onRetry: null,
      note: 'Unavailable: official competition download requires authorized access. No benchmark result is reported.'
    }
  ];

  return (
    <main className="eval-workstation" aria-label="Evaluation and benchmarking">
      {/* A. Evaluation Header */}
      <header className="eval-banner">
        <div className="eval-banner-main">
          <span className="desk-kicker">Model validation / performance analysis</span>
          <h2>Evaluation &amp; Benchmarking</h2>
          <p>
            Diagnostic validation across held-out synthetic accounts, synthetic stress perturbations, and external non-comparable benchmarks.
            Metrics reflect offline test splits and do not establish real-world production accuracy.
          </p>
        </div>
        <dl className="eval-meta-strip">
          <div>
            <dt>Primary model</dt>
            <dd>Validation-selected LightGBM</dd>
          </div>
          <div>
            <dt>Held-out evaluation</dt>
            <dd>{metrics?.evaluation || (metricsStatus?.loading ? 'Loading…' : 'Unavailable')}</dd>
          </div>
          <div>
            <dt>Selected threshold</dt>
            <dd className="tabular">{metrics?.validation_selected_threshold != null ? fmtFixed(metrics.validation_selected_threshold, 2) : 'Unavailable'}</dd>
          </div>
          <div>
            <dt>Primary API status</dt>
            <dd>
              {metricsStatus?.loading ? (
                <span className="observed-tag">Loading</span>
              ) : metricsStatus?.error ? (
                <span className="tier-badge tier-Critical">Offline / Error</span>
              ) : (
                <span className="eval-ok-tag">Loaded</span>
              )}
            </dd>
          </div>
        </dl>
      </header>

      {/* B. Key Performance Summary (Held-Out V2 Test Split) */}
      <section className="eval-band" aria-label="Key performance summary">
        <div className="eval-band-head">
          <div>
            <h3>Held-out V2 test summary</h3>
            <p className="muted">Account-level classification on the held-out V2 test split. Precision prevents analyst alert fatigue; recall &amp; low false negatives reduce missed mule accounts.</p>
          </div>
          {v2Count != null && <span className="observed-tag tabular">N = {fmtInt(v2Count)} accounts</span>}
        </div>
        <SectionStatus status={metricsStatus} label="V2 model metrics" onRetry={onRetryMetrics} />
        {!metricsStatus?.loading && !metricsStatus?.error && !v2Test && (
          <div className="section-state">V2 held-out test metrics unavailable.</div>
        )}
        {v2Test && (
          <div className="kpi-ledger">
            <div className="kpi-cell">
              <span>Precision</span>
              <strong className="tabular">{percent(v2Test.precision)}</strong>
              <small>Share of flagged accounts that are positive</small>
            </div>
            <div className="kpi-cell">
              <span>Recall</span>
              <strong className="tabular">{percent(v2Test.recall)}</strong>
              <small>Share of positive accounts flagged</small>
            </div>
            <div className="kpi-cell">
              <span>F1 score</span>
              <strong className="tabular">{percent(v2Test.f1)}</strong>
              <small>Harmonic mean of precision &amp; recall</small>
            </div>
            <div className="kpi-cell">
              <span>False-alert rate</span>
              <strong className="tabular">{percent(v2Test.false_alert_rate)}</strong>
              <small>Negative accounts falsely flagged</small>
            </div>
            <div className="kpi-cell">
              <span>False discovery</span>
              <strong className="tabular">{v2Fdr == null ? 'Unavailable' : percent(v2Fdr)}</strong>
              <small>Flagged accounts that are negative</small>
            </div>
            <div className="kpi-cell">
              <span>Accuracy</span>
              <strong className="tabular">{v2Acc == null ? 'Unavailable' : percent(v2Acc)}</strong>
              <small>Overall correct classifications</small>
            </div>
            <div className="kpi-cell">
              <span>PR-AUC</span>
              <strong className="tabular">{ranking?.pr_auc == null ? 'Unavailable' : percent(ranking.pr_auc)}</strong>
              <small>Ranking precision-recall area</small>
            </div>
          </div>
        )}
      </section>

      {/* C. Model Comparison (V2 Selected Model vs Threshold Baseline on identical split) */}
      <section className="eval-band" aria-label="Model comparison">
        <div className="eval-band-head">
          <div>
            <h3>V2 selected model vs. threshold baseline</h3>
            <p className="muted">Direct comparison on the identical 200 held-out V2 accounts, same target, and same split.</p>
          </div>
          <span className="observed-tag">Compatible split</span>
        </div>
        <SectionStatus status={metricsStatus} label="model comparison" onRetry={onRetryMetrics} />
        {!metricsStatus?.loading && !metricsStatus?.error && (!v2Test || !v2Base) && (
          <div className="section-state">Paired comparison unavailable.</div>
        )}
        {v2Test && v2Base && (
          <div className="eval-split-grid">
            <div className="chart-panel">
              <div className="chart-title">
                <h4>Metric comparison (% on held-out V2 test set)</h4>
                <small className="muted">Scale fixed 0–100%; higher is better for Precision/Recall/F1, lower is better for error rates.</small>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={comparisonChartData} layout="vertical" margin={{ top: 6, right: 24, left: 16, bottom: 6 }}>
                    <CartesianGrid stroke="#E2E8F0" horizontal={false} />
                    <XAxis type="number" domain={[0, 100]} unit="%" tick={{ fontSize: 11, fill: '#4B5A70' }} />
                    <YAxis type="category" dataKey="metric" width={110} tick={{ fontSize: 12, fill: '#0F1B2D' }} />
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} formatter={(v) => `${v}%`} />
                    <Legend wrapperStyle={{ fontSize: '12px' }} />
                    <Bar dataKey="model" name="V2 Selected Model" fill="#174B87" barSize={11} isAnimationActive={false} />
                    <Bar dataKey="baseline" name="V2 Threshold Baseline" fill="#8796AA" barSize={11} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">Metric</th>
                    <th scope="col" className="num">V2 Selected Model</th>
                    <th scope="col" className="num">V2 Baseline</th>
                    <th scope="col" className="num">Difference</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisonChartData.map((row) => {
                    const diff = row.model != null && row.baseline != null ? row.model - row.baseline : null;
                    return (
                      <tr key={row.metric}>
                        <td><b>{row.metric}</b></td>
                        <td className="num tabular">{row.model == null ? 'Unavailable' : `${row.model.toFixed(1)}%`}</td>
                        <td className="num tabular">{row.baseline == null ? 'Unavailable' : `${row.baseline.toFixed(1)}%`}</td>
                        <td className="num tabular">{diff == null ? '—' : `${diff >= 0 ? '+' : ''}${diff.toFixed(1)} pp`}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* D. Confusion Matrix */}
      <section className="eval-band" aria-label="Confusion matrices">
        <div className="eval-band-head">
          <div>
            <h3>Confusion matrices (V2 held-out test)</h3>
            <p className="muted">False positives trigger unnecessary analyst friction; false negatives miss flagged mule patterns. Synthetic labels do not prove criminal activity.</p>
          </div>
        </div>
        <SectionStatus status={metricsStatus} label="confusion matrices" onRetry={onRetryMetrics} />
        {!metricsStatus?.loading && !metricsStatus?.error && v2Test && (
          <div className="cm-grid">
            <ConfusionMatrix title="V2 selected model" subtitle="Held-out test split" data={v2Test} />
            <ConfusionMatrix title="V2 threshold baseline" subtitle="Same 200 accounts" data={v2Base} />
          </div>
        )}
      </section>

      {/* F. Network Recovery, Ranking & Candidate Gate */}
      <section className="eval-band" aria-label="Network recovery and candidate gate">
        <div className="eval-band-head">
          <div>
            <h3>Network recovery, ranking &amp; candidate gate</h3>
            <p className="muted">Aggregate ring-recovery and two-signal gate diagnostics on the V2 corpus.</p>
          </div>
        </div>
        <div className="eval-tri-grid">
          <div className="eval-subpane">
            <h4>Held-out ranking</h4>
            <SectionStatus status={rankingStatus} label="ranking report" onRetry={onRetryRanking} />
            {!rankingStatus?.loading && !rankingStatus?.error && !ranking && <div className="section-state">Ranking metrics unavailable.</div>}
            {ranking && (
              <>
                <dl className="kv-list">
                  <div><dt>PR-AUC</dt><dd className="tabular">{ranking.pr_auc == null ? 'Unavailable' : percent(ranking.pr_auc)}</dd></div>
                  <div><dt>Top-{ranking.top_50_count} precision</dt><dd className="tabular">{ranking.top_50_precision == null ? 'Unavailable' : percent(ranking.top_50_precision)}</dd></div>
                  <div><dt>Ring recall (50% rule)</dt><dd className="tabular">{ranking.ring_recovery?.ring_recall == null ? 'Unavailable' : percent(ranking.ring_recovery.ring_recall)}</dd></div>
                  <div><dt>Complete groups</dt><dd className="tabular">{fmtInt(ranking.ring_recovery?.evaluated_rings)}</dd></div>
                </dl>
                <p className="micro-note">{ranking.note}</p>
              </>
            )}
          </div>

          <div className="eval-subpane">
            <h4>Scenario-group recovery</h4>
            <SectionStatus status={recoveryStatus} label="network recovery" onRetry={onRetryRecovery} />
            {!recoveryStatus?.loading && !recoveryStatus?.error && !recovery && <div className="section-state">Network recovery unavailable.</div>}
            {recovery && (
              <>
                <dl className="kv-list">
                  <div><dt>Detected / evaluated</dt><dd className="tabular">{fmtInt(recovery.detected_rings)} / {fmtInt(recovery.evaluated_rings)}</dd></div>
                  <div><dt>Ring recall</dt><dd className="tabular">{recovery.ring_recall == null ? 'Unavailable' : percent(recovery.ring_recall)}</dd></div>
                  <div><dt>Excluded incomplete</dt><dd className="tabular">{fmtInt(recovery.excluded_incomplete_rings)}</dd></div>
                </dl>
                <p className="micro-note">{recovery.criterion}. {recovery.note}</p>
              </>
            )}
          </div>

          <div className="eval-subpane">
            <h4>Corroborated candidate gate</h4>
            <SectionStatus status={gateStatus} label="candidate gate" onRetry={onRetryGate} />
            {!gateStatus?.loading && !gateStatus?.error && !gate && <div className="section-state">Candidate gate unavailable.</div>}
            {gate && (
              <>
                <div className="chart-box-sm">
                  <ResponsiveContainer width="100%" height={150}>
                    <BarChart data={gateChartData} layout="vertical" margin={{ top: 4, right: 18, left: 8, bottom: 4 }}>
                      <CartesianGrid stroke="#E2E8F0" horizontal={false} />
                      <XAxis type="number" domain={[0, 100]} unit="%" tick={{ fontSize: 10, fill: '#4B5A70' }} />
                      <YAxis type="category" dataKey="metric" width={92} tick={{ fontSize: 11, fill: '#0F1B2D' }} />
                      <Tooltip contentStyle={CHART_TOOLTIP_STYLE} formatter={(v) => `${v}%`} />
                      <Bar dataKey="gate" name="Model + Rules Gate" fill="#174B87" barSize={9} isAnimationActive={false} />
                      <Bar dataKey="rulesOnly" name="Rules-only" fill="#8F4700" barSize={9} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <p className="micro-note">{gate.test?.note}</p>
              </>
            )}
          </div>
        </div>
      </section>

      {/* F2. Synthetic Stress Pack (Frozen V2 Model, Seed 2027) */}
      <section className="eval-band" aria-label="Synthetic stress pack">
        <div className="eval-band-head">
          <div>
            <h3>Synthetic stress pack (frozen V2 model)</h3>
            <p className="muted">Same generator family with altered seed and burst/cycle ranges. Synthetic robustness check only — not real-world validation.</p>
          </div>
          {stress && <span className="observed-tag tabular">Seed {stress.seed} · {fmtInt(stress.synthetic_accounts)} accounts</span>}
        </div>
        <SectionStatus status={stressStatus} label="synthetic stress report" onRetry={onRetryStress} />
        {!stressStatus?.loading && !stressStatus?.error && stress && (
          <div className="eval-split-grid">
            <div className="chart-panel">
              <div className="chart-title">
                <h4>Stress-pack performance ({fmtInt(stress.positive_accounts)} positive / {fmtInt(stress.synthetic_accounts - stress.positive_accounts)} negative)</h4>
                <small className="muted">{stress.method}</small>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height={220}>
                  <BarChart data={stressChartData} layout="vertical" margin={{ top: 6, right: 24, left: 16, bottom: 6 }}>
                    <CartesianGrid stroke="#E2E8F0" horizontal={false} />
                    <XAxis type="number" domain={[0, 100]} unit="%" tick={{ fontSize: 11, fill: '#4B5A70' }} />
                    <YAxis type="category" dataKey="metric" width={110} tick={{ fontSize: 12, fill: '#0F1B2D' }} />
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} formatter={(v) => `${v}%`} />
                    <Bar dataKey="value" name="Frozen V2 on Stress Pack" fill="#145A36" barSize={14} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="micro-note">{stress.variations} {stress.limitations}</p>
            </div>
            <ConfusionMatrix title="Stress-pack confusion matrix" subtitle={`Seed ${stress.seed}`} data={stressMetrics} />
          </div>
        )}
      </section>

      {/* E. External Benchmarks (Non-Comparable Context) */}
      <section className="eval-band" aria-label="External benchmarks">
        <div className="eval-band-head">
          <div>
            <h3>External benchmarks (non-comparable datasets)</h3>
            <p className="muted">Separate datasets, prediction targets, and feature sets. Do not compare these rows directly against V2 metrics.</p>
          </div>
          <span className="tier-badge tier-Medium">Non-comparable targets</span>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Benchmark</th>
                <th scope="col">Split &amp; distribution</th>
                <th scope="col" className="num">Precision</th>
                <th scope="col" className="num">Recall</th>
                <th scope="col" className="num">F1</th>
                <th scope="col" className="num">False-alert</th>
                <th scope="col" className="num">FDR</th>
                <th scope="col">Confusion (TP / TN / FP / FN) &amp; limitations</th>
              </tr>
            </thead>
            <tbody>
              {externalRows.map((row) => {
                const d = row.data;
                const fdr = calcFdr(d);
                return (
                  <tr key={row.key}>
                    <td>
                      <b>{row.name}</b>
                      <br />
                      <small className="muted">{row.sourceType}</small>
                    </td>
                    <td>
                      <span className="tabular">{row.split}</span>
                      {row.n != null && <><br /><small className="muted tabular">N = {fmtInt(row.n)}{row.positives != null ? ` · Pos = ${fmtInt(row.positives)}` : ''}</small></>}
                    </td>
                    <td className="num tabular">{d ? percent(d.precision) : '—'}</td>
                    <td className="num tabular">{d ? percent(d.recall) : '—'}</td>
                    <td className="num tabular">{d ? percent(d.f1) : '—'}</td>
                    <td className="num tabular">{d ? percent(d.false_alert_rate) : '—'}</td>
                    <td className="num tabular">{fdr == null ? '—' : percent(fdr)}</td>
                    <td>
                      {row.status?.error ? (
                        <div className="inline-retry">
                          <span className="error-message">{row.status.error}</span>
                          {row.onRetry && <button type="button" className="btn" onClick={row.onRetry}>Retry</button>}
                        </div>
                      ) : d ? (
                        <>
                          <span className="mono tabular">TP {fmtInt(d.tp)} / TN {fmtInt(d.tn)} / FP {fmtInt(d.fp)} / FN {fmtInt(d.fn)}</span>
                          <br />
                          <small className="muted">{row.note}</small>
                        </>
                      ) : (
                        <small className="muted">{row.note}</small>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* G. Limitations & Interpretation */}
      <section className="eval-band eval-limitations" aria-label="Limitations and interpretation">
        <h3>Limitations &amp; interpretation</h3>
        <ul className="limitation-list">
          <li><b>Synthetic &amp; benchmark boundaries:</b> V2 graph connections cross splits; PaySim accounts may recur across time splits; Elliptic labels are incomplete with same-timestep edges assumed available.</li>
          <li><b>Non-comparability:</b> Cross-model or cross-dataset comparisons are valid only when prediction targets, feature availability, and evaluation splits match.</li>
          <li><b>No proof of wrongdoing:</b> Risk scores, confusion counts, and network metrics are decision-support indicators, never definitive proof of fraud or criminal activity.</li>
          <li><b>Human review required:</b> Every flagged account or rule hit requires independent human investigator verification before action.</li>
        </ul>
      </section>
    </main>
  );
}
