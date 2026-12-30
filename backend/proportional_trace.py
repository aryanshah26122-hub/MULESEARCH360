"""Proportional mixing over a reconciled transaction ledger, never fund ownership."""
from collections import defaultdict
from decimal import Decimal, localcontext
import pandas as pd


def proportional(transfers, openings, tx_id, hours=72, max_hops=5, max_events=30000):
    if not (1<=hours<=72 and 1<=max_hops<=5 and max_events>0): raise ValueError('Invalid bounds')
    if 'tx_type' in transfers.columns and not transfers['tx_type'].eq('TRANSFER').all():
        return {'available':False,'reason':'Unsupported transaction or reversal type; ledger replay is unavailable.'}
    rows=transfers.sort_values(['timestamp','tx_id'],kind='stable').to_dict('records')
    ids=[i for i,r in enumerate(rows) if r['tx_id']==tx_id]
    if len(ids)!=1: raise KeyError(tx_id)
    accounts={r[k] for r in rows for k in ('src_account','dst_account')}
    if not accounts.issubset(openings): return {'available':False,'reason':'Opening balances are missing for one or more ledger accounts.'}
    with localcontext() as ctx:
        ctx.prec=40
        balance={a:Decimal(str(openings[a])) for a in accounts}
        if any(not v.is_finite() or v<0 for v in balance.values()): return {'available':False,'reason':'Invalid or missing opening balance.'}
        root=rows[ids[0]]; start=pd.Timestamp(root['timestamp']); end=start+pd.Timedelta(hours=hours)
        buckets=defaultdict(lambda:defaultdict(Decimal)); received=defaultdict(Decimal); terminal=defaultdict(Decimal); edges=[]; latest_credit={}
        for r in rows[:ids[0]+1]:
            amount=Decimal(str(r['amount'])); src=r['src_account']; dst=r['dst_account']
            if amount<=0 or balance[src]<amount: return {'available':False,'reason':'Ledger cannot be reconciled before the reported transaction.'}
            balance[src]-=amount; balance[dst]+=amount
        origin=Decimal(str(root['amount'])); dest=root['dst_account']; received[dest]=origin
        if max_hops==1: terminal[dest]+=origin
        else: buckets[dest][1]+=origin; latest_credit[dest]=start
        future=[r for r in rows[ids[0]+1:] if start <= pd.Timestamp(r['timestamp']) <= end]
        truncated=len(future)>max_events; future=future[:max_events]
        tol=Decimal('1e-20')
        for r in future:
            when=pd.Timestamp(r['timestamp']); src=r['src_account']; dst=r['dst_account']; amount=Decimal(str(r['amount'])); before=balance[src]
            if amount<=0 or before<amount: return {'available':False,'reason':'Ledger cannot be reconciled within the investigation window.'}
            tracked=sum(buckets[src].values(),Decimal(0))
            if tracked>0 and latest_credit.get(src)==when:
                return {'available':False,'reason':'Same-time incoming and outgoing transfers make strict chronological allocation ambiguous.'}
            moved=[]
            if tracked and before:
                for depth,value in list(buckets[src].items()):
                    part=amount*value/before; buckets[src][depth]-=part
                    if part>0: moved.append((depth,part))
            balance[src]-=amount; balance[dst]+=amount
            for depth,part in moved:
                received[dst]+=part
                if depth+1>=max_hops: terminal[dst]+=part
                else: buckets[dst][depth+1]+=part; latest_credit[dst]=when
                edges.append({'tx_id':str(r['tx_id']),'source':src,'target':dst,'timestamp':str(r['timestamp']),'amount':float(amount),'estimated_amount':float(part),'hop':depth+1,'at_hop_limit':depth+1>=max_hops})
            if sum(buckets[src].values(),Decimal(0)) > balance[src]+tol or sum(buckets[dst].values(),Decimal(0)) > balance[dst]+tol:
                return {'available':False,'reason':'Estimated attributed balance exceeds a reconstructed ledger balance.'}
        remaining={a:sum(b.values(),Decimal(0)) for a,b in buckets.items()}; active=sum(remaining.values(),Decimal(0)); stopped=sum(terminal.values(),Decimal(0)); total=active+stopped
        return {'available':True,'method':'proportional_mixing','starting_amount':float(origin),'estimated_remaining_in_window':float(active),'estimated_at_hop_limit':float(stopped),'conservation_total':float(total),'conservation_ok':abs(total-origin)<=Decimal('0.000001'),'edges':edges,'accounts':[{'account_id':a,'estimated_received':float(received[a]),'estimated_remaining':float(remaining.get(a,0)),'estimated_at_hop_limit':float(terminal.get(a,0))} for a in sorted(received)],'limits':{'hours':hours,'max_hops':max_hops,'events_scanned':len(future),'max_events':max_events,'search_truncated':truncated},'assumptions':'Verified synthetic opening balances and all recorded transfers are used to reconstruct the ledger. Same-time transaction order uses transaction ID; attribution is unavailable if it would require same-time chaining. Recorded transfers are assumed complete; no ownership or recovery is established.'}
