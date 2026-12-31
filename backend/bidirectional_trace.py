"""Bounded chronological transfer associations from a reported transfer."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
import pandas as pd


def bidirectional(transfers, tx_id, hours=72, max_hops=5, hop_hours=24, max_examined=10000, max_per_state=100, max_results=200, preindexed=None):
    if not (1 <= hours <= 72 and 1 <= max_hops <= 8 and 1 <= hop_hours <= 24 and max_examined > 0 and max_per_state > 0 and max_results > 0):
        raise ValueError('Invalid bounds')
    if preindexed is not None:
        pos = preindexed.tx_pos_by_id.get(tx_id)
        if pos is None: raise KeyError(tx_id)
        rec = preindexed.sorted_records[pos]
        root_tx_id, root_src, root_dst, root_ts_str, root_amt, start = rec['tx_id'], rec['src_account'], rec['dst_account'], str(rec['timestamp']), float(rec['amount']), rec['_ts']
        out, inc = preindexed.outgoing_index, preindexed.incoming_index
    else:
        matches=transfers[transfers.tx_id==tx_id]
        if len(matches)!=1: raise KeyError(tx_id)
        outgoing=defaultdict(list); incoming=defaultdict(list)
        for r in transfers.itertuples(index=False):
            event={'tx_id':str(r.tx_id),'source':str(r.src_account),'target':str(r.dst_account),'timestamp':str(r.timestamp),'amount':float(r.amount)}
            t=pd.Timestamp(r.timestamp); outgoing[event['source']].append((t,event)); incoming[event['target']].append((t,event))
        def index(table):
            return {k:([x[0] for x in sorted(v,key=lambda x:(x[0],x[1]['tx_id']))], sorted(v,key=lambda x:(x[0],x[1]['tx_id']))) for k,v in table.items()}
        out,inc=index(outgoing),index(incoming)
        root=matches.iloc[0]
        root_tx_id, root_src, root_dst, root_ts_str, root_amt, start = str(root.tx_id), str(root.src_account), str(root.dst_account), str(root.timestamp), float(root.amount), pd.Timestamp(root.timestamp)
    horizon=pd.Timedelta(hours=hours)
    hop_horizon=pd.Timedelta(hours=hop_hours)
    def search(direction):
        forward=direction=='forward'; indexes=out if forward else inc
        origin=root_dst if forward else root_src
        initial={root_src,root_dst}
        pending=deque([(origin,start,1,initial)]); discovered={}; examined=0; local_truncated=False; depth_limited=False
        while pending and examined < max_examined:
            account,last,depth,visited=pending.popleft()
            times,rows=indexes.get(account,([],[]))
            lo=bisect_right(times,last) if forward else bisect_left(times,max(start-horizon,last-hop_horizon))
            hi=bisect_right(times,min(start+horizon,last+hop_horizon)) if forward else bisect_left(times,last)
            if lo>=hi: continue
            if depth>=max_hops:
                depth_limited=True; continue
            positions=range(lo,hi) if forward else range(hi-1,lo-1,-1)
            for count,pos in enumerate(positions):
                if count>=max_per_state or examined>=max_examined:
                    local_truncated=True;break
                examined+=1; when,event=rows[pos]; other=event['target'] if forward else event['source']
                if other in visited: continue
                candidate={**event,'direction':direction,'hop':depth+1}
                prior=discovered.get(event['tx_id'])
                if prior is None or candidate['hop']<prior['hop']: discovered[event['tx_id']]=candidate
                pending.append((other,when,depth+1,visited|{other}))
        ordered=sorted(discovered.values(),key=lambda e:(e['timestamp'],e['tx_id']))
        result_truncated=len(ordered)>max_results
        # Retain events nearest to the reported transfer in each direction.
        selected=ordered[:max_results] if forward else ordered[-max_results:]
        return {'events':selected,'examined':examined,'search_truncated':bool(pending) or local_truncated,'result_truncated':result_truncated,'depth_limited':depth_limited,'max_examined':max_examined,'max_per_state':max_per_state,'max_results':max_results}
    return {'reported_transaction':{'tx_id':root_tx_id,'source':root_src,'target':root_dst,'timestamp':root_ts_str,'amount':root_amt},'forward':search('forward'),'backward':search('backward'),'limits':{'hours':hours,'hop_hours':hop_hours,'max_hops_including_reported':max_hops},'note':'Chronological observed records are not accounting eligibility and do not establish funding or ownership.'}
