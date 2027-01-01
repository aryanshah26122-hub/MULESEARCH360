"""Proportional mixing over a reconciled transaction ledger, never fund ownership."""
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal, localcontext
import pandas as pd


def proportional(transfers, openings, tx_id, hours=72, max_hops=5, max_events=30000, preindexed=None):
    # Explicit-status ledgers and the verified canonical Investigation use
    # the Step 7 accounting path. The statusless legacy path remains for
    # compatibility and must not be used as an uploaded-data status policy.
    from backend.taint_accounting import proportional_accounting
    import sys
    investigation = sys.modules.get('backend.investigation')
    canonical = (preindexed if investigation is not None and isinstance(preindexed, investigation.Investigation)
                 else getattr(investigation, '_instance', None))
    is_v2 = canonical is not None and transfers is canonical.transfers
    def unsupported(reason):
        matches = transfers[transfers['tx_id'].astype(str) == str(tx_id)]
        evidence = [{k: row[k] for k in ('tx_id','src_account','dst_account','amount','timestamp')}
                    for row in matches.to_dict('records')]
        return {'available':False,'status':'unsupported','reason':reason,'seed_transactions':evidence}
    if not openings:
        return unsupported('Opening balances are unavailable.')
    if 'status' in transfers.columns or is_v2:
        return proportional_accounting(transfers, openings, tx_id, hours, max_hops, max_events,
                                       preindexed=canonical if is_v2 else preindexed, verified_v2=is_v2)
    return unsupported('Transaction status is missing; completion cannot be inferred for this ledger.')
