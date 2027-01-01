"""Full-data evidence detectors and post-detection scenario evaluation."""
from collections import defaultdict
from pathlib import Path
import json
import pandas as pd
from backend.graph_intelligence import build_graph
from backend.temporal_cycles import detect_temporal_cycles

ROOT=Path(__file__).resolve().parents[1]

def detect_patterns(transfers, window_minutes=15, max_events_per_window=500):
    """Find star activity and dormant bursts without labels or scenario metadata.

    Enumerates time windows anchored at each transfer, not arbitrary subgraphs.
    Each window examines at most max_events_per_window events. Truncation means
    a non-detection cannot be interpreted as an absence. Dormancy requires an
    observed previous event >=60 days earlier and >=4 events in the next hour.
    """
    if not 1 <= max_events_per_window <= 5000 or not 1 <= window_minutes <= 1440:
        raise ValueError('Invalid search limits')
    frames=[]
    for direction,account,peer in [('out','src_account','dst_account'),('in','dst_account','src_account')]:
        v=transfers[[account,peer,'timestamp','tx_id']].copy()
        v.columns=['account','peer','timestamp','tx_id'];v['direction']=direction;frames.append(v)
    events=pd.concat(frames,ignore_index=True)
    events['timestamp']=pd.to_datetime(events.timestamp,format='mixed')
    if events.timestamp.isna().any(): raise ValueError('Invalid timestamp')
    events=events.sort_values(['account','timestamp','tx_id','direction'])
    stars={'Fan-in':[],'Fan-out':[]}; dormant=[]; truncated=0; examined=0
    for account,g in events.groupby('account',sort=False):
        for kind,direction,minimum in [('Fan-in','in',5),('Fan-out','out',4)]:
            rows=list(g[g.direction==direction].itertuples(index=False)); n=len(rows); end=0
            for i,start in enumerate(rows):
                end=max(end,i)
                while end<n and rows[end].timestamp-start.timestamp <= pd.Timedelta(minutes=window_minutes): end+=1
                stop=min(end,i+max_events_per_window)
                if stop<end: truncated+=1
                sample=rows[i:stop]; examined+=len(sample)
                if len({r.peer for r in sample})>=minimum:
                    stars[kind].append({'account':account,'start':start.timestamp.isoformat(),'tx_ids':[r.tx_id for r in sample], 'peers':sorted({r.peer for r in sample})})
        rows=list(g.itertuples(index=False))
        for i in range(1,len(rows)):
            gap=rows[i].timestamp-rows[i-1].timestamp
            if gap < pd.Timedelta(days=60): continue
            end=i
            while end<len(rows) and rows[end].timestamp-rows[i].timestamp <= pd.Timedelta(hours=1) and end-i<max_events_per_window: end+=1
            if end<len(rows) and rows[end].timestamp-rows[i].timestamp <= pd.Timedelta(hours=1): truncated+=1
            if end-i>=4: dormant.append({'account':account,'gap_days':gap.total_seconds()/86400,'tx_ids':[r.tx_id for r in rows[i:end]]})
    return {'fan_in':stars['Fan-in'],'fan_out':stars['Fan-out'],'dormant':dormant,
            'truncated_windows':truncated,'examined_events':examined,'window_minutes':window_minutes}


def run_verification():
    data=ROOT/'data_v2'; out=ROOT/'results/technical_quality';out.mkdir(parents=True,exist_ok=True)
    transfers=pd.read_csv(data/'transfers.csv')
    candidates=detect_patterns(transfers)
    cycles=detect_temporal_cycles(build_graph(data),window_minutes=15)
    # Persist candidates before accessing manifest or scenario labels.
    (out/'full_graph_candidates.json').write_text(json.dumps({'patterns':candidates,'cycles':cycles},indent=2),encoding='utf-8')
    manifest=json.loads((data/'scenario_manifest.json').read_text())
    lookup=transfers.set_index('tx_id'); findings=[]
    for scenario in manifest['scenarios']:
        members=set(scenario['accounts']); tx=lookup.loc[scenario['transaction_ids']]
        internal=tx[tx.src_account.isin(members)&tx.dst_account.isin(members)]
        kind=scenario['scenario']
        if kind=='Circular ring':
            recovered=any(set(e['tx_id'] for e in c).issubset(scenario['transaction_ids']) and {e['source'] for e in c}==members for c in cycles['cycles'])
        elif kind in ('Fan-in','Fan-out'):
            expected=set(internal.index)
            found=candidates['fan_in' if kind=='Fan-in' else 'fan_out']
            recovered=any(expected.issubset(set(c['tx_ids'])) for c in found)
        else:
            found=candidates['dormant']
            recovered=all(any(c['account']==a and set(c['tx_ids']) & set(scenario['transaction_ids']) for c in found) for a in members)
        incomplete=bool(candidates['truncated_windows'] or cycles['truncated_anchors'])
        findings.append({'id':scenario['ring_id'],'family':kind,'status':'recovered' if recovered else ('not_recovered_search_incomplete' if incomplete else 'not_recovered_under_detector_definition')})
    summary={kind:{'recovered':sum(x['family']==kind and x['status']=='recovered' for x in findings),'total':sum(x['family']==kind for x in findings)} for kind in ['Circular ring','Fan-in','Fan-out','Dormant-to-burst']}
    result={'definition':'V2 full observed transaction graph; manifest joined only after candidates saved','summary':summary,'findings':findings,
            'candidate_counts':{k:len(candidates[k]) for k in ('fan_in','fan_out','dormant')},'cycle_candidates':len(cycles['cycles']),
            'truncated_windows':candidates['truncated_windows'],'truncated_cycle_anchors':cycles['truncated_anchors'],
            'limitations':'Non-recovery is not absence; detector thresholds and time windows define what is discoverable.'}
    (out/'scenario_recovery.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))

if __name__=='__main__': run_verification()
