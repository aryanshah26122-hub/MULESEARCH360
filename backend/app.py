"""Local synthetic-data investigation API."""
from io import BytesIO
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Literal
import networkx as nx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from xml.sax.saxutils import escape
from backend.investigation import get_investigation, DISCLAIMER, ROOT
from backend.graph_intelligence import chronological_trails
from backend.trail_evidence import enrich_trails
from backend.case_store import read_cases, save_case

app = FastAPI(title='MuleTrace 360', version='0.1')
app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:5173','http://127.0.0.1:5173'], allow_methods=['GET','POST'], allow_headers=['Content-Type'])

class Disposition(BaseModel):
    status: Literal['open','reviewing','escalated','closed']
    notes: str = Field(default='', max_length=2000)
    transaction_id: str | None = Field(default=None, max_length=40)
    inspected_accounts: list[str] = Field(default_factory=list,max_length=150)


def service():
    return get_investigation()

def account_service(account):
    s=service()
    try: s.require(account)
    except KeyError: raise HTTPException(404, 'Account not found')
    return s

def case_path():
    return Path(os.environ.get('MULETRACE_CASE_STORE', str(ROOT / 'exports' / 'dispositions.json')))

def dispositions():
    return read_cases(case_path())

@app.get('/api/alerts')
def alerts(limit: int=Query(50,ge=1,le=1000), offset: int=Query(0,ge=0), detector: Literal['model','baseline']='model'):
    s=service()
    if detector == 'baseline':
        rows=s.baseline[s.baseline.baseline_alert==1].sort_values('baseline_score',ascending=False)
        items=[{'account_id':a,'score':float(row.baseline_score),'split':str(s.scores.loc[a,'split'])} for a,row in rows.iloc[offset:offset+limit].iterrows()]
    else:
        rows=s.scores[s.scores.alert==1].sort_values('risk_score',ascending=False)
        items=[{'account_id':a,'score':float(row.risk_score),'split':str(row['split'])} for a,row in rows.iloc[offset:offset+limit].iterrows()]
    return {'total':len(rows),'items':items,'detector':detector,'disclaimer':DISCLAIMER}

@app.get('/api/search')
def search(q: str=Query('',max_length=40), limit: int=Query(20,ge=1,le=100)):
    s=service(); ids=[a for a in s.features.index if q.upper() in a.upper()]
    return {'total':len(ids),'accounts':ids[:limit]}

@app.get('/api/dataset')
def dataset():
    s=service()
    return {'accounts':len(s.features),'transfers':len(s.transfers),'nodes':s.graph.number_of_nodes(),'edges':s.graph.number_of_edges(),'disclaimer':DISCLAIMER}

@app.get('/api/scenarios')
def scenarios():
    return {'note':'Synthetic manifest is demonstration ground truth and is not used as model input.', 'scenarios':service().manifest['scenarios']}

@app.get('/api/scenarios/{scenario_id}')
def scenario(scenario_id: str):
    match=next((x for x in service().manifest['scenarios'] if x['ring_id']==scenario_id),None)
    if match is None: raise HTTPException(404,'Scenario not found')
    return match

@app.get('/api/metrics')
def metrics(): return service().metrics

@app.get('/api/benchmark')
def benchmark():
    path=ROOT / 'benchmarks' / 'paysim' / 'results.json'
    if not path.exists(): return {'available':False, 'note':'Separate PaySim benchmark has not been run.'}
    return {'available':True, **json.loads(path.read_text(encoding='utf-8'))}

@app.get('/api/account/{account}/explain')
def explain(account: str):
    s=account_service(account); result=s.evidence(account); result['disposition']=dispositions().get(account); return result

@app.get('/api/account/{account}/graph')
def graph(account: str, limit: int=Query(80,ge=2,le=150)):
    return account_service(account).ego(account,limit)

@app.get('/api/account/{account}/replay')
def replay(account: str, limit: int=Query(100,ge=1,le=1000)):
    return account_service(account).replay(account,limit)

@app.get('/api/account/{account}/trails')
def trails(account: str, window_minutes: int=60, max_hops: int=Query(3,ge=1,le=5)):
    if window_minutes not in (15, 60): raise HTTPException(422, 'Window must be 15 or 60 minutes')
    s=account_service(account); result=chronological_trails(s.graph,account,max_hops=max_hops,window_minutes=window_minutes)
    result['amount_evidence']=enrich_trails(s.graph,result['trails'],window_minutes=window_minutes)
    result['note']='Chronological and amount associations are not proof of ownership or attribution of funds.'
    return result

@app.post('/api/case/{account}/disposition')
def disposition(account: str, body: Disposition):
    s=account_service(account)
    if body.transaction_id:
        matches=s.transfers[s.transfers.tx_id==body.transaction_id]
        if len(matches)!=1: raise HTTPException(422,'Reported transaction not found')
    saved=save_case(case_path(),account,body.model_dump())
    return {'account_id':account, **saved}

def report_context(account, transaction_id=None, investigation_id=None):
    # The reported transaction is an investigation root, not a claim that the
    # inspected account participated in it. Use saved context when none supplied.
    decision=dispositions().get(account)
    if investigation_id:
        case=read_cases(investigation_path()).get(investigation_id)
        if case is None: raise HTTPException(404,'Investigation not found')
        if transaction_id and transaction_id!=case.get('transaction_id'): raise HTTPException(422,'Investigation transaction mismatch')
        tx_id=case.get('transaction_id')
    else: tx_id=transaction_id or (decision or {}).get('transaction_id')
    if not tx_id: return None
    rows=service().transfers
    matches=rows[rows.tx_id==tx_id]
    if len(matches)!=1: raise HTTPException(404,'Reported transaction not found')
    row=matches.iloc[0]
    return {'transaction_id':str(row.tx_id),'starting_amount':float(row.amount),
            'source_account':str(row.src_account),'destination_account':str(row.dst_account),
            'timestamp':str(row.timestamp),'inspected_account':account,'investigation_id':investigation_id or '',
            'note':'Investigation context only; association is not proof of fund attribution.'}

@app.get('/api/export/{account}/json')
def export_json(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    result=account_service(account).evidence(account); result['disposition']=dispositions().get(account)
    result['complaint_context']=report_context(account,transaction_id,investigation_id)
    if investigation_id:
        result['investigation']=read_cases(investigation_path())[investigation_id]
        result['disposition']=result['investigation']['accounts'].get(account)
    if transaction_id and not investigation_id and (result['disposition'] or {}).get('transaction_id')!=transaction_id: result['disposition']=None
    return JSONResponse(result,headers={'Content-Disposition':f'attachment; filename="{account}-case.json"'})

@app.get('/api/export/{account}/graph.json')
def export_graph_json(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    result=account_service(account).ego(account, 150); result['complaint_context']=report_context(account,transaction_id,investigation_id)
    return JSONResponse(result,headers={'Content-Disposition':f'attachment; filename="{account}-graph.json"'})

@app.get('/api/export/{account}/graphml')
def export_graphml(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    gdata=account_service(account).ego(account, 150); g=nx.MultiDiGraph()
    context=report_context(account,transaction_id,investigation_id)
    if context: g.graph.update({f'complaint_{k}':v for k,v in context.items()})
    if investigation_id: g.graph['investigation_id']=investigation_id
    for node in gdata['nodes']: g.add_node(node['id'],kind=node['kind'])
    for edge in gdata['edges']:
        attrs={k:v for k,v in edge.items() if k not in ('source','target','id')}
        g.add_edge(edge['source'],edge['target'],key=edge['id'],**attrs)
    content='\n'.join(nx.generate_graphml(g)).encode('utf-8')
    return Response(content,media_type='application/graphml+xml',headers={'Content-Disposition':f'attachment; filename="{account}.graphml"','X-Graph-Truncated':str(gdata['truncated']).lower()})

@app.get('/api/export/{account}/pdf')
def export_pdf(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    result=account_service(account).evidence(account); stream=BytesIO(); styles=getSampleStyleSheet()
    lines=[f'MuleTrace 360 case: {account}', DISCLAIMER, f"LightGBM score: {result['score']:.3f} / 100; alert threshold: {result['threshold']:.1f}",
           'Investigation signals:'] + [e['reason'] for e in result['suspicious_evidence']] + ['Mitigating observations:'] + [e['reason'] for e in result['mitigating_evidence']] + ['Recent observed transactions:']
    decision=dispositions().get(account)
    if investigation_id:
        case=read_cases(investigation_path()).get(investigation_id)
        if case is None: raise HTTPException(404,'Investigation not found')
        decision=case['accounts'].get(account)
    elif transaction_id and (decision or {}).get('transaction_id')!=transaction_id: decision=None
    if investigation_id:
        lines.append(f'Investigation ID: {investigation_id}')
        lines.append('Inspected accounts: '+', '.join(case.get('inspected_accounts',[])))
    if decision:
        lines.extend([f"Disposition: {decision['status']}", f"Analyst notes: {decision['notes']}"])
    context=report_context(account,transaction_id,investigation_id)
    if context:
        if not investigation_id: lines.append('Account-keyed investigation')
        lines.append(f"Reported transaction: {context['transaction_id']} | Starting amount: INR {context['starting_amount']:.2f}")
        lines.append(f"Reported transfer: {context['source_account']} to {context['destination_account']} | Inspected account: {account}")
        lines.append(context['note'])
    lines += [f"{t['tx_id']} | {t['timestamp']} | {t['src_account']} to {t['dst_account']} | INR {t['amount']}" for t in result['transactions'][:20]]
    story=[]
    for line in lines: story.extend([Paragraph(escape(line),styles['BodyText']),Spacer(1,7)])
    SimpleDocTemplate(stream,pagesize=A4).build(story)
    return Response(stream.getvalue(),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{account}-case.pdf"'})

# Additive investigation workflow endpoints; the frozen model and existing routes are unchanged.
@app.get('/api/transaction/{tx_id}')
def transaction_lookup(tx_id: str):
    rows=service().transfers
    rows=rows[rows.tx_id==tx_id]
    if len(rows)!=1: raise HTTPException(404,'Transaction not found')
    return rows.iloc[0].to_dict()

@app.get('/api/transaction/{tx_id}/trace')
def complaint_trace(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    from backend.complaint_trace import trace
    try: return trace(service().transfers,tx_id,hours,max_hops)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/cases')
def list_cases():
    saved=dispositions(); groups=[]; seen=set()
    for cycle in service().cycles['cycles']:
        members=sorted({e['source'] for e in cycle} & set(saved))
        key=tuple(members)
        if len(members)>1 and key not in seen:
            seen.add(key); groups.append({'accounts':members,'transaction_ids':[e['tx_id'] for e in cycle]})
    return {'cases':[{'account_id':account,**value} for account,value in saved.items()],'groups':groups,'note':'Groups are shared observed temporal cycles, not confirmed criminal rings.'}

@app.get('/api/review-queue')
def review_queue(kind: Literal['model','graph']='model'):
    s=service(); saved=dispositions(); result=[]
    for account,row in s.scores.sort_values('risk_score',ascending=False).iterrows():
        feature=s.features.loc[account]; reasons=[]
        if feature.get('pass_through_60m',0)>=.5: reasons.append('Rapid pass-through')
        if feature.get('tx_burst_zscore',0)>=3: reasons.append('Activity burst')
        if kind=='model' and not row.alert: continue
        if kind=='graph':
            # Observable graph evidence, without scenario labels.
            cycles=[c for c in s.cycles['cycles'] if any(e['source']==account for e in c)]
            if not cycles: continue
            reasons.insert(0,'Observed temporal cycle')
        result.append({'account_id':account,'score':float(row.risk_score),'reasons':reasons[:2], 'status':saved.get(account,{}).get('status','open')})
    return {'items':result,'kind':kind,'note':'Candidates are observations for review, not confirmed fraud.'}

@app.get('/api/evaluation/ranking')
def evaluation_ranking():
    import pandas as pd
    from sklearn.metrics import average_precision_score
    s=service(); labels=pd.read_csv(ROOT/'data_v2'/'accounts.csv').set_index('account_id')['is_mule']; test=s.scores[s.scores['split']=='test'].join(labels)
    ranked=test.sort_values('risk_score',ascending=False); groups=[]
    for scenario in s.manifest['scenarios']:
        ids=[a for a in scenario['accounts'] if a in test.index]
        if ids: groups.append(any(bool(test.loc[a,'alert']) for a in ids))
    return {'pr_auc':float(average_precision_score(test.is_mule,test.risk_score)),'top_50_precision':float(ranked.head(50).is_mule.mean()),'top_50_count':min(50,len(ranked)), 'ring_detection_rate':sum(groups)/len(groups) if groups else None,'ring_groups':len(groups),'note':'Ring rate uses synthetic manifest groups with at least one held-out account and counts a group detected when any held-out member is flagged; manifest is evaluation only. Not independent graph-level validation.'}

@app.get('/api/dataset/fingerprints')
def dataset_fingerprints():
    import hashlib
    names=('accounts.csv','transfers.csv','devices.csv','beneficiaries.csv')
    return {'files':{name:hashlib.sha256((ROOT/'data_v2'/name).read_bytes()).hexdigest() for name in names},'note':'Exact match permits use of already installed frozen V2 artifacts; other datasets are not scored.'}

@app.get('/api/transaction/{tx_id}/chronology')
def complaint_chronology(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    from backend.bidirectional_trace import bidirectional
    try: return bidirectional(service().transfers,tx_id,hours,max_hops)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/transaction/{tx_id}/proportional')
def complaint_proportional(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    import pandas as pd
    from backend.proportional_trace import proportional
    s=service(); balances=pd.read_csv(ROOT/'data_v2'/'balance_audit.csv').set_index('account_id')['opening_balance'].to_dict()
    try: return proportional(s.transfers,balances,tx_id,hours,max_hops)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/transaction/{tx_id}/leads')
def complaint_leads(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    from backend.bidirectional_trace import bidirectional
    from backend.proportional_trace import proportional
    from backend.review_leads import summarize
    import pandas as pd
    s=service(); openings=pd.read_csv(ROOT/'data_v2'/'balance_audit.csv').set_index('account_id')['opening_balance'].to_dict()
    try:
        chronology=bidirectional(s.transfers,tx_id,hours,max_hops)
        mixing=proportional(s.transfers,openings,tx_id,hours,max_hops)
        features=s.features[['recurring_cadence_score']].to_dict(orient='index')
        return summarize(chronology,mixing,features)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/candidate-gate')
def candidate_gate():
    from backend.candidate_gate import candidates,measure
    import pandas as pd
    s=service(); items=candidates(s.features,s.scores,s.graph)
    statuses={a:case.get('status','open') for a,case in dispositions().items()}
    for case in sorted(read_cases(investigation_path()).values(),key=lambda x:x.get('updated_at','')):
        for a,record in case.get('accounts',{}).items(): statuses[a]=record.get('status','open')
    for item in items: item['status']=statuses.get(item['account_id'],'unreviewed')
    labels=pd.read_csv(ROOT/'data_v2'/'accounts.csv').set_index('account_id')['is_mule']
    summary=measure(items,labels,s.scores['split'])
    rules=measure([x for x in items if x['reasons']],labels,s.scores['split'])
    rules['note']='Fixed two-signal rules only, no model alerts; graph visibility is transductive. One row per account.'
    return {'items':items,'test':summary,'rules_only_test':rules,'note':'Review candidates, not confirmed wrongdoing; rules were fixed before this evaluation.'}


def investigation_path():
    override=os.environ.get('MULETRACE_INVESTIGATION_STORE')
    return Path(override) if override else case_path().with_name('investigations.json')

@app.get('/api/investigations')
def investigations():
    return {'investigations':list(read_cases(investigation_path()).values()),'note':'Legacy account-keyed cases remain separately available at /api/cases.'}

@app.get('/api/investigations/{investigation_id}')
def investigation_detail(investigation_id: str):
    case=read_cases(investigation_path()).get(investigation_id)
    if case is None: raise HTTPException(404,'Investigation not found')
    return case

@app.post('/api/investigations/{investigation_id}/account/{account}/disposition')
def investigation_disposition(investigation_id: str,account: str,body: Disposition):
    from backend.case_store import save_investigation
    s=account_service(account)
    if body.transaction_id and len(s.transfers[s.transfers.tx_id==body.transaction_id])!=1: raise HTTPException(422,'Reported transaction not found')
    if any(a not in s.features.index for a in body.inspected_accounts): raise HTTPException(422,'Inspected account not found')
    try: return save_investigation(investigation_path(),investigation_id,body.transaction_id,account,{'status':body.status,'notes':body.notes},body.inspected_accounts)
    except ValueError as e: raise HTTPException(422,str(e))

@app.get('/api/evaluation/network-recovery')
def network_recovery():
    import pandas as pd
    s=service(); groups=[]
    for scenario in s.manifest['scenarios']:
        ids=[a for a in scenario['accounts'] if a in s.scores.index and s.scores.loc[a,'split']=='test']
        if ids:
            found=sum(bool(s.scores.loc[a,'alert']) for a in ids)
            groups.append({'scenario':scenario['scenario'],'members':len(ids),'members_flagged':found,'recovered_80_percent':found/len(ids)>=.8})
    all_members=sum(g['members'] for g in groups); total=len(groups)
    return {'criterion':'at least 80% of labeled test members individually flagged','recovered':sum(g['recovered_80_percent'] for g in groups),'groups':total,'ring_recall':sum(g['recovered_80_percent'] for g in groups)/total if total else None,'member_recall':sum(g['members_flagged'] for g in groups)/all_members if all_members else None,'details':groups,'note':'Exploratory retrospective threshold chosen after prior held-out evaluation, not a pre-registered result. These are injected scenario groups, not independently discovered rings. Full-graph features are transductive.'}
