export const fmt = n => Number(n).toLocaleString('en-IN', {maximumFractionDigits: 2});
export const percent = n => `${(Number(n) * 100).toFixed(1)}%`;

// Phase 1 additive display formatting foundations (safe for null/NaN values).
export const fmtInt = n => n !== null && n !== undefined && n !== '' && Number.isFinite(Number(n)) ? Number(n).toLocaleString('en-IN', {maximumFractionDigits: 0}) : 'Unavailable';
export const fmtFixed = (n, digits = 1) => Number.isFinite(Number(n)) && n !== null && n !== '' ? Number(n).toFixed(digits) : 'Unavailable';
export const fmtMoney = (n, decimals = 2) => {
  const value = Number(n);
  if (!Number.isFinite(value) || n === null || n === '') return 'Unavailable';
  return `₹${value.toLocaleString('en-IN', {minimumFractionDigits: decimals, maximumFractionDigits: decimals})}`;
};
export const fmtScore = (n, digits = 1) => fmtFixed(n, digits);
export function metricRows(metrics) {
  return ['precision','recall','f1','false_alert_rate'].map(key => ({key,label:({precision:'Precision',recall:'Recall',f1:'F1 score',false_alert_rate:'False-alert rate'})[key],model:metrics.test[key]*100,baseline:metrics.baseline_test[key]*100}));
}
export function graphElements(graph, account, mode, trail, replayTx, shared = [], cycles = []) {
  if (!graph) return [];
  let nodes = [...graph.nodes], edges = [...graph.edges];
  let marked = [];
  if (['bridges','device','beneficiary'].includes(mode)) {
    const hidden = shared.filter(x => !x.direct_transfer && (mode === 'bridges' || x.kind === mode));
    const relevant = new Set(hidden.flatMap(x => [`${account}|${x.entity}`, `${x.account}|${x.entity}`]));
    edges = edges.filter(e => e.kind === 'link' && relevant.has(`${e.source}|${e.target}`));
    const used = new Set(edges.flatMap(e => [e.source,e.target]));
    nodes = nodes.filter(n => used.has(n.id) || n.id === account);
  }
  if (mode === 'fanin' || mode === 'fanout') {
    edges = edges.filter(e => e.kind === 'transfer' && (mode === 'fanin' ? e.target === account : e.source === account));
    const used = new Set(edges.flatMap(e => [e.source,e.target]));
    nodes = nodes.filter(n => used.has(n.id) || n.id === account);
  }
  if (mode === 'trail') marked = trail || [];
  if (mode === 'cycles') marked = cycles.flat();
  if (mode === 'replay' && replayTx) marked = [{source:replayTx.src_account,target:replayTx.dst_account,tx_id:replayTx.tx_id,amount:replayTx.amount,timestamp:replayTx.timestamp}];
  if (marked.length) {
    const present = new Set(nodes.map(x=>x.id));
    for (const e of marked) for (const id of [e.source,e.target]) if (!present.has(id)) {nodes.push({id,kind:'account'});present.add(id)}
    for (const e of marked) if (!edges.some(x=>x.tx_id===e.tx_id)) edges.push({...e,kind:'transfer',id:`evidence-${e.tx_id}`});
  }
  if (mode === 'cycles' && !marked.length) {edges=[];nodes=nodes.filter(n=>n.id===account)}
  const ids = new Set(marked.map(x=>x.tx_id));
  const focusMode = ['trail','replay','cycles'].includes(mode);
  return [...nodes.map(n=>({data:{...n,label:n.id,focus:n.id===account}})), ...edges.map(e=>({data:{...e,highlight:focusMode && ids.has(e.tx_id),dim:focusMode && !ids.has(e.tx_id)}}))];
}
export function trailView(response,index) {
  const trail=response?.trails?.[index] || [];
  const evidence=response?.amount_evidence?.[index];
  return {steps:evidence?.steps || trail, junctions:evidence?.junctions || [],
    searchTruncated:Boolean(response?.exploration_truncated), resultTruncated:Boolean(response?.result_truncated),
    hasAmountEvidence:Boolean(evidence)};
}

export function caseForInvestigation(disposition, transaction) {
  return disposition && (disposition.transaction_id || null) === (transaction?.tx_id || null) ? disposition : null;
}

// Positions reflect elapsed time, not transfer count. Duplicate allocation rows
// from overlapping FIFO paths represent the same observed transaction.
export function timelineItems(root, trace, history) {
  const input = root ? [root, ...(trace?.edges || [])] : (history?.transactions || []);
  const unique = new Map();
  for (const item of input) {
    const ms = Date.parse(item.timestamp);
    if (!item.tx_id || !Number.isFinite(ms) || unique.has(item.tx_id)) continue;
    unique.set(item.tx_id, {...item, src_account:item.src_account || item.source, dst_account:item.dst_account || item.target, ms});
  }
  const rows = [...unique.values()].sort((a,b)=>a.ms-b.ms || a.tx_id.localeCompare(b.tx_id));
  const span = rows.length ? rows[rows.length-1].ms-rows[0].ms : 0;
  return rows.map((row,i)=>({...row, position:span ? (row.ms-rows[0].ms)/span : 0, gap_seconds:i ? (row.ms-rows[i-1].ms)/1000 : null}));
}
