"""Choose an assumed investigation seed only from actual triggered-rule evidence."""
from backend.taint_accounting import eligible, when
from backend.monetary import to_paise, rupees


def default_seed(account, rules, evidence_transactions, cutoff=None, preindexed=None, transfers=None, ledger_complete=False):
    rule_by_id = {}
    for rule in rules:
        if rule.get('hit') is True:
            for tx_id in rule.get('evidence_tx_ids', []):
                rule_by_id.setdefault(str(tx_id), set()).add(str(rule['rule_id']))
    if not rule_by_id:
        return {'available':False,'reason':'No qualifying triggered-rule transaction evidence.'}
    verified_v2 = False
    if preindexed is not None:
        from backend.investigation import Investigation
        from backend.verify_integrity import verify
        verified_v2 = isinstance(preindexed, Investigation) and transfers is preindexed.transfers and verify()['status'] == 'matched'
    if not verified_v2 and not ledger_complete:
        return {'available':False,'reason':'A complete observed ledger, including reversal records, is required for seed selection.'}
    rows, _, error = eligible(evidence_transactions, when(cutoff) if cutoff else None, verified_v2)
    if error:
        return {'available':False,'reason':error}
    incoming = [r for r in rows if str(r['tx_id']) in rule_by_id and str(r['dst_account']) == str(account)]
    if not incoming:
        return {'available':False,'reason':'No accounting-eligible incoming credit in triggered-rule evidence.'}
    try:
        if any(to_paise(r['amount']) <= 0 for r in incoming):
            return {'available':False,'reason':'A candidate seed has a nonpositive amount.'}
        chosen = min(incoming, key=lambda r:(when(r['timestamp']),str(r['tx_id'])))
    except (ValueError, TypeError, KeyError):
        return {'available':False,'reason':'A candidate seed has an invalid amount or timestamp.'}
    txid = str(chosen['tx_id'])
    return {'available':True,'assumed':True,'tx_id':txid,'amount':rupees(to_paise(chosen['amount'])),
            'timestamp':str(chosen['timestamp']),'source':str(chosen['src_account']),
            'target':str(chosen['dst_account']),'rule_ids':sorted(rule_by_id[txid]),
            'rationale':'Earliest eligible incoming credit among triggered-rule evidence; timestamp ties use transaction ID. This is an assumed investigation seed, not confirmed illicit funds.'}
