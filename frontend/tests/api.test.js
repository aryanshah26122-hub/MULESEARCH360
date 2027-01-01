import test from 'node:test';
import assert from 'node:assert/strict';
import {api, canLoadProtectedData, cancelInvestigationReads, fetchWithRetry, readSession, signIn} from '../src/api.js';

const response = (status, body = {}) => new Response(JSON.stringify(body), {
  status,
  headers: {'content-type': 'application/json'},
});

test('safe reads retry transient gateway responses with bounded backoff', async () => {
  const statuses = [502, 503, 504, 200];
  const waits = [];
  let calls = 0;
  const result = await fetchWithRetry('/api/auth/me', {}, {
    fetchImpl: async () => response(statuses[calls++]),
    delays: [1, 2, 4],
    sleep: async ms => waits.push(ms),
  });
  assert.equal(result.status, 200);
  assert.equal(calls, 4);
  assert.deepEqual(waits, [1, 2, 4]);
});

test('safe reads stop after the retry limit and never retry 401', async () => {
  for (const status of [503, 401]) {
    let calls = 0;
    const result = await fetchWithRetry('/api/cases', {}, {
      fetchImpl: async () => { calls++; return response(status); },
      delays: [1, 2],
      sleep: async () => {},
    });
    assert.equal(result.status, status);
    assert.equal(calls, status === 503 ? 3 : 1);
  }
});

test('network errors are bounded for reads and writes are never replayed', async () => {
  let calls = 0;
  await assert.rejects(fetchWithRetry('/api/cases', {}, {
    fetchImpl: async () => { calls++; throw new TypeError('offline'); },
    delays: [1, 2],
    sleep: async () => {},
  }), /offline/);
  assert.equal(calls, 3);
  for (const status of [502, 503, 504]) {
    calls = 0;
    const result = await fetchWithRetry('/api/login', {method: 'POST'}, {
      fetchImpl: async () => { calls++; return response(status); },
      delays: [1, 2],
      sleep: async () => { throw new Error('write must not retry'); },
    });
    assert.equal(result.status, status);
    assert.equal(calls, 1);
  }
  calls = 0;
  await assert.rejects(fetchWithRetry('/api/login', {method: 'POST'}, {
    fetchImpl: async () => { calls++; throw new TypeError('offline'); },
    delays: [1, 2],
    sleep: async () => { throw new Error('write must not retry'); },
  }), /offline/);
  assert.equal(calls, 1);
});

test('authentication must be confirmed before protected data loads', async () => {
  assert.equal(canLoadProtectedData({checked: false, auth_required: false, authenticated: false}), false);
  assert.equal(canLoadProtectedData({checked: true, auth_required: true, authenticated: false}), false);
  assert.equal(canLoadProtectedData({checked: true, auth_required: true, authenticated: true}), true);
  assert.equal(canLoadProtectedData({checked: true, auth_required: false, authenticated: false}), true);
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = {cookie: 'mt_csrf=test-token'};
  try {
    let request;
    globalThis.fetch = async (url, options) => {
      request = {url, options};
      return response(200, {status: 'ok'});
    };
    await assert.rejects(readSession(), /authentication status/);
    assert.equal(request.options.credentials, 'include');
    globalThis.fetch = async (url, options) => {
      request = {url, options};
      return response(200, {authenticated: true, auth_required: true, user: {role: 'analyst'}});
    };
    const session = await readSession();
    assert.equal(canLoadProtectedData(session), true);
    await api('/auth/logout', {method: 'POST'});
    assert.equal(request.options.headers['X-CSRF-Token'], 'test-token');
    assert.equal(request.options.credentials, 'include');
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
  }
});

test('sign-in waits for the session check before it permits protected requests', async () => {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = {cookie: ''};
  const calls = [];
  let finishSession;
  let requestStarted;
  const sessionStarted = new Promise(resolve => { requestStarted = resolve; });
  try {
    globalThis.fetch = async (url, options) => {
      calls.push([url, options.method || 'GET']);
      if (url === '/api/auth/login') return response(200, {user: {username: 'test'}});
      if (url === '/api/auth/me') {
        requestStarted();
        return new Promise(resolve => { finishSession = resolve; });
      }
      throw new Error('Unexpected protected request');
    };
    let auth = {checked: true, auth_required: true, authenticated: false};
    const pending = signIn({username: 'test', password: 'test', totp_code: ''}).then(session => { auth = session; });
    await sessionStarted;
    assert.equal(canLoadProtectedData(auth), false);
    assert.deepEqual(calls, [['/api/auth/login', 'POST'], ['/api/auth/me', 'GET']]);
    finishSession(response(200, {authenticated: true, auth_required: true, user: {username: 'test'}}));
    await pending;
    assert.equal(canLoadProtectedData(auth), true);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
  }
});

test('successful login without a confirmed session does not grant access', async () => {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = {cookie: ''};
  try {
    globalThis.fetch = async url => url === '/api/auth/login'
      ? response(200, {user: {username: 'test'}})
      : response(200, {authenticated: false, auth_required: true, user: null});
    await assert.rejects(signIn({username: 'test', password: 'test'}), /could not be confirmed/);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
  }
});

test('investigation reads start sequentially while writes are not queued', async () => {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = {cookie: ''};
  const calls = [];
  let release;
  let started;
  const firstStarted = new Promise(resolve => { started = resolve; });
  try {
    globalThis.fetch = async (url, options) => {
      calls.push([url, options.method || 'GET']);
      if (url === '/api/account/A/explain') {
        started();
        return new Promise(resolve => { release = resolve; });
      }
      return response(200, {ok: true});
    };
    const first = api('/account/A/explain');
    const second = api('/account/A/graph');
    await firstStarted;
    await api('/auth/logout', {method: 'POST'});
    assert.deepEqual(calls, [['/api/account/A/explain', 'GET'], ['/api/auth/logout', 'POST']]);
    release(response(200, {ok: true}));
    await Promise.all([first, second]);
    assert.deepEqual(calls[2], ['/api/account/A/graph', 'GET']);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
  }
});

test('logging out cancels queued investigation reads before they are sent', async () => {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = {cookie: ''};
  let release, started;
  let calls = 0;
  const firstStarted = new Promise(resolve => { started = resolve; });
  try {
    globalThis.fetch = async () => {
      calls++;
      started();
      return new Promise(resolve => { release = resolve; });
    };
    const first = api('/account/A/explain');
    const second = api('/account/A/graph');
    await firstStarted;
    cancelInvestigationReads();
    release(response(200, {ok: true}));
    await first;
    await assert.rejects(second, {name: 'AbortError'});
    assert.equal(calls, 1);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
  }
});
