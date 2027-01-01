"""Authentication, Argon2id password hashing, TOTP 2FA, sessions, and audit log."""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
import pyotp

ROOT = Path(__file__).resolve().parent.parent
PH = PasswordHasher()
SESSION_TTL_SECONDS = 8 * 3600
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 900
_FAILED_LOGINS: dict[str, list[float]] = {}


def _secret_key() -> bytes:
    key = os.environ.get('MULETRACE_SESSION_SECRET')
    if os.environ.get('DATABASE_URL') and (not key or len(key.encode('utf-8')) < 32):
        raise RuntimeError('DATABASE_URL requires MULETRACE_SESSION_SECRET of at least 32 bytes')
    if key:
        return key.encode('utf-8')
    # Ephemeral per-process secret for local dev when env var is unset.
    if not hasattr(_secret_key, '_ephemeral'):
        _secret_key._ephemeral = secrets.token_bytes(32)
    return _secret_key._ephemeral


def users_path() -> Path:
    override = os.environ.get('MULETRACE_USERS_FILE')
    return Path(override) if override else ROOT / 'exports' / 'users.json'


def audit_log_path() -> Path:
    override = os.environ.get('MULETRACE_AUDIT_LOG')
    return Path(override) if override else ROOT / 'exports' / 'audit_log.jsonl'


def _read_users() -> dict:
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            return {name: data for name, data in conn.execute('SELECT username, data FROM mt_users')}
    p = users_path()
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}


def _write_users(data: dict) -> None:
    p = users_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2), encoding='utf-8')


def write_audit(event: str, actor: str, detail: dict | None = None) -> None:
    entry = {
        'timestamp': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'event': event,
        'actor': actor,
        'detail': detail or {},
    }
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            conn.execute('INSERT INTO mt_audit_logs (data) VALUES (%s)', (db.Jsonb(entry),))
        return
    p = audit_log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a', encoding='utf-8') as f:
        f.write(json.dumps(entry) + '\n')


def read_audit(limit: int = 200) -> list[dict]:
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            return [r[0] for r in conn.execute('SELECT data FROM mt_audit_logs ORDER BY id DESC LIMIT %s', (limit,))]
    p = audit_log_path()
    if not p.exists():
        return []
    lines = p.read_text(encoding='utf-8').splitlines()
    return [json.loads(line) for line in reversed(lines[-limit:]) if line.strip()]


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < 12:
        raise ValueError('Password must be at least 12 characters.')


def create_user(username: str, password: str, role: str = 'analyst') -> dict:
    username = username.strip()
    if not username or role not in ('analyst', 'admin'):
        raise ValueError('Invalid username or role.')
    validate_password(password)
    totp_secret = pyotp.random_base32() if role == 'admin' else None
    recovery_codes = [secrets.token_hex(4) for _ in range(6)] if role == 'admin' else []
    user = {
        'username': username,
        'role': role,
        'password_hash': PH.hash(password),
        'disabled': False,
        'totp_secret': totp_secret,
        'recovery_hashes': [PH.hash(c) for c in recovery_codes],
        'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            db.lock_key(conn, 'user', username)
            if conn.execute('SELECT 1 FROM mt_users WHERE username = %s', (username,)).fetchone():
                raise ValueError('User already exists.')
            conn.execute('INSERT INTO mt_users (username, data) VALUES (%s, %s)', (username, db.Jsonb(user)))
    else:
        users = _read_users()
        if username in users:
            raise ValueError('User already exists.')
        users[username] = user
        _write_users(users)
    return {
        'username': username,
        'role': role,
        'totp_secret': totp_secret,
        'recovery_codes': recovery_codes,
    }


def set_user_disabled(username: str, disabled: bool) -> None:
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            db.lock_key(conn, 'user', username)
            row = conn.execute('SELECT data FROM mt_users WHERE username = %s', (username,)).fetchone()
            if not row: raise KeyError(username)
            user = row[0]; user['disabled'] = bool(disabled)
            conn.execute('UPDATE mt_users SET data = %s WHERE username = %s', (db.Jsonb(user), username))
        return
    users = _read_users()
    if username not in users:
        raise KeyError(username)
    users[username]['disabled'] = bool(disabled)
    _write_users(users)


def reset_user_password(username: str, new_password: str) -> None:
    validate_password(new_password)
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            db.lock_key(conn, 'user', username)
            row = conn.execute('SELECT data FROM mt_users WHERE username = %s', (username,)).fetchone()
            if not row: raise KeyError(username)
            user = row[0]; user['password_hash'] = PH.hash(new_password)
            conn.execute('UPDATE mt_users SET data = %s WHERE username = %s', (db.Jsonb(user), username))
        return
    users = _read_users()
    if username not in users:
        raise KeyError(username)
    users[username]['password_hash'] = PH.hash(new_password)
    _write_users(users)


def list_users() -> list[dict]:
    return [
        {
            'username': u['username'],
            'role': u['role'],
            'disabled': u.get('disabled', False),
            'created_at': u.get('created_at'),
            'totp_enabled': bool(u.get('totp_secret')),
        }
        for u in _read_users().values()
    ]


def is_locked_out(username: str) -> bool:
    from backend import postgres_store as db
    if db.enabled():
        with db.connect() as conn:
            row = conn.execute('SELECT attempts FROM mt_login_attempts WHERE username = %s', (username,)).fetchone()
            return bool(row and len([t for t in row[0] if time.time() - t < LOCKOUT_SECONDS]) >= MAX_LOGIN_ATTEMPTS)
    now = time.time()
    attempts = [t for t in _FAILED_LOGINS.get(username, []) if now - t < LOCKOUT_SECONDS]
    _FAILED_LOGINS[username] = attempts
    return len(attempts) >= MAX_LOGIN_ATTEMPTS


def authenticate(username: str, password: str, totp_code: str = '') -> dict | None:
    from backend import postgres_store as db
    if db.enabled():
        return _authenticate_postgres(db, username, password, totp_code)
    if is_locked_out(username):
        raise PermissionError('Account temporarily locked due to repeated failed logins.')
    users = _read_users()
    user = users.get(username)
    if not user or user.get('disabled'):
        _FAILED_LOGINS.setdefault(username, []).append(time.time())
        return None
    try:
        PH.verify(user['password_hash'], password)
    except VerifyMismatchError:
        _FAILED_LOGINS.setdefault(username, []).append(time.time())
        return None
    if user.get('totp_secret'):
        code = (totp_code or '').strip()
        totp = pyotp.TOTP(user['totp_secret'])
        valid = bool(code and totp.verify(code, valid_window=1))
        if not valid and code:
            for idx, rh in enumerate(user.get('recovery_hashes', [])):
                try:
                    PH.verify(rh, code)
                    user['recovery_hashes'].pop(idx)
                    _write_users(users)
                    valid = True
                    break
                except VerifyMismatchError:
                    continue
        if not valid:
            _FAILED_LOGINS.setdefault(username, []).append(time.time())
            return None
    _FAILED_LOGINS.pop(username, None)
    return {'username': user['username'], 'role': user['role']}


def _authenticate_postgres(db, username, password, totp_code):
    with db.connect() as conn:
        db.lock_key(conn, 'user', username)
        row = conn.execute('SELECT attempts FROM mt_login_attempts WHERE username = %s', (username,)).fetchone()
        now = time.time()
        attempts = [t for t in (row[0] if row else []) if now - t < LOCKOUT_SECONDS]
        if len(attempts) >= MAX_LOGIN_ATTEMPTS:
            raise PermissionError('Account temporarily locked due to repeated failed logins.')
        row = conn.execute('SELECT data FROM mt_users WHERE username = %s', (username,)).fetchone()
        user = row[0] if row else None
        valid = bool(user and not user.get('disabled'))
        if valid:
            try: PH.verify(user['password_hash'], password)
            except VerifyMismatchError: valid = False
        if valid and user.get('totp_secret'):
            code = (totp_code or '').strip()
            valid = bool(code and pyotp.TOTP(user['totp_secret']).verify(code, valid_window=1))
            if not valid and code:
                for idx, hashed in enumerate(user.get('recovery_hashes', [])):
                    try:
                        PH.verify(hashed, code)
                        user['recovery_hashes'].pop(idx)
                        conn.execute('UPDATE mt_users SET data = %s WHERE username = %s', (db.Jsonb(user), username))
                        valid = True
                        break
                    except VerifyMismatchError: pass
        if not valid:
            attempts.append(now)
            conn.execute('INSERT INTO mt_login_attempts (username, attempts) VALUES (%s, %s) ON CONFLICT (username) DO UPDATE SET attempts = EXCLUDED.attempts', (username, db.Jsonb(attempts)))
            return None
        conn.execute('DELETE FROM mt_login_attempts WHERE username = %s', (username,))
        return {'username': user['username'], 'role': user['role']}


def sign_session(username: str, role: str) -> str:
    exp = int(time.time()) + SESSION_TTL_SECONDS
    payload = f'{username}|{role}|{exp}'
    sig = hmac.new(_secret_key(), payload.encode('utf-8'), hashlib.sha256).hexdigest()
    return f'{payload}|{sig}'


def verify_session(token: str | None) -> dict | None:
    if not token or token.count('|') != 3:
        return None
    username, role, exp_str, sig = token.split('|', 3)
    payload = f'{username}|{role}|{exp_str}'
    expected = hmac.new(_secret_key(), payload.encode('utf-8'), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    if int(exp_str) < int(time.time()):
        return None
    user = _read_users().get(username)
    if not user or user.get('disabled'):
        return None
    return {'username': username, 'role': user['role']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='MuleTrace 360 user administration')
    sub = parser.add_subparsers(dest='cmd', required=True)
    adm = sub.add_parser('create-admin', help='Create an admin user with TOTP 2FA')
    adm.add_argument('--username', required=True)
    jdg = sub.add_parser('create-judge', help='Create a judge analyst account')
    jdg.add_argument('--username', required=True)
    args = parser.parse_args()
    if args.cmd == 'create-admin':
        pw = getpass.getpass('Admin password (min 12 chars): ')
        res = create_user(args.username, pw, role='admin')
        uri = pyotp.TOTP(res['totp_secret']).provisioning_uri(name=res['username'], issuer_name='MuleTrace 360')
        print(f"Created admin '{res['username']}'.")
        print(f"TOTP URI: {uri}")
        print(f"Recovery codes (save offline): {', '.join(res['recovery_codes'])}")
    elif args.cmd == 'create-judge':
        pw = getpass.getpass('Judge analyst password (min 12 chars): ')
        res = create_user(args.username, pw, role='analyst')
        print(f"Created judge analyst '{res['username']}'.")
