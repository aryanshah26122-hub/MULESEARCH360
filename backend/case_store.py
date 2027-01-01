"""Atomic, single-process local case history storage."""
import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from datetime import datetime, timezone

_lock=RLock()

def read_cases(path, kind='cases'):
    from backend import postgres_store as db
    if db.enabled():
        return db.read_records(kind)
    path=Path(path)
    with _lock:
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}

def save_case(path,account,record):
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            db.lock_key(conn, 'case', account)
            row = conn.execute('SELECT data FROM mt_cases WHERE account_id = %s', (account,)).fetchone()
            previous = row[0] if row else {}
            history = list(previous.get('history', []))
            if previous and not history and 'status' in previous:
                history.append({'status': previous['status'], 'notes': previous.get('notes', ''), 'recorded_at': None})
            history.append({**record, 'recorded_at': datetime.now(timezone.utc).isoformat()})
            result = {**record, 'history': history}
            db.write_record(conn, 'cases', account, result)
            return result
    path=Path(path)
    with _lock:
        data=read_cases(path)
        previous=data.get(account,{})
        history=list(previous.get('history',[]))
        if previous and not history and 'status' in previous:
            history.append({'status':previous['status'], 'notes':previous.get('notes',''), 'recorded_at':None})
        history.append({**record,'recorded_at':datetime.now(timezone.utc).isoformat()})
        data[account]={**record,'history':history}
        path.parent.mkdir(parents=True,exist_ok=True)
        temp_name=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,prefix='.case-',suffix='.tmp',delete=False) as stream:
                temp_name=stream.name
                json.dump(data,stream,indent=2,ensure_ascii=False)
                stream.flush();os.fsync(stream.fileno())
            os.replace(temp_name,path)
            temp_name=None
        finally:
            if temp_name is not None:
                try: os.unlink(temp_name)
                except FileNotFoundError: pass
        return data[account]


def save_investigation(path, investigation_id, transaction_id, account, record, inspected_accounts=None):
    """Store separate investigations, leaving legacy account-keyed files untouched."""
    import uuid
    uuid.UUID(investigation_id)
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            db.lock_key(conn, 'investigation', investigation_id)
            row = conn.execute('SELECT data FROM mt_investigations WHERE investigation_id = %s', (investigation_id,)).fetchone()
            now = datetime.now(timezone.utc).isoformat()
            case = row[0] if row else {'investigation_id': investigation_id, 'transaction_id': transaction_id, 'created_at': now, 'accounts': {}}
            if case.get('transaction_id') != transaction_id:
                raise ValueError('Investigation transaction cannot be changed')
            case['inspected_accounts'] = list(dict.fromkeys(case.get('inspected_accounts', []) + (inspected_accounts or []) + [account]))
            prior = case['accounts'].get(account, {})
            history = list(prior.get('history', []))
            history.append({**record, 'recorded_at': now})
            case['accounts'][account] = {**record, 'history': history}
            case['updated_at'] = now
            case['last_account'] = account
            db.write_record(conn, 'investigations', investigation_id, case)
            return case
    path=Path(path)
    with _lock:
        data=read_cases(path); now=datetime.now(timezone.utc).isoformat()
        case=data.get(investigation_id)
        if case is None:
            case={'investigation_id':investigation_id,'transaction_id':transaction_id,'created_at':now,'accounts':{}}
        elif case.get('transaction_id')!=transaction_id:
            raise ValueError('Investigation transaction cannot be changed')
        case['inspected_accounts']=list(dict.fromkeys(case.get('inspected_accounts',[])+(inspected_accounts or [])+[account]))
        prior=case['accounts'].get(account,{}); history=list(prior.get('history',[]))
        event={**record,'recorded_at':now}; history.append(event)
        case['accounts'][account]={**record,'history':history};case['updated_at']=now;case['last_account']=account;data[investigation_id]=case
        path.parent.mkdir(parents=True,exist_ok=True); temp_name=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,prefix='.investigation-',suffix='.tmp',delete=False) as f:
                temp_name=f.name;json.dump(data,f,indent=2,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.replace(temp_name,path);temp_name=None
        finally:
            if temp_name is not None:
                try: os.unlink(temp_name)
                except FileNotFoundError: pass
        return case
