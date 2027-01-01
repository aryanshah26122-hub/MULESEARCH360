"""Local synthetic-data investigation API."""
from io import BytesIO
from functools import lru_cache
from threading import Lock
import json
import os
import hmac
import re
import secrets
from pathlib import Path
from datetime import datetime, timezone
from typing import Literal
import networkx as nx
from fastapi import FastAPI, HTTPException, Query, Request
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
from backend.rule_inputs import load_config
from backend.organizer_adapter import EXPLICIT_WARNINGS, REQUIRED as ORGANIZER_REQUIRED, load_organizer_graph
from backend.auth import (
    authenticate,
    create_user,
    list_users,
    read_audit,
    reset_user_password,
    set_user_disabled,
    sign_session,
    users_path,
    verify_session,
    write_audit,
)

# Fail application startup rather than silently using invalid rule settings.
RULE_CONFIGURATION = load_config()
app = FastAPI(title='MuleTrace 360', version='0.1', docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:5173','http://127.0.0.1:5173'], allow_credentials=True, allow_methods=['GET','POST'], allow_headers=['Content-Type','X-CSRF-Token'])

def _auth_required() -> bool:
    if os.environ.get('MULETRACE_REQUIRE_AUTH') == '1' or os.environ.get('DATABASE_URL'):
        return True
    if os.environ.get('MULETRACE_DISABLE_AUTH') == '1':
        return False
    return users_path().exists()

def _secure_headers(response):
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['CDN-Cache-Control'] = 'no-store'
    response.headers['Vercel-CDN-Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self';"
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    return response

@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    return _secure_headers(JSONResponse(status_code=500, content={'detail': 'Internal server error'}))

@app.middleware('http')
async def security_middleware(request: Request, call_next):
    path = request.url.path
    public_paths = {'/api/auth/login', '/api/auth/logout', '/api/auth/me'}
    response = None
    protected_origin = os.environ.get('RENDER', '').lower() == 'true' or os.environ.get('MULETRACE_ENV', '').lower() == 'production'
    if protected_origin:
        expected = os.environ.get('MULETRACE_ORIGIN_SECRET', '')
        if not re.fullmatch(r'[0-9a-f]{64}', expected) or not _auth_required():
            response = JSONResponse(status_code=503, content={'detail': 'Service unavailable'})
        else:
            values = request.headers.getlist('x-muletrace-origin')
            allowed = len(values) == 1 and hmac.compare_digest(expected.encode('ascii'), values[0].encode('utf-8'))
            if not allowed:
                if request.method == 'GET' and path == '/api/auth/me':
                    response = JSONResponse({'status': 'ok'})
                else:
                    response = JSONResponse(status_code=403, content={'detail': 'Forbidden'})
    if response is None:
        user = verify_session(request.cookies.get('mt_session'))
        if _auth_required() and path not in public_paths:
            if not user:
                response = JSONResponse(status_code=401, content={'detail': 'Authentication required'})
            elif path.startswith('/api/admin') and user['role'] != 'admin':
                response = JSONResponse(status_code=403, content={'detail': 'Admin role required'})
            elif request.method in ('POST', 'PUT', 'DELETE'):
                csrf_cookie = request.cookies.get('mt_csrf')
                csrf_header = request.headers.get('X-CSRF-Token')
                if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
                    response = JSONResponse(status_code=403, content={'detail': 'CSRF validation failed'})
        if response is None:
            request.state.user = user
            if protected_origin and path.startswith('/api/') and path not in ('/api/auth/me', '/api/auth/logout'):
                from backend.runtime_limits import current_limiter
                response = await current_limiter().run(lambda: call_next(request))
                if response is None:
                    response = JSONResponse(status_code=503, content={'detail': 'Service busy; try again shortly'}, headers={'Retry-After': '2'})
            else:
                response = await call_next(request)
    return _secure_headers(response)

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
def alerts(limit: int=Query(50,ge=1,le=1000), offset: int=Query(0,ge=0), detector: Literal['model','baseline']='model', tier: Literal['Critical','High','Medium','Low'] | None=None, model_only: bool=False):
    s=service()
    if detector == 'baseline':
        rows=s.baseline[s.baseline.baseline_alert==1].sort_values('baseline_score',ascending=False)
        page=rows.iloc[offset:offset+limit]
        items=[{'account_id':a,'score':float(row.baseline_score),'split':str(s.scores.loc[a,'split'])} for a,row in page.iterrows()]
        total=len(rows)
        return {'total':total,'total_is_exact':True,'returned':len(items),'offset':offset,'limit':limit,'has_more':offset+len(items)<total,'sort_order':'baseline_score_desc','items':items,'detector':detector,'mode':'baseline','disclaimer':DISCLAIMER}
    if model_only and tier is None:
        rows=s.scores[s.scores.alert==1].sort_values('risk_score',ascending=False)
        page=rows.iloc[offset:offset+limit]
        items=[]
        for a,row in page.iterrows():
            ra=rule_assessment(s,a,enrich=False)
            items.append({'account_id':a,'score':float(row.risk_score),'split':str(row['split']),'tier':ra['classification']['tier'],'flagged':ra['classification']['flagged'],'model_alert':True})
        total=len(rows)
        return {'total':total,'total_is_exact':True,'returned':len(items),'offset':offset,'limit':limit,'has_more':offset+len(items)<total,'sort_order':'risk_score_desc','items':items,'detector':detector,'mode':'model_only','tier':None,'disclaimer':DISCLAIMER}
    engine=rule_service()
    cand_100=engine.config['candidate_threshold']*100
    scores_df=s.scores
    if tier is None or tier in ('Critical','High'):
        # Under Policy C2, only score >= t_candidate (or unavailable score if ever present) can be Critical/High.
        pool=scores_df[scores_df.risk_score.isna() | (scores_df.risk_score >= cand_100)].sort_values('risk_score',ascending=False,na_position='first')
        sort_order='risk_score_desc'
        early_stop=False
    elif tier == 'Low':
        # Under Policy C2, only score < t_candidate (or unavailable score) can be Low; ascending order avoids scanning high-score accounts.
        pool=scores_df[scores_df.risk_score.isna() | (scores_df.risk_score < cand_100)].sort_values('risk_score',ascending=True,na_position='first')
        sort_order='risk_score_asc'
        early_stop=True
    else:
        pool=scores_df.sort_values('risk_score',ascending=False,na_position='first')
        sort_order='risk_score_desc'
        early_stop=True
    matched=[]
    has_more=False
    import pandas as pd
    for a,row in pool.iterrows():
        ra=rule_assessment(s,a,enrich=False)
        cls=ra['classification']
        match=(cls['flagged'] is True) if tier is None else (cls['tier'] == tier)
        if match:
            if early_stop and len(matched) >= offset+limit:
                has_more=True
                break
            score_val=None if pd.isna(row.risk_score) else float(row.risk_score)
            matched.append({'account_id':a,'score':score_val,'split':str(row['split']),'tier':cls['tier'],'flagged':cls['flagged'],'model_alert':bool(row['alert'])})
    page=matched[offset:offset+limit]
    if not early_stop:
        total=len(matched)
        total_is_exact=True
        has_more=offset+len(page)<total
    elif has_more:
        total=None
        total_is_exact=False
    else:
        total=len(matched)
        total_is_exact=True
    return {'total':total,'total_is_exact':total_is_exact,'returned':len(page),'offset':offset,'limit':limit,'has_more':has_more,'sort_order':sort_order,'items':page,'detector':detector,'mode':'policy_c2','tier':tier,'disclaimer':DISCLAIMER}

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
    return {'scenarios': [], 'note': 'Ground-truth scenario selection is unavailable. Start from an account or transaction, or use observed review candidates.'}

@app.get('/api/scenarios/{scenario_id}')
def scenario(scenario_id: str):
    # Identical response for all IDs, including former synthetic manifest IDs.
    raise HTTPException(404, 'Scenario not found')

@app.get('/api/metrics')
def metrics():
    # Add derived rates to a copy; historical evaluation.json remains unchanged.
    from backend.evaluation import metrics_from_counts
    report = dict(service().metrics)
    for key in ('test', 'validation', 'baseline_test'):
        saved = report.get(key)
        if saved and all(k in saved for k in ('tp', 'fp', 'fn', 'tn')):
            derived = metrics_from_counts(saved['tp'], saved['fp'], saved['fn'], saved['tn'])
            report[key] = {**saved, 'false_positive_rate': derived['false_positive_rate'], 'false_discovery_rate': derived['false_discovery_rate']}
    report['metric_note'] = 'FDR calculated from saved confusion counts; zero denominators produce 0. Historical artifact unchanged.'
    return report

@app.get('/api/benchmark')
def benchmark():
    path=ROOT / 'benchmarks' / 'paysim' / 'results.json'
    if not path.exists(): return {'available':False, 'note':'Separate PaySim benchmark has not been run.'}
    return {'available':True, **json.loads(path.read_text(encoding='utf-8'))}

_rule_service_lock = Lock()

@lru_cache(maxsize=1)
def _cached_rule_service():
    from backend.rule_engine import RuleEngine
    return RuleEngine.from_v2()

def rule_service():
    # lru_cache alone permits multiple simultaneous initializations.
    with _rule_service_lock:
        return _cached_rule_service()


def rule_assessment(s, account, cutoff=None, enrich=True):
    from backend.risk_tiers import classify
    from backend.case_summary import enrich_rules
    engine = rule_service()
    try:
        rules = engine.evaluate(account, cutoff)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(422, 'Invalid prediction cutoff') from exc
    if enrich:
        rules = enrich_rules(rules, s.transfers, getattr(s, 'tx_by_id', None))
    # Frozen model features do not support historical cutoffs; never reuse a
    # future-informed score as if it were a historical score.
    score = None if cutoff is not None else float(s.scores.loc[account, 'risk_score'])
    classification = classify(score, rules, engine.config['alert_threshold'], engine.config['candidate_threshold'], 100)
    return {'account_id': account, 'rules': rules, 'classification': classification,
            'model_score': score, 'score_units': 'ranking score out of 100',
            'thresholds': {'alert_threshold': engine.config['alert_threshold'], 'candidate_threshold': engine.config['candidate_threshold'], 'provisional': True},
            'model_note': 'Frozen model score unavailable for a requested historical cutoff.' if cutoff else 'Frozen model score; rule results are separate observations.',
            'cutoff': cutoff, 'warnings': list(engine.warnings)}


@app.get('/api/account/{account}/rules')
def account_rules(account: str, cutoff: str | None = Query(None, max_length=40)):
    return rule_assessment(account_service(account), account, cutoff)


@app.get('/api/batch-candidates')
def batch_candidates(offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    s = service()
    rows = s.scores.sort_values('risk_score', ascending=False).iloc[offset:offset + limit]
    items = []
    incomplete = 0
    unresolved_critical = []
    for account in rows.index:
        result = rule_assessment(s, account)
        incomplete += int(result['classification']['rules_incomplete'])
        if result['classification']['unresolved_critical_rules']:
            unresolved_critical.append({'account_id': account, 'rules': result['classification']['unresolved_critical_rules']})
        if result['classification']['batch_candidate']:
            items.append({'account_id': account, 'score': result['model_score'], **result['classification']})
    return {'items': items, 'processed': len(rows), 'offset': offset,
            'next_offset': offset + len(rows) if offset + len(rows) < len(s.scores) else None,
            'rules_incomplete': incomplete, 'unresolved_critical_accounts': unresolved_critical,
            'note': 'A paginated batch admission decision, not the frozen model alert list. Incomplete searches may miss candidates.'}


def build_case_payload(account, s=None):
    from backend.case_summary import build_case_summary
    s = s or account_service(account)
    result = s.evidence(account)
    result['disposition'] = dispositions().get(account)
    ra = rule_assessment(s, account)
    result['rule_assessment'] = ra
    from backend.seed_selection import default_seed
    if ra['classification']['flagged']:
        evidence_ids = {str(tid) for rule in ra['rules'] if rule.get('hit') is True
                        for tid in rule.get('evidence_tx_ids', [])}
        observed = [s.tx_by_id[tid] for tid in evidence_ids if tid in s.tx_by_id]
        result['default_seed'] = default_seed(account, ra['rules'], observed, preindexed=s, transfers=s.transfers)
    else:
        result['default_seed'] = {'available':False,'reason':'No flagged alert evidence; manual transaction selection remains available.'}
    engine = rule_service()
    default_cutoff = str(engine.default_cutoff) if engine.default_cutoff is not None else None
    provenance = {
        'dataset_version': result['dataset_version'],
        'model_version': result['model_version'],
        'prediction_cutoff': ra['cutoff'] or default_cutoff,
        'cutoff_is_snapshot': ra['cutoff'] is None,
        'cutoff_note': 'Dataset-end snapshot; historical per-account cutoffs are pending Step 9.',
        'investigation_time_range': result['investigation_time_range'],
        'model_score_available': ra['classification']['model_score_available'],
    }
    result['provenance'] = provenance
    result['case_summary'] = build_case_summary(account, result, ra, provenance)
    result['warnings'] = list(dict.fromkeys((ra.get('warnings') or []) + (ra['classification'].get('warnings') or [])))
    return result


@app.get('/api/account/{account}/explain')
def explain(account: str):
    return build_case_payload(account)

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
        case=read_cases(investigation_path(), kind='investigations').get(investigation_id)
        if case is None: raise HTTPException(404,'Investigation not found')
        if transaction_id and transaction_id!=case.get('transaction_id'): raise HTTPException(422,'Investigation transaction mismatch')
        tx_id=case.get('transaction_id')
    else: tx_id=transaction_id or (decision or {}).get('transaction_id')
    if not tx_id: return None
    s=service()
    rows=s.transfers
    matches=rows[rows.tx_id==tx_id]
    if len(matches)!=1: raise HTTPException(404,'Reported transaction not found')
    row=matches.iloc[0]
    from backend.complaint_trace import trace
    estimate=trace(rows,tx_id,preindexed=s)
    if estimate.get('available') is False:
        accounting_note='FIFO estimate unavailable: '+estimate.get('reason','unknown reason')
    else:
        notes=[str(x['message']) for x in estimate.get('warnings',[])]
        shortfalls=estimate.get('shortfalls',[])
        notes.extend(f"Untraced funding at {x['account_id']}, transaction {x['tx_id']}, INR {x['amount']:.2f}." for x in shortfalls[:20])
        if len(shortfalls)>20: notes.append(f'{len(shortfalls)-20} additional shortfalls omitted.')
        if estimate.get('limits',{}).get('search_truncated'): notes.append('FIFO search was truncated.')
        accounting_note=' '.join(notes) or 'No FIFO accounting warnings recorded.'
    return {'transaction_id':str(row.tx_id),'starting_amount':float(row.amount),
            'source_account':str(row.src_account),'destination_account':str(row.dst_account),
            'timestamp':str(row.timestamp),'inspected_account':account,'investigation_id':investigation_id or '',
            'accounting_warning':accounting_note,
            'note':'Investigation context only; association is not proof of fund attribution.'}

@app.get('/api/export/{account}/json')
def export_json(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    result=build_case_payload(account)
    result['complaint_context']=report_context(account,transaction_id,investigation_id)
    if investigation_id:
        result['investigation']=read_cases(investigation_path(), kind='investigations')[investigation_id]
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
    g.graph['evidence_note']=gdata['note']
    for node in gdata['nodes']: g.add_node(node['id'],kind=node['kind'])
    for edge in gdata['edges']:
        attrs={k:v for k,v in edge.items() if k not in ('source','target','id')}
        g.add_edge(edge['source'],edge['target'],key=edge['id'],**attrs)
    content='\n'.join(nx.generate_graphml(g)).encode('utf-8')
    return Response(content,media_type='application/graphml+xml',headers={'Content-Disposition':f'attachment; filename="{account}.graphml"','X-Graph-Truncated':str(gdata['truncated']).lower()})

@app.get('/api/export/{account}/pdf')
def export_pdf(account: str, transaction_id: str | None=Query(None,max_length=40), investigation_id: str | None=Query(None,max_length=40)):
    result=build_case_payload(account); stream=BytesIO(); styles=getSampleStyleSheet()
    ra=result['rule_assessment']; cls=ra['classification']; prov=result['provenance']
    score_line=(f"LightGBM score: {result['score']:.3f} / 100; provisional alert threshold: {result['threshold']:.1f}"
                if cls['model_score_available'] else 'Model score: Unavailable')
    rule_lines=[f"{r['rule_id']} ({r['rule_name']}) [{r['status']}]: {r['reason']} | Evidence TXs: {', '.join(r['evidence_tx_ids']) or 'None'}"
                for r in ra['rules'] if r['hit'] is not False]
    lines=[f'MuleTrace 360 case: {account}', DISCLAIMER,
           f"Risk tier: {cls['tier']} ({'Flagged' if cls['flagged'] else 'Watchlist / Not flagged'}) | Batch candidate: {'Yes' if cls['batch_candidate'] else 'No'}",
           f"Dataset: {prov['dataset_version']} | Model: {prov['model_version']} | Prediction cutoff: {prov['prediction_cutoff'] or 'Unavailable'}",
           score_line,
           ('Assumed default investigation seed: ' + result['default_seed']['tx_id'] + '. ' + result['default_seed']['rationale']
            if result['default_seed']['available'] else 'Default investigation seed unavailable: ' + result['default_seed']['reason']),
           'Case summary: ' + result['case_summary']['text'],
           'Behavioural rules (HIT / NOT_EVALUABLE):'] + (rule_lines or ['None']) + [
           'Warnings:'] + (result['warnings'] or ['None']) + [
           'Investigation signals:'] + [e['reason'] for e in result['suspicious_evidence']] + ['Mitigating observations:'] + [e['reason'] for e in result['mitigating_evidence']] + ['Recent observed transactions:']
    decision=dispositions().get(account)
    if investigation_id:
        case=read_cases(investigation_path(), kind='investigations').get(investigation_id)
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
        lines.append('FIFO accounting warnings: '+context['accounting_warning'])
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
    s=service()
    try: return trace(s.transfers,tx_id,hours,max_hops,preindexed=s)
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

_evaluation_lock = Lock()

@lru_cache(maxsize=1)
def _cached_offline_evaluation():
    # The container computes this aggregate in an isolated build process,
    # after verifying the frozen inputs. Development retains the same subprocess.
    prepared = ROOT / 'config' / 'evaluation-aggregate.json'
    if prepared.is_file():
        return json.loads(prepared.read_text(encoding='utf-8'))
    import subprocess, sys
    env=os.environ.copy(); env['PYTHONDONTWRITEBYTECODE']='1'; env['OMP_NUM_THREADS']='1'
    result=subprocess.run([sys.executable,'-m','backend.evaluation'], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60, check=True)
    return json.loads(result.stdout)

def _offline_evaluation():
    # Keep label-bearing data isolated in one short-lived process.
    with _evaluation_lock:
        return _cached_offline_evaluation()

@app.get('/api/evaluation/ranking')
def evaluation_ranking():
    return _offline_evaluation()

@app.get('/api/dataset/fingerprints')
def dataset_fingerprints():
    import hashlib
    names=('accounts.csv','transfers.csv','devices.csv','beneficiaries.csv')
    return {'files':{name:hashlib.sha256((ROOT/'data_v2'/name).read_bytes()).hexdigest() for name in names},'note':'Exact match permits use of already installed frozen V2 artifacts; other datasets are not scored.'}

@app.get('/api/transaction/{tx_id}/chronology')
def complaint_chronology(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    from backend.bidirectional_trace import bidirectional
    s=service()
    try: return bidirectional(s.transfers,tx_id,hours,max_hops,preindexed=s)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/transaction/{tx_id}/proportional')
def complaint_proportional(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5), additional_seeds: str=Query('',max_length=1024)):
    from backend.taint_accounting import proportional_accounting
    s=service()
    seeds=[tx_id]+[x.strip() for x in additional_seeds.split(',') if x.strip()]
    if len(seeds)>20: raise HTTPException(422,'At most 20 seed transactions are supported.')
    try: return proportional_accounting(s.transfers,s.openings,seeds,hours,max_hops,preindexed=s,verified_v2=True)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/transaction/{tx_id}/leads')
def complaint_leads(tx_id: str, hours: int=Query(72,ge=1,le=72), max_hops: int=Query(5,ge=1,le=5)):
    from backend.bidirectional_trace import bidirectional
    from backend.taint_accounting import proportional_accounting
    from backend.review_leads import summarize
    s=service()
    try:
        chronology=bidirectional(s.transfers,tx_id,hours,max_hops,preindexed=s)
        mixing=proportional_accounting(s.transfers,s.openings,tx_id,hours,max_hops,preindexed=s,verified_v2=True)
        features=s.features[['recurring_cadence_score']].to_dict(orient='index')
        return summarize(chronology,mixing,features)
    except KeyError: raise HTTPException(404,'Transaction not found')

@app.get('/api/candidate-gate')
def candidate_gate():
    from backend.candidate_gate import candidates,measure
    import pandas as pd
    s=service(); items=candidates(s.features,s.scores,s.graph)
    statuses={a:case.get('status','open') for a,case in dispositions().items()}
    for case in sorted(read_cases(investigation_path(), kind='investigations').values(),key=lambda x:x.get('updated_at','')):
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
    return {'investigations':list(read_cases(investigation_path(), kind='investigations').values()),'note':'Legacy account-keyed cases remain separately available at /api/cases.'}

@app.get('/api/investigations/{investigation_id}')
def investigation_detail(investigation_id: str):
    case=read_cases(investigation_path(), kind='investigations').get(investigation_id)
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
    return _offline_evaluation()['ring_recovery']

def _organizer_dir():
    override=os.environ.get('MULETRACE_ORGANIZER_DIR')
    return Path(override) if override else ROOT/'organizer_data'

def _organizer_file_inventory(directory: Path):
    present=[]
    missing=[]
    for name in ORGANIZER_REQUIRED:
        csv=directory/f'{name}.csv'
        js=directory/f'{name}.json'
        if csv.exists():
            present.append(csv.name)
        elif js.exists():
            present.append(js.name)
        else:
            missing.append(name)
    return present, missing

def _format_organizer_metadata(res: dict):
    return {
        'available': True,
        'run_id': res['run_id'],
        'created_at': res['created_at'],
        'input_files': res['input_files'],
        'fingerprints': res['fingerprints'],
        'row_counts': res['row_counts'],
        'graph_counts': res['graph_counts'],
        'validation': res['validation'],
        'warnings': res['warnings'],
        'scoring_available': False,
        'note': res['note'],
    }

@app.get('/api/organizer/status')
def organizer_status():
    directory=_organizer_dir()
    present, missing=_organizer_file_inventory(directory) if directory.exists() else ([], list(ORGANIZER_REQUIRED.keys()))
    if not present:
        return {
            'available': False,
            'expected_files': [f'{name}.csv' for name in ORGANIZER_REQUIRED],
            'present_files': [],
            'missing_tables': missing,
            'validation': {'status': 'missing', 'errors': []},
            'warnings': list(EXPLICIT_WARNINGS),
            'scoring_available': False,
            'note': 'No organizer dataset found in organizer_data/. Supply the expected CSV or JSON tables.',
        }
    try:
        res=load_organizer_graph(directory)
        return _format_organizer_metadata(res)
    except ValueError as exc:
        return {
            'available': False,
            'expected_files': [f'{name}.csv' for name in ORGANIZER_REQUIRED],
            'present_files': present,
            'missing_tables': missing,
            'validation': {'status': 'invalid', 'errors': [str(exc)]},
            'warnings': list(EXPLICIT_WARNINGS),
            'scoring_available': False,
            'note': 'Organizer dataset validation failed.',
        }

@app.post('/api/organizer/load')
def organizer_load():
    directory=_organizer_dir()
    present, _=_organizer_file_inventory(directory) if directory.exists() else ([], list(ORGANIZER_REQUIRED.keys()))
    if not present:
        raise HTTPException(404, 'No organizer dataset found in organizer_data/')
    try:
        res=load_organizer_graph(directory)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return _format_organizer_metadata(res)


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp_code: str = Field(default='', max_length=32)


class CreateUserBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=12, max_length=256)
    role: Literal['analyst', 'admin'] = 'analyst'


class ResetPasswordBody(BaseModel):
    password: str = Field(min_length=12, max_length=256)


@app.post('/api/auth/login')
def auth_login(body: LoginBody, response: Response):
    try:
        user = authenticate(body.username, body.password, body.totp_code)
    except PermissionError as exc:
        write_audit('login_locked', body.username)
        raise HTTPException(429, str(exc))
    if not user:
        write_audit('login_failed', body.username)
        raise HTTPException(401, 'Invalid credentials')
    token = sign_session(user['username'], user['role'])
    csrf = secrets.token_hex(16)
    secure = os.environ.get('MULETRACE_SECURE_COOKIE') == '1'
    response.set_cookie('mt_session', token, httponly=True, samesite='lax', secure=secure, max_age=8 * 3600)
    response.set_cookie('mt_csrf', csrf, httponly=False, samesite='lax', secure=secure, max_age=8 * 3600)
    write_audit('login_success', user['username'], {'role': user['role']})
    return {'authenticated': True, 'user': user}


@app.post('/api/auth/logout')
def auth_logout(request: Request, response: Response):
    user = getattr(request.state, 'user', None)
    if user:
        write_audit('logout', user['username'])
    response.delete_cookie('mt_session')
    response.delete_cookie('mt_csrf')
    return {'authenticated': False}


@app.get('/api/auth/me')
def auth_me(request: Request):
    user = verify_session(request.cookies.get('mt_session'))
    return {'authenticated': bool(user), 'auth_required': _auth_required(), 'user': user}


@app.get('/api/admin/users')
def admin_list_users():
    return {'users': list_users()}


@app.post('/api/admin/users')
def admin_create_user(body: CreateUserBody, request: Request):
    try:
        created = create_user(body.username, body.password, body.role)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    actor = request.state.user['username'] if getattr(request.state, 'user', None) else 'system'
    write_audit('admin_create_user', actor, {'target': created['username'], 'role': created['role']})
    return created


@app.post('/api/admin/users/{username}/disable')
def admin_disable_user(username: str, request: Request, disabled: bool = True):
    try:
        set_user_disabled(username, disabled)
    except KeyError:
        raise HTTPException(404, 'User not found')
    actor = request.state.user['username'] if getattr(request.state, 'user', None) else 'system'
    write_audit('admin_disable_user', actor, {'target': username, 'disabled': disabled})
    return {'username': username, 'disabled': disabled}


@app.post('/api/admin/users/{username}/reset-password')
def admin_reset_password(username: str, body: ResetPasswordBody, request: Request):
    try:
        reset_user_password(username, body.password)
    except KeyError:
        raise HTTPException(404, 'User not found')
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    actor = request.state.user['username'] if getattr(request.state, 'user', None) else 'system'
    write_audit('admin_reset_password', actor, {'target': username})
    return {'username': username, 'reset': True}


@app.get('/api/admin/audit')
def admin_audit_log():
    return {'events': read_audit()}
