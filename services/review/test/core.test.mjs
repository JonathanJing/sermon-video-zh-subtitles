import test from 'node:test';
import assert from 'node:assert/strict';
import { createService, signToken, verifyToken, safeNext, gateKey, ApiError } from '../core.mjs';

const ORIGIN = 'https://review.example.web.app';
const KEY = 'k'.repeat(48);
const PRODUCTION = '20261129-sample';
const GATE = 'l1.english-review';
const BINDINGS = { anchorsSha256: 'a'.repeat(64), sourceMediaSha256: 'b'.repeat(64) };

function mirrorGate(state = 'open', revision = 1, lastDecision = null) {
  return {
    gateJson: JSON.stringify({ schemaVersion: 'sermon-review-gate-v1', gateId: GATE, kind: 'english', production: PRODUCTION, locale: null,
      title: '英文表批准', state, revision, openedAt: '2026-11-29T03:00:00+00:00', bindings: BINDINGS,
      labels: { machineGenerated: true, humanApproval: false }, episode: {} }),
    lastDecisionJson: lastDecision ? JSON.stringify(lastDecision) : null,
    dataSha256: 'd'.repeat(64),
    assets: { 'clips/s0001.wav': { object: `objects/${'e'.repeat(64)}.wav`, contentType: 'audio/wav' } },
  };
}

function setup({ time = Date.UTC(2026, 10, 29) } = {}) {
  const docs = { productions: new Map(), gates: new Map(), decisions: new Map() };
  docs.productions.set(PRODUCTION, { indexJson: JSON.stringify({ schemaVersion: 'sermon-review-index-v1', production: PRODUCTION, gates: [] }), syncedAt: '2026-11-29T03:00:00Z' });
  docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate());
  const list = (key) => [...docs.decisions.values()].filter((d) => d.gateKey === key).map((d) => structuredClone(d));
  const store = {
    async latestProduction() { return [...docs.productions.keys()][0] || null; },
    async getProduction(name) { return docs.productions.get(name) || null; },
    async getGate(key) { return docs.gates.get(key) || null; },
    async listDecisions(key) { return list(key); },
    async readData() { return { rows: [{ id: 's0001' }] }; },
    async signedUrl(object) { return `https://storage.googleapis.com/bucket/${object}?sig=1`; },
    async transaction(callback) {
      const created = [];
      const result = await callback({
        async getDecision(id) { return docs.decisions.get(id) || null; },
        async getGate(key) { return docs.gates.get(key) || null; },
        async listDecisions(key) { return list(key); },
        createDecision(id, value) { assert.equal(docs.decisions.has(id), false); created.push([id, value]); },
      });
      for (const [id, value] of created) docs.decisions.set(id, structuredClone(value));
      return result;
    },
  };
  const clock = { now: time };
  const identities = new Map();
  const service = createService({
    store, now: () => clock.now, random: (n) => Buffer.alloc(n, 7),
    config: { origin: ORIGIN, oauthClientId: 'id.apps.googleusercontent.com', reviewers: ['Me@Example.com'] },
    secrets: { sessionKey: () => KEY },
    verifyGoogleCode: async (code) => identities.get(code),
  });
  const session = (email = 'me@example.com', exp = clock.now + 3600000) => `__session=${signToken(KEY, { t: 'session', email, name: 'Me', exp })}`;
  const call = (request) => service({ method: 'GET', query: {}, ...request });
  return { service, call, docs, clock, identities, session };
}

function decision(overrides = {}) {
  return { schemaVersion: 'sermon-review-decision-v1', gateId: GATE, kind: 'english', production: PRODUCTION, locale: null,
    revision: 1, bindings: { ...BINDINGS }, verdict: 'approved', checks: {}, payload: { edits: [] }, note: '',
    idempotencyKey: 'key-0000000000000001', client: { submittedAt: '2026-11-29T04:00:00Z', userAgent: 'test' }, ...overrides };
}

const post = (t, body, extra = {}) => t.call({ method: 'POST', path: '/api/decisions', origin: ORIGIN, contentType: 'application/json',
  rawBytes: JSON.stringify(body).length, body, cookie: t.session(), ...extra });

async function rejects(promise, status, code) {
  await assert.rejects(promise, (error) => error instanceof ApiError && error.status === status && (!code || error.code === code));
}

test('tokens: signed, expiring, tamper-evident', () => {
  const token = signToken(KEY, { t: 'session', email: 'a@b', exp: 2000 });
  assert.equal(verifyToken(KEY, token, 1000).email, 'a@b');
  assert.equal(verifyToken(KEY, token, 3000), null);
  assert.equal(verifyToken('other'.repeat(10), token, 1000), null);
  assert.equal(verifyToken(KEY, `${token}x`, 1000), null);
  assert.equal(verifyToken(KEY, 'garbage', 1000), null);
});

test('next after sign-in stays on this site', () => {
  assert.equal(safeNext('/track.html?production=p&gate=l3.review.ko'), '/track.html?production=p&gate=l3.review.ko');
  for (const bad of ['//evil.example', 'https://evil.example', '/\\evil', 'javascript:alert(1)', undefined]) assert.equal(safeNext(bad), '/index.html');
});

test('every data route needs a reviewer session', async () => {
  const t = setup();
  await rejects(t.call({ path: '/api/gates' }), 401, 'login_required');
  await rejects(t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE } }), 401, 'login_required');
  await rejects(t.call({ path: `/files/${PRODUCTION}/${GATE}/clips/s0001.wav` }), 401, 'login_required');
  await rejects(t.call({ path: '/api/gates', cookie: t.session('stranger@example.com') }), 401, 'login_required');
  await rejects(t.call({ path: '/api/gates', cookie: t.session('me@example.com', t.clock.now - 1) }), 401, 'login_required');
  const index = await t.call({ path: '/api/gates', cookie: t.session() });
  assert.equal(index.json.production, PRODUCTION);
  assert.deepEqual(index.json.sync, { host: 'firebase', lastSyncAt: '2026-11-29T03:00:00Z' });
  assert.deepEqual(index.json.viewer, { login: 'me@example.com', name: 'Me', source: 'google' }, 'the overview says who is signed in');
});

test('Google sign-in: state, nonce, verified email, allowlist', async () => {
  const t = setup();
  const start = await t.call({ path: '/auth/login', query: { next: '/english.html?gate=l1.english-review' } });
  assert.equal(start.status, 302);
  const url = new URL(start.redirect);
  assert.equal(url.host, 'accounts.google.com');
  assert.equal(url.searchParams.get('redirect_uri'), `${ORIGIN}/auth/callback`);
  assert.equal(url.searchParams.get('login_hint'), 'me@example.com');
  const pending = start.cookie.split(';')[0];
  const state = url.searchParams.get('state'), nonce = url.searchParams.get('nonce');

  await rejects(t.call({ path: '/auth/callback', query: { state: 'other', code: 'c' }, cookie: pending }), 400, 'login_expired');
  t.identities.set('wrong-nonce', { email: 'me@example.com', emailVerified: true, nonce: 'x' });
  await rejects(t.call({ path: '/auth/callback', query: { state, code: 'wrong-nonce' }, cookie: pending }), 403, 'login_refused');
  t.identities.set('unverified', { email: 'me@example.com', emailVerified: false, nonce });
  await rejects(t.call({ path: '/auth/callback', query: { state, code: 'unverified' }, cookie: pending }), 403, 'login_refused');
  t.identities.set('stranger', { email: 'stranger@example.com', emailVerified: true, nonce });
  await rejects(t.call({ path: '/auth/callback', query: { state, code: 'stranger' }, cookie: pending }), 403, 'not_a_reviewer');

  t.identities.set('good', { email: 'ME@example.com', emailVerified: true, nonce, name: 'Jony' });
  const done = await t.call({ path: '/auth/callback', query: { state, code: 'good' }, cookie: pending });
  assert.equal(done.redirect, '/english.html?gate=l1.english-review');
  assert.match(done.cookie, /HttpOnly; Secure; SameSite=Lax; Max-Age=1209600$/);
  const gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: done.cookie.split(';')[0] });
  assert.deepEqual(gate.json.viewer, { login: 'me@example.com', name: 'Jony', source: 'google' });

  t.clock.now += 11 * 60000;                                  // the pending sign-in cookie lasts 10 minutes
  await rejects(t.call({ path: '/auth/callback', query: { state, code: 'good' }, cookie: pending }), 400, 'login_expired');
});

test('the login cookie cannot stand in for a session', async () => {
  const t = setup();
  const start = await t.call({ path: '/auth/login' });
  await rejects(t.call({ path: '/api/gates', cookie: start.cookie.split(';')[0] }), 401);
});

test('gate: the mirror, its data, and media only as listed signed URLs', async () => {
  const t = setup();
  const gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(gate.json.state, 'open');
  assert.equal(gate.json.assetsBase, `files/${PRODUCTION}/${GATE}/`);
  assert.deepEqual(gate.json.data, { rows: [{ id: 's0001' }] });
  assert.equal(gate.json.labels.humanApproval, false);
  const media = await t.call({ path: `/files/${PRODUCTION}/${GATE}/clips/s0001.wav`, cookie: t.session() });
  assert.equal(media.status, 302);
  assert.match(media.redirect, /^https:\/\/storage\.googleapis\.com\//);
  await rejects(t.call({ path: `/files/${PRODUCTION}/${GATE}/../secret.wav`, cookie: t.session() }), 404, 'unknown_asset');
  await rejects(t.call({ path: `/files/${PRODUCTION}/${GATE}/other.wav`, cookie: t.session() }), 404, 'unknown_asset');
  await rejects(t.call({ path: '/api/gate', query: { production: '../x', gate: GATE }, cookie: t.session() }), 404);
});

test('decision: queued once, idempotent, shown as submitted', async () => {
  const t = setup();
  const first = await post(t, decision());
  assert.equal(first.status, 202);
  assert.equal(first.json.outcome, 'queued');
  const again = await post(t, decision());
  assert.equal(again.json.decisionId, first.json.decisionId);
  assert.equal(t.docs.decisions.size, 1);
  const stored = [...t.docs.decisions.values()][0];
  assert.equal(stored.state, 'queued');
  assert.deepEqual(stored.reviewer, { login: 'me@example.com', name: 'Me', source: 'google' });
  await rejects(post(t, decision({ idempotencyKey: 'key-0000000000000002' })), 409, 'not_open');
  const gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(gate.json.state, 'submitted');
  assert.equal(gate.json.lastDecision.outcome, 'queued');
});

test('decision: refusals the Mac recorded are shown, and a fresh revision starts clean', async () => {
  const t = setup();
  await post(t, decision());
  const stored = [...t.docs.decisions.values()][0];
  stored.state = 'refused';
  stored.refusal = { code: 'stale', message: '页面展示的版本已经过期' };
  let gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(gate.json.lastDecision.outcome, 'rejected_stale');
  t.docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate('open', 2));
  gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(gate.json.state, 'open');
  assert.equal(gate.json.lastDecision, null);
});

test('decision: the Mac\'s effective result is never hidden by a refused late decision', async () => {
  const t = setup();
  const applied = { decisionId: 'd-20261129T040500-abcdef12', verdict: 'approved', submittedAt: '2026-11-29T04:05:00+00:00',
    reviewer: 'A', outcome: 'applied', message: null, receiptSha256: 'c'.repeat(64), nextStage: 'l2' };
  t.docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate('applied', 1, applied));
  t.docs.decisions.set('c-late', { gateKey: gateKey(PRODUCTION, GATE), decisionId: 'c-late', revision: 1, state: 'refused',
    receivedAt: '2026-11-29T04:05:30Z', reviewer: { login: 'b@example.com', name: 'B', source: 'google' },
    decision: decision({ idempotencyKey: 'key-0000000000000009' }), refusal: { code: 'not_open', message: '这个审核任务现在不能提交' } });
  const gate = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(gate.json.state, 'applied');
  assert.deepEqual(gate.json.lastDecision, applied);
  // With nothing recorded by the Mac for this revision, the refusal is shown with its reason, not as "void".
  t.docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate('open', 1));
  const open = await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session() });
  assert.equal(open.json.lastDecision.outcome, 'failed');
  assert.equal(open.json.lastDecision.code, 'not_open');
  assert.equal(open.json.lastDecision.message, '这个审核任务现在不能提交');
});

test('decision: recorded for the account the page showed, or not at all', async () => {
  const t = setup();
  const shown = decision({ client: { submittedAt: '2026-11-29T04:00:00Z', userAgent: 'test', viewer: { login: 'Me@Example.com', source: 'google' } } });
  const ok = await post(t, shown);
  assert.equal(ok.status, 202);
  t.docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate('open', 2));
  const other = decision({ revision: 2, idempotencyKey: 'key-0000000000000003',
    client: { submittedAt: '2026-11-29T04:00:00Z', userAgent: 'test', viewer: { login: 'someone@else.com', source: 'google' } } });
  await rejects(post(t, other), 409, 'reviewer_changed');
  assert.equal(t.docs.decisions.size, 1);
});

test('decision: the same checks as the Mac before anything is stored', async () => {
  const t = setup();
  await rejects(post(t, decision({ revision: 2 })), 409, 'stale');
  await rejects(post(t, decision({ bindings: { ...BINDINGS, anchorsSha256: 'f'.repeat(64) } })), 409, 'stale');
  await rejects(post(t, decision({ checks: { a: false } })), 400, 'invalid_decision');
  await rejects(post(t, decision({ verdict: 'maybe' })), 400);
  await rejects(post(t, decision({ idempotencyKey: 'short' })), 400);
  await rejects(post(t, decision({ kind: 'track' })), 400);
  await rejects(post(t, decision(), { origin: 'https://evil.example' }), 403, 'forbidden_origin');
  await rejects(post(t, decision(), { contentType: 'text/plain' }), 415);
  await rejects(post(t, decision(), { cookie: undefined }), 401);
  t.docs.gates.set(gateKey(PRODUCTION, GATE), mirrorGate('applied'));
  await rejects(post(t, decision()), 409, 'not_open');
  assert.equal(t.docs.decisions.size, 0);
});

test('unknown routes are 404', async () => {
  const t = setup();
  await rejects(t.call({ path: '/api/other', cookie: t.session() }), 404, 'not_found');
  await rejects(t.call({ method: 'DELETE', path: '/api/decisions', cookie: t.session() }), 404);
});
