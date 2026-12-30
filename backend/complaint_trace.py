"""Bounded, explicitly hypothetical FIFO attribution on observed transfers."""
from collections import defaultdict, deque
from decimal import Decimal
import pandas as pd


def trace(transfers, tx_id, hours=72, max_hops=5, max_events=30000):
    rows=transfers[transfers.tx_id == tx_id]
    if len(rows)!=1: raise KeyError(tx_id)
    first=rows.iloc[0]
    start=pd.Timestamp(first.timestamp); end=start+pd.Timedelta(hours=hours)
    selected=transfers.copy()
    selected['_time']=pd.to_datetime(selected.timestamp)
    selected=selected[(selected._time>start)&(selected._time<=end)].sort_values(['_time','tx_id'])
    truncated=len(selected)>max_events
    selected=selected.iloc[:max_events]
    origin=Decimal(str(first.amount)); lots=defaultdict(deque)
    if max_hops>1: lots[first.dst_account].append([origin,1])
    received=defaultdict(Decimal); received[first.dst_account]=origin
    terminal=origin if max_hops==1 else Decimal(0); terminal_by_account=defaultdict(Decimal); edges=[]
    if max_hops==1: terminal_by_account[first.dst_account]=origin
    # Transfer batches with equal timestamps cannot use one another's receipts.
    for _,batch in selected.groupby('_time',sort=False):
        arrivals=[]
        for row in batch.itertuples(index=False):
            amount=Decimal(str(row.amount)); remaining=amount; moved=defaultdict(Decimal)
            q=lots[row.src_account]
            while remaining>0 and q:
                value,depth=q[0]; used=min(value,remaining); value-=used; remaining-=used
                if depth: moved[depth]+=used
                if value==0: q.popleft()
                else: q[0][0]=value
            if moved:
                for depth,value in moved.items():
                    received[row.dst_account]+=value
                    if depth+1>=max_hops: terminal+=value; terminal_by_account[row.dst_account]+=value
                    else: arrivals.append((row.dst_account,value,depth+1))
                    edges.append({'tx_id':row.tx_id,'source':row.src_account,'target':row.dst_account,'timestamp':str(row.timestamp),'amount':float(amount),'estimated_amount':float(value),'hop':depth+1,'at_hop_limit':depth+1>=max_hops})
            # The unmatched part is untracked observed incoming value.
            untracked=amount-sum(moved.values(),Decimal(0))
            if untracked>0: arrivals.append((row.dst_account,untracked,0))
        for account,value,depth in arrivals: lots[account].append([value,depth])
    balances={a:sum((v for v,d in q if d),Decimal(0)) for a,q in lots.items()}
    balances={a:v for a,v in balances.items() if v>0}
    active=sum(balances.values(),Decimal(0)); conserved=active+terminal
    return {'starting_transaction':{'tx_id':first.tx_id,'source':first.src_account,'target':first.dst_account,'timestamp':str(first.timestamp),'amount':float(origin)},'edges':edges,'accounts':[{'account_id':a,'estimated_received':float(received[a]),'estimated_remaining':float(balances.get(a,0)),'estimated_at_hop_limit':float(terminal_by_account.get(a,0))} for a in sorted(received)],'starting_amount':float(origin),'estimated_remaining_in_window':float(active),'estimated_at_hop_limit':float(terminal),'conservation_total':float(conserved),'conservation_ok':conserved==origin,'limits':{'hours':hours,'max_hops':max_hops,'max_events':max_events,'events_scanned':len(selected),'search_truncated':truncated},'assumptions':'FIFO is a hypothetical allocation, not proof of ownership. Unknown opening balances are treated as zero; only transfers after the starting transaction are considered. Equal timestamps are not chained. The hop limit is an attribution boundary.'}
