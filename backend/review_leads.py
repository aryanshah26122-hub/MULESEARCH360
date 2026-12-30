"""Evidence-backed role hypotheses and transparent review ordering."""
from collections import defaultdict
import pandas as pd


def summarize(chronology, mixing, features=None):
    features=features or {}; root=chronology['reported_transaction']
    events={e['tx_id']:e for e in [root]+chronology['forward']['events']+chronology['backward']['events']}
    outgoing=defaultdict(list);incoming=defaultdict(list)
    for e in events.values(): outgoing[e['source']].append(e);incoming[e['target']].append(e)
    accounts=set(incoming)|set(outgoing); by_account={x['account_id']:x for x in mixing.get('accounts',[])} if mixing.get('available') else {}
    origin=float(mixing.get('starting_amount',0)) if mixing.get('available') else 0
    latest=max((pd.Timestamp(e['timestamp']) for e in events.values()),default=pd.Timestamp(root['timestamp']))
    leads=[]
    for account in sorted(accounts):
        ins=incoming[account]; outs=outgoing[account]; senders={e['source'] for e in ins}; recipients={e['target'] for e in outs}
        roles=[]
        if len(senders)>=2: roles.append({'role':'possible collector','evidence_transaction_ids':sorted(e['tx_id'] for e in ins),'distinct_senders':len(senders)})
        if len(recipients)>=2: roles.append({'role':'possible distributor','evidence_transaction_ids':sorted(e['tx_id'] for e in outs),'distinct_recipients':len(recipients)})
        pairs=[(a,b) for a in ins for b in outs if pd.Timedelta(0)<pd.Timestamp(b['timestamp'])-pd.Timestamp(a['timestamp'])<=pd.Timedelta(hours=1)]
        if pairs: roles.append({'role':'possible rapid pass-through','evidence_transaction_ids':sorted({x['tx_id'] for pair in pairs for x in pair})})
        if not roles: roles=[{'role':'connected account; role inconclusive','evidence_transaction_ids':sorted(e['tx_id'] for e in ins+outs)}]
        value=float(by_account.get(account,{}).get('estimated_remaining',0)) if mixing.get('available') else None
        recurrence=float(features.get(account,{}).get('recurring_cadence_score',0) or 0)
        recent=max((pd.Timestamp(e['timestamp']) for e in ins+outs),default=latest)
        relationship_points=min(30,10*(min(len(senders),3)+min(len(recipients),3)))
        speed_points=20 if pairs else 0
        value_points=30*max(0,min(1,value/origin)) if origin and value is not None else 0
        recency_points=10 if latest-recent<=pd.Timedelta(hours=1) else 0
        mitigation_points=10 if recurrence>0 else 0
        score=max(0,relationship_points+speed_points+value_points+recency_points-mitigation_points)
        reasons=[f'{len(senders)} distinct observed senders and {len(recipients)} recipients in bounded trace']
        if pairs: reasons.append('inbound and outbound transfers observed within one hour')
        if value is not None: reasons.append(f'estimated attributed balance {value:.2f} under proportional mixing')
        if recency_points: reasons.append('activity occurred within one hour of the latest traced event')
        mitigation=['recurring counterparty activity is present; it does not establish legitimacy'] if recurrence>0 else []
        leads.append({'account_id':account,'roles':roles,'review_priority':round(score,2),'estimated_remaining':value,'reasons':reasons,'mitigating_context':mitigation})
    leads.sort(key=lambda x:(-x['review_priority'],x['account_id']))
    return {'leads':leads,'note':'Heuristic review ordering: up to 30 points for distinct counterparties, 20 for within-hour pass-through, 30 for unique remaining estimated fraction, 10 for recent activity, minus 10 for recurring activity. This is not a risk probability or authority for financial action. Unique remaining estimates are account-level balances; terminal hop values and cumulative transfer flows are not added. Roles and associations are hypotheses, not proof of fund ownership or wrongdoing.','incomplete':any(chronology[d]['search_truncated'] or chronology[d]['result_truncated'] or chronology[d]['depth_limited'] for d in ('forward','backward')) or not mixing.get('available',False) or bool(mixing.get('shortfalls')) or any(w.get('kind') == 'missing_opening_balance' for w in mixing.get('warnings',[])) or mixing.get('limits',{}).get('search_truncated',False)}
