"""Deterministic Step 5 case provenance, rule metadata enrichment, and summary."""

RULE_METADATA = {
    'R1': {'name': 'Fan-in', 'condition': '5+ distinct senders in 24h and >=60% value forwarded within 24h'},
    'R2': {'name': 'Fan-out', 'condition': '5+ distinct recipients in 6h'},
    'R3': {'name': 'Rapid pass-through', 'condition': '>=80% of a credit forwarded within 60 minutes'},
    'R4': {'name': 'Cycle', 'condition': '3-6 account simple cycle with strictly increasing timestamps within 72h'},
    'R5': {'name': 'Layer chain', 'condition': '3+ hops with >=60% FIFO onward allocation per intermediate within 6h'},
    'R6': {'name': 'Shared device/beneficiary', 'condition': '3+ accounts sharing a device or beneficiary within 7 days, corroborated by another rule'},
    'R7': {'name': 'Structuring', 'condition': '4+ transfers in 24h between 90% and 99.9% of configured INR 100,000 limit'},
    'R8': {'name': 'Dormant/new wake-up', 'condition': '30+ days inactive or age <=30 days, then 24h inflow >=5x 30-day mean baseline'},
}

TIER_EXPLANATIONS = {
    'Critical': 'Assigned Critical (flagged) because a critical behavioural rule triggered and the model score is at or above the alert threshold.',
    'High': 'Assigned High (flagged) because either the model score is at or above the alert threshold, or a critical rule triggered with at least candidate-level model corroboration.',
    'Medium': 'Assigned Medium (watchlist, not flagged) because rule evidence or candidate-level model score is present without alert-level or model-corroborated critical escalation.',
    'Low': 'Assigned Low (not flagged) because no rule triggered and the model score is below the candidate threshold.',
}


def enrich_rules(rules, transfers_df, tx_index=None):
    """Attach rule names, triggered conditions, and observed evidence transaction details."""
    all_tx_ids = {tid for r in rules for tid in r.get('evidence_tx_ids', [])}
    tx_lookup = {}
    if all_tx_ids and tx_index is not None:
        for tid in all_tx_ids:
            if tid in tx_index:
                tx_lookup[tid] = tx_index[tid]
    elif all_tx_ids and transfers_df is not None and not transfers_df.empty:
        subset = transfers_df[transfers_df['tx_id'].isin(all_tx_ids)]
        for row in subset.to_dict('records'):
            tx_lookup[str(row['tx_id'])] = {
                'tx_id': str(row['tx_id']),
                'src_account': str(row['src_account']),
                'dst_account': str(row['dst_account']),
                'amount': float(row['amount']),
                'timestamp': str(row['timestamp']),
            }
    enriched = []
    for r in rules:
        meta = RULE_METADATA.get(r['rule_id'], {'name': r['rule_id'], 'condition': ''})
        ev_txs = [tx_lookup[tid] for tid in r.get('evidence_tx_ids', []) if tid in tx_lookup]
        enriched.append({
            **r,
            'rule_name': meta['name'],
            'triggered_condition': meta['condition'],
            'evidence_transactions': ev_txs,
        })
    return enriched


def build_case_summary(account_id, evidence, rule_assessment, provenance):
    """Build a deterministic, structured plain-language summary from actual case fields."""
    cls = rule_assessment['classification']
    tier = cls['tier']
    rules = rule_assessment['rules']
    hits = [r for r in rules if r.get('hit') is True]
    not_eval = [r for r in rules if r.get('hit') is None]
    score = rule_assessment.get('model_score')
    score_available = cls.get('model_score_available', score is not None)

    # 1. Risk tier & reason
    tier_reason = TIER_EXPLANATIONS.get(tier, f'Assigned {tier} review tier.')

    # 2. Strongest observed behavioural evidence
    if hits:
        hit_labels = ', '.join(f"{r['rule_id']} ({r.get('rule_name', r['rule_id'])}, {len(r.get('evidence_tx_ids', []))} tx)" for r in hits)
        behaviour_text = f"Observed behavioural rule hits: {hit_labels}."
    elif evidence.get('suspicious_evidence'):
        sigs = ', '.join(e['signal'] for e in evidence['suspicious_evidence'])
        behaviour_text = f"No R1-R8 rule hit; auxiliary behavioural signals observed: {sigs}."
    else:
        behaviour_text = 'No behavioural rules triggered.'

    # 3. Model contribution
    if score_available and score is not None:
        contribs = (evidence.get('shap') or {}).get('contributions') or []
        pos_c = [c for c in contribs if c['contribution_log_odds'] > 0][:2]
        neg_c = [c for c in contribs if c['contribution_log_odds'] < 0][:2]
        pos_str = ', '.join(f"{c['feature']} (+{c['contribution_log_odds']:.3f})" for c in pos_c) or 'none'
        neg_str = ', '.join(f"{c['feature']} ({c['contribution_log_odds']:.3f})" for c in neg_c) or 'none'
        model_text = (
            f"LightGBM ranking score is {score:.2f}/100 (provisional alert threshold {evidence.get('threshold', 95.0):.1f}/100). "
            f"Top increasing log-odds features: {pos_str}; top decreasing: {neg_str}."
        )
    else:
        model_text = 'Model score is unavailable for this request; assessment reflects rule evidence only.'

    # 4. Network evidence
    g = evidence.get('graph') or {}
    shared_count = len(g.get('shared_entities') or [])
    cycle_count = len(g.get('temporal_cycles_15m') or [])
    network_text = (
        f"Observed network context: fan-in {g.get('fan_in', 0)}, fan-out {g.get('fan_out', 0)}, "
        f"{shared_count} shared-entity links, {cycle_count} 15-minute temporal cycles."
    )

    # 5. Mitigating evidence
    mit = evidence.get('mitigating_evidence') or []
    if mit:
        mit_text = 'Mitigating observations: ' + '; '.join(m['reason'] for m in mit[:2])
    else:
        mit_text = 'No configured mitigating observations were recorded; absence of mitigating signals does not establish wrongdoing.'

    # 6. Missing information & limitations
    lim_parts = []
    if not_eval:
        lim_parts.append('NOT_EVALUABLE rules: ' + ', '.join(r['rule_id'] for r in not_eval))
    if not score_available:
        lim_parts.append('model score unavailable')
    if provenance.get('cutoff_is_snapshot'):
        lim_parts.append('frozen score reflects dataset-end snapshot rather than a historical cutoff')
    lim_parts.append('provisional uncalibrated thresholds on synthetic V2 data')
    limitations_text = 'Limitations and missing information: ' + '; '.join(lim_parts) + '.'

    # 7. Suggested human-review priority
    if tier in ('Critical', 'High'):
        priority_text = f'Suggested human-review priority: {tier} — requires analyst review as a potential risk indicator.'
    elif tier == 'Medium':
        priority_text = 'Suggested human-review priority: Medium watchlist — uncorroborated or below-alert observations; review on demand rather than as an automated alert.'
    else:
        priority_text = 'Suggested human-review priority: Low — no automated alert; manual lookup remains available and does not establish innocence.'

    sections = [
        {'label': 'Risk tier', 'text': tier_reason},
        {'label': 'Behavioural evidence', 'text': behaviour_text},
        {'label': 'Model contribution', 'text': model_text},
        {'label': 'Network context', 'text': network_text},
        {'label': 'Mitigating evidence', 'text': mit_text},
        {'label': 'Missing data and limitations', 'text': limitations_text},
        {'label': 'Review priority', 'text': priority_text},
    ]
    return {
        'headline': f'{account_id}: {tier} review tier — potential risk indicator for human analyst review.',
        'sections': sections,
        'text': ' '.join(s['text'] for s in sections),
    }
