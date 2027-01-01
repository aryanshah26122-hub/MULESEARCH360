import React from 'react';
import { fmtInt, percent } from './utils';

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

function ConfusionMatrix({ title, data }) {
  if (!data || data.tp == null || data.tn == null || data.fp == null || data.fn == null) {
    return <div className="section-state">Confusion counts unavailable.</div>;
  }
  const tp = Number(data.tp), fn = Number(data.fn), fp = Number(data.fp), tn = Number(data.tn);
  const actualPos = tp + fn;
  const actualNeg = fp + tn;
  return (
    <div className="cm-box">
      <div className="cm-head">
        <h4>{title}</h4>
        <small className="muted tabular">N = {fmtInt(actualPos + actualNeg)}</small>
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
              <th scope="row">Actual Positive</th>
              <td className="cm-cell cm-good"><strong className="tabular">{fmtInt(tp)}</strong><small>TP · {actualPos > 0 ? percent(tp / actualPos) : '—'}</small></td>
              <td className="cm-cell cm-bad"><strong className="tabular">{fmtInt(fn)}</strong><small>FN · {actualPos > 0 ? percent(fn / actualPos) : '—'}</small></td>
            </tr>
            <tr>
              <th scope="row">Actual Negative</th>
              <td className="cm-cell cm-warn"><strong className="tabular">{fmtInt(fp)}</strong><small>FP · {actualNeg > 0 ? percent(fp / actualNeg) : '—'}</small></td>
              <td className="cm-cell cm-neutral"><strong className="tabular">{fmtInt(tn)}</strong><small>TN · {actualNeg > 0 ? percent(tn / actualNeg) : '—'}</small></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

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
  const stressMetrics = stress?.confusion_and_metrics || null;
  const paysimTest = paysim?.lightgbm?.test || null;
  const ellipticTest = elliptic?.test || null;
  const v2Acc = calcAccuracy(v2Test);

  const rows = [
    { name: 'V2 selected model', target: 'Held-out V2 accounts', data: v2Test },
    { name: 'V2 threshold baseline', target: 'Held-out V2 accounts', data: v2Base },
    { name: 'Synthetic stress pack', target: 'Alternate seed/params', data: stressMetrics },
    { name: 'PaySim', target: 'Mobile-money transactions', data: paysimTest },
    { name: 'Elliptic', target: 'Bitcoin transactions', data: ellipticTest },
    { name: 'IEEE-CIS', target: 'Unavailable (authorized access required)', data: null }
  ];

  return (
    <main className="evaluation-page">
      <div>
        <h2 className="eval-title">Model Evaluation</h2>
        <p className="eval-subtitle">Held-out synthetic V2 performance and separate benchmark comparisons; synthetic results do not establish real-world accuracy.</p>
      </div>

      <SectionStatus status={metricsStatus} label="V2 model metrics" onRetry={onRetryMetrics} />

      {v2Test && (
        <div>
          <p className="eval-scope-note">Held-out synthetic V2 test, N = {fmtInt(Number(v2Test.tp) + Number(v2Test.tn) + Number(v2Test.fp) + Number(v2Test.fn))}</p>
          <div className="eval-metrics-grid">
            <div className="eval-metric-card"><span className="eval-metric-label">Precision</span><strong className="eval-metric-value">{percent(v2Test.precision)}</strong><span className="eval-metric-desc">Flagged accounts that are positive</span></div>
            <div className="eval-metric-card"><span className="eval-metric-label">Recall</span><strong className="eval-metric-value">{percent(v2Test.recall)}</strong><span className="eval-metric-desc">Positive accounts caught</span></div>
            <div className="eval-metric-card"><span className="eval-metric-label">F1 Score</span><strong className="eval-metric-value">{percent(v2Test.f1)}</strong><span className="eval-metric-desc">Harmonic mean of precision &amp; recall</span></div>
            <div className="eval-metric-card"><span className="eval-metric-label">Accuracy</span><strong className="eval-metric-value">{v2Acc == null ? 'Unavailable' : percent(v2Acc)}</strong><span className="eval-metric-desc">Overall correct classifications</span></div>
          </div>
        </div>
      )}

      {v2Test && (
        <div className="eval-two-col">
          <section className="eval-panel">
            <ConfusionMatrix title="V2 Selected Model — Held-Out Confusion Matrix" data={v2Test} />
          </section>
          <section className="eval-panel">
            <h3 className="eval-reading-title">Plain-language reading</h3>
            <p className="eval-reading-text">
              {fmtInt(v2Test.tp)} of {fmtInt(Number(v2Test.tp) + Number(v2Test.fn))} positives caught,{' '}
              {fmtInt(v2Test.fn)} missed, {fmtInt(v2Test.fp)} false alerts among{' '}
              {fmtInt(Number(v2Test.fp) + Number(v2Test.tn))} negatives.
            </p>
            <p className="eval-reading-text muted">
              Synthetic V2 results do not establish real-world fraud detection accuracy.
            </p>
          </section>
        </div>
      )}

      <section className="eval-table-card">
        <h3 className="eval-table-heading">Dataset Comparison</h3>
        <div className="table-wrap">
          <table className="eval-table">
            <thead>
              <tr>
                <th>Dataset / Model</th>
                <th>Target</th>
                <th className="num">Precision</th>
                <th className="num">Recall</th>
                <th className="num">F1</th>
                <th className="num">False-alert rate</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr key={r.name} className={r.name === 'V2 selected model' ? 'is-selected' : undefined}>
                  <td><b>{r.name}</b></td>
                  <td className="muted">{r.target}</td>
                  <td className={`tabular num ${r.data ? '' : 'muted'}`}>{r.data ? percent(r.data.precision) : 'Unavailable'}</td>
                  <td className={`tabular num ${r.data ? '' : 'muted'}`}>{r.data ? percent(r.data.recall) : 'Unavailable'}</td>
                  <td className={`tabular num ${r.data ? '' : 'muted'}`}>{r.data ? percent(r.data.f1) : 'Unavailable'}</td>
                  <td className={`tabular num ${r.data ? '' : 'muted'}`}>{r.data ? percent(r.data.false_alert_rate) : 'Unavailable'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <details className="eval-methodology">
        <summary>Technical Details &amp; Methodology</summary>
        <div className="eval-methodology-body">
          <SectionStatus status={stressStatus} label="stress pack" onRetry={onRetryStress} />
          <SectionStatus status={paysimStatus} label="PaySim" onRetry={onRetryPaysim} />
          <SectionStatus status={ellipticStatus} label="Elliptic" onRetry={onRetryElliptic} />
          <SectionStatus status={rankingStatus} label="ranking" onRetry={onRetryRanking} />
          <SectionStatus status={recoveryStatus} label="network recovery" onRetry={onRetryRecovery} />
          <SectionStatus status={gateStatus} label="candidate gate" onRetry={onRetryGate} />
          <p className="muted">
            V2 uses full-graph transductive features with validation-selected thresholds and weights.
            PaySim accounts may recur across chronological splits. Elliptic labels are incomplete and same-timestep edges are assumed available.
            Datasets and prediction targets are not directly comparable.
          </p>
          {v2Test && (
            <p className="muted">
              V2 held-out FDR: {percent(calcFdr(v2Test))}.{' '}
              {ranking && <>PR-AUC: {percent(ranking.pr_auc)} · Top-{ranking.top_50_count} precision: {percent(ranking.top_50_precision)}. </>}
              {recovery && <>Ring recovery: {recovery.detected_rings}/{recovery.evaluated_rings}. </>}
              {gate?.test && <>Corroborated gate precision: {percent(gate.test.precision)}, recall: {percent(gate.test.candidate_recall)}.</>}
            </p>
          )}
        </div>
      </details>
    </main>
  );
}
