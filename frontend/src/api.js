const RETRY_DELAYS = [1000, 2000, 4000, 8000, 10000];
const TRANSIENT_STATUSES = new Set([502, 503, 504]);
const REQUEST_TIMEOUT_MS = 20000;

const getCookie = name => {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : '';
};

// Only reads are replayed. A write might have succeeded even if its response was lost.
export async function fetchWithRetry(url, options = {}, {
  fetchImpl = fetch,
  sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
  delays = RETRY_DELAYS,
  timeoutMs = REQUEST_TIMEOUT_MS,
} = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const retryable = method === 'GET';
  for (let attempt = 0; ; attempt++) {
    const controller = new AbortController();
    const cancel = () => controller.abort();
    if (options.signal?.aborted) cancel();
    else options.signal?.addEventListener('abort', cancel, {once: true});
    const timer = retryable ? setTimeout(cancel, timeoutMs) : null;
    let response;
    try {
      response = await fetchImpl(url, {...options, signal: controller.signal});
    } catch (error) {
      if (!retryable || options.signal?.aborted || attempt >= delays.length) throw error;
    } finally {
      if (timer !== null) clearTimeout(timer);
      options.signal?.removeEventListener('abort', cancel);
    }
    if (response && (!retryable || !TRANSIENT_STATUSES.has(response.status) || attempt >= delays.length)) return response;
    await sleep(delays[attempt]);
    if (options.signal?.aborted) throw new DOMException('Request aborted', 'AbortError');
  }
}

let investigationQueue = Promise.resolve();
let investigationGeneration = 0;

export function cancelInvestigationReads() {
  investigationGeneration++;
}

export function api(path, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  if (method === 'GET' && (path.startsWith('/account/') || path.startsWith('/transaction/'))) {
    const generation = investigationGeneration;
    const task = investigationQueue.then(() => {
      if (generation !== investigationGeneration) throw new DOMException('Request cancelled', 'AbortError');
      return performApi(path, options);
    });
    investigationQueue = task.catch(() => {});
    return task;
  }
  return performApi(path, options);
}

async function performApi(path, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const endpoint = `/api${path}`;
  const headers = {'Content-Type': 'application/json', ...(options.headers || {})};
  if (['POST', 'PUT', 'DELETE'].includes(method)) {
    const csrf = getCookie('mt_csrf');
    if (csrf) headers['X-CSRF-Token'] = csrf;
  }
  const response = await fetchWithRetry(endpoint, {...options, credentials: 'include', headers});
  if (!response.ok) {
    let raw = '';
    try { raw = await response.text(); } catch {}
    let detail = '';
    if (raw) {
      try {
        const body = JSON.parse(raw);
        if (typeof body?.detail === 'string') detail = body.detail;
        else if (Array.isArray(body?.detail)) detail = body.detail.map(x => x?.msg).filter(Boolean).join('; ');
      } catch {
        const trimmed = raw.trim().replace(/\s+/g, ' ');
        if (trimmed) detail = trimmed.slice(0, 140);
      }
    }
    const contentType = response.headers.get('content-type') || '';
    if (detail) throw new Error(`${detail} (${method} ${endpoint}, HTTP ${response.status})`);
    if (response.status === 500 && !raw && contentType.includes('text/plain')) {
      throw new Error(`${method} ${endpoint} failed (HTTP 500) — empty text/plain response (check that the backend is reachable or inspect Vite proxy/server logs).`);
    }
    throw new Error(`${method} ${endpoint} failed (HTTP ${response.status})`);
  }
  return response.json();
}

export async function readSession() {
  const session = await api('/auth/me');
  // The direct-origin liveness response is not an authentication response.
  if (typeof session?.authenticated !== 'boolean' || typeof session?.auth_required !== 'boolean') {
    throw new Error('The backend did not return authentication status.');
  }
  return {checked: true, ...session};
}

export async function signIn(credentials) {
  await api('/auth/login', {method: 'POST', body: JSON.stringify(credentials)});
  const session = await readSession();
  if (!session.authenticated) {
    throw new Error('Sign-in could not be confirmed. Check that session cookies are enabled and try again.');
  }
  return session;
}

export const canLoadProtectedData = auth =>
  auth.checked && (!auth.auth_required || auth.authenticated);
