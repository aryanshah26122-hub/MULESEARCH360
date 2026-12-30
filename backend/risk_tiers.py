"""Provisional review tiers; model scores and rule signals remain distinct."""
import math


def classify(score, rules, alert_threshold, candidate_threshold, score_scale=1):
    if score_scale not in (1, 100):
        raise ValueError('score_scale must be 1 or 100')
    if not (0 <= candidate_threshold <= alert_threshold <= 1):
        raise ValueError('Invalid thresholds')
    if score is not None:
        score = float(score) / score_scale
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError('Invalid model score')
    critical = any(r.get('hit') is True and r.get('severity') == 'critical' for r in rules)
    normal = any(r.get('hit') is True and r.get('severity') != 'critical' for r in rules)
    model_alert = score is not None and score >= alert_threshold
    model_candidate = score is not None and score >= candidate_threshold
    # Policy C2 (approved deviation from Master v5.0 Section 6.2):
    # Critical rules require at least candidate-level model corroboration to
    # escalate to High; uncorroborated or unscored critical hits remain Medium.
    if critical and model_alert:
        tier = 'Critical'
    elif model_alert or (critical and model_candidate):
        tier = 'High'
    elif critical or normal or model_candidate:
        tier = 'Medium'
    else:
        tier = 'Low'
    incomplete = any(r.get('hit') is None for r in rules)
    unresolved = [r.get('rule_id') for r in rules if r.get('severity') == 'critical' and r.get('hit') is None]
    warnings = []
    if score is None:
        warnings.append(
            'Model score is unavailable; uncorroborated critical rule hits remain Medium watchlist.'
            if critical else 'Model score is unavailable.'
        )
    return {'rules_incomplete': incomplete, 'unresolved_critical_rules': unresolved,
            'tier_provisional': bool(unresolved), 'tier': tier, 'flagged': tier in ('Critical', 'High'),
            'batch_candidate': tier in ('Critical', 'High') or model_candidate,
            'model_alert': model_alert if score is not None else None,
            'model_score_available': score is not None,
            'warnings': warnings,
            'note': 'Provisional tier: critical rule evaluation is incomplete, so risk is not conclusively low.' if unresolved else 'Provisional combined review tier, not a calibrated probability or confirmed wrongdoing.'}
