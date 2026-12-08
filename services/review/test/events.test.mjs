// Review events on the hosted site: stored as they arrive, shown to everyone on the step at once,
// and replaced by the production Mac's record when it has taken them in. The function computes no
// keys and no state; the page client used here is the one the pages ship (apps/review-web/events.mjs).
import test from 'node:test';
import assert from 'node:assert/strict';
import { createService, signToken, gateKey, actorFor, eventProblem, ApiError, EVENT_PAGE } from '../core.mjs';
import { eventOrder } from '../firestore-store.mjs';
import { createReview } from '../../../apps/review-web/events.mjs';

const ORIGIN = 'https://review.example.web.app';
const KEY = 'k'.repeat(48);
const PRODUCTION = '20261206-sample';
const GATE = 'l1.english-review';
const STEP = gateKey(PRODUCTION, GATE);
const ROW = { id: 'u0001', english: 'The city had twelve gates.', textKey: 'a'.repeat(64), audioKey: 'b'.repeat(64), wordCount: 5 };

function mirror({ events = true, reviewers = { open: true, byLogin: {} }, state = 'open' } = {}) {
  const gate = { schemaVersion: 'sermon-review-gate-v1', gateId: GATE, kind: 'english', production: PRODUCTION, locale: null, title: '英文表批准',
    state, revision: 1, openedAt: '2026-12-06T03:00:00+00:00', bindings: { sourceMediaSha256: 'c'.repeat(64) },
    labels: { machineGenerated: true, humanApproval: false }, episode: {} };
  if (events) gate.events = { enabled: true, foldVersion: 1, policy: {}, viewer: null, names: {} };
  return { gateJson: JSON.stringify(gate), lastDecisionJson: null, dataSha256: 'd'.repeat(64), assets: {},
    ...(events ? { reviewersJson: JSON.stringify(reviewers) } : {}) };
}

function setup(options) {
  const docs = { gates: new Map([[STEP, mirror(options)]]), events: new Map(), decisions: new Map() };
  const store = {
    async getGate(key) { return docs.gates.get(key) || null; },
    async listDecisions(key) { return [...docs.decisions.values()].filter((d) => d.gateKey === key); },
    async readData() { return { rows: [ROW] }; },
    async createEvents(list) {
      let made = 0;
      for (const [id, value] of list) if (!docs.events.has(id)) { docs.events.set(id, structuredClone(value)); made += 1; }
      return made;
    },
    async listQueuedEvents(key, limit) { return [...docs.events.values()].filter((d) => d.queue === key).slice(0, limit).map((d) => structuredClone(d)); },
    async listEventsAfter(key, seq, limit) {
      return [...docs.events.values()].filter((d) => typeof d.order === 'string' && d.order > eventOrder(key, seq) && d.order < `${key}#~`)
        .sort((a, b) => a.order.localeCompare(b.order)).slice(0, limit).map((d) => structuredClone(d));
    },
  };
  const service = createService({ store, now: () => Date.UTC(2026, 11, 6, 5), secrets: { sessionKey: () => KEY }, verifyGoogleCode: async () => null,
    config: { origin: ORIGIN, oauthClientId: 'id.apps.googleusercontent.com', reviewers: ['ann@example.com', 'ben@example.com'] } });
  const session = (name) => `__session=${signToken(KEY, { t: 'session', email: `${name}@example.com`, name: name[0].toUpperCase() + name.slice(1), exp: Date.UTC(2026, 11, 7) })}`;
  const call = (request) => service({ method: 'GET', query: {}, ...request });
  const post = (name, events, extra = {}) => {
    const body = { production: PRODUCTION, gate: GATE, events };
    return call({ method: 'POST', path: '/api/events', origin: ORIGIN, contentType: 'application/json', rawBytes: JSON.stringify(body).length, body, cookie: session(name), ...extra });
  };
  const read = (name, cursor) => call({ path: '/api/events', query: { production: PRODUCTION, gate: GATE, ...(cursor === undefined ? {} : { cursor }) }, cookie: session(name) });
  // What the Mac's sync does: every queued event gets its record and its place in the Mac's order.
  let seq = [...docs.events.values()].filter((d) => d.seq).length;
  const macRecords = (change = (record) => record) => {
    for (const doc of docs.events.values()) {
      if (doc.state !== 'queued') continue;
      seq += 1;
      const login = doc.reviewer.login;
      Object.assign(doc, { state: 'recorded', queue: null, seq, order: eventOrder(STEP, seq), login,
        recordJson: JSON.stringify(change({ event: JSON.parse(doc.eventJson), actor: login, actorName: doc.reviewer.name, roles: ['review', 'approve'],
          receivedAt: doc.receivedAt, contentSha256: 'e'.repeat(64), ...(JSON.parse(doc.eventJson).act === 'propose' ? { resultKey: 'f'.repeat(64) } : {}) })) });
    }
  };
  // The page client, talking to the function as the browser would.
  const page = async (name) => {
    const cookie = session(name);
    const fetcher = async (url, init) => {
      const target = new URL(url, 'https://site/');
      try {
        const body = init.body ? JSON.parse(init.body) : undefined;
        const reply = await service({ method: init.method, path: target.pathname, query: Object.fromEntries(target.searchParams), cookie,
          origin: ORIGIN, contentType: init.headers['Content-Type'], body, rawBytes: init.body ? init.body.length : 0 });
        return { status: reply.status, ok: true, json: async () => reply.json };
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        return { status: error.status, ok: false, json: async () => ({ code: error.code, message: error.message }) };
      }
    };
    const gate = (await call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie })).json;
    return createReview(gate, { base: '/', fetcher, storage: memory() });
  };
  return { docs, call, post, read, session, macRecords, page };
}

function memory() {
  const map = new Map();
  return { getItem: (key) => (map.has(key) ? map.get(key) : null), setItem: (key, value) => { map.set(key, String(value)); }, removeItem: (key) => { map.delete(key); } };
}

let counter = 0;
function event(act = 'accept', fields = {}) {
  counter += 1;
  return { schemaVersion: 'sermon-review-event-v1', eventId: `ev-test-${String(counter).padStart(12, '0')}`, production: PRODUCTION, gateId: GATE,
    subject: { type: 'text', key: ROW.textKey }, act, client: { device: 'd1', at: '2026-12-06T05:00:00Z' }, ...(act === 'accept' ? { target: 'base' } : {}), ...fields };
}

async function rejects(promise, status, code) {
  await assert.rejects(promise, (error) => error instanceof ApiError && error.status === status && (!code || error.code === code));
}

test('events need a reviewer session, this site as origin, and a step that saves them', async () => {
  const t = setup();
  await rejects(t.post('ann', [event()], { cookie: undefined }), 401, 'login_required');
  await rejects(t.post('ann', [event()], { cookie: t.session('stranger') }), 401, 'login_required');
  await rejects(t.post('ann', [event()], { origin: 'https://evil.example' }), 403, 'forbidden_origin');
  await rejects(t.post('ann', [event()], { contentType: 'text/plain' }), 415);
  await rejects(t.call({ path: '/api/events', query: { production: PRODUCTION, gate: GATE } }), 401, 'login_required');
  await rejects(t.read('ann', 'abc'), 400, 'bad_cursor');
  await rejects(t.post('ann', []), 400, 'invalid_events');
  await rejects(t.post('ann', Array.from({ length: 201 }, () => event())), 400, 'invalid_events');
  await rejects(t.call({ path: '/api/events', query: { production: PRODUCTION, gate: 'l3.review.ko' }, cookie: t.session('ann') }), 404, 'unknown_gate');
  assert.equal(t.docs.events.size, 0);
  const off = setup({ events: false });
  await rejects(off.post('ann', [event()]), 409, 'events_disabled');
  await rejects(off.read('ann'), 409, 'events_disabled');
  assert.equal((await off.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: off.session('ann') })).json.events, undefined);
});

test('an event is stored once as it was sent, with who sent it; nothing about the step refuses it', async () => {
  const t = setup({ state: 'applied' });                      // even a step that is already applied keeps what a reviewer did
  const one = event('propose', { text: 'The city had 12 gates.' });
  const first = await t.post('ann', [one, { schemaVersion: 'sermon-review-event-v1', eventId: 'short' }, { ...event(), production: 'other' }]);
  assert.deepEqual(first.json.stored, [one.eventId]);
  assert.deepEqual(first.json.refused.map((item) => item.code), ['invalid_event', 'invalid_event']);
  assert.equal(first.json.added, 1);
  assert.equal(first.json.counted, true);
  assert.deepEqual(first.json.gate, { state: 'applied', revision: 1 });
  const again = await t.post('ann', [one]);
  assert.deepEqual([again.json.stored, again.json.added], [[one.eventId], 0]);
  const [[id, doc]] = [...t.docs.events];
  assert.match(id, new RegExp(`^${PRODUCTION}~${GATE}~${one.eventId}~c[0-9a-f]{16}$`));
  assert.deepEqual(JSON.parse(doc.eventJson), one);
  assert.deepEqual([doc.state, doc.queue, doc.gateKey], ['queued', STEP, STEP]);
  assert.deepEqual(doc.reviewer, { login: 'ann@example.com', name: 'Ann', source: 'google' });
  assert.ok(doc.expiresAt instanceof Date);
  // the same id with other content, or from someone else, is another document: the Mac sees both and keeps one
  await t.post('ben', [one]);
  await t.post('ann', [{ ...one, text: 'Something else.' }]);
  assert.equal(t.docs.events.size, 3);
  for (const field of ['humanApproval', 'approved', 'verdict']) assert.equal(JSON.stringify([...t.docs.events.values()]).includes(field), false);
});

test('the envelope check never looks at what only the Mac can judge', () => {
  assert.equal(eventProblem(event(), PRODUCTION, GATE), null);
  assert.equal(eventProblem({ ...event(), subject: { type: 'text', key: 'not-a-key-the-mac-knows' } }, PRODUCTION, GATE), null);
  assert.match(eventProblem({ ...event(), note: 'x'.repeat(20000) }, PRODUCTION, GATE), /too large/);
  assert.match(eventProblem({ ...event(), gateId: 'l3.review.ko' }, PRODUCTION, GATE), /another production or step/);
  assert.match(eventProblem('text', PRODUCTION, GATE), /JSON object/);
});

test('who a sign-in is comes from the list the Mac mirrors, and the list never reaches a page', async () => {
  const roster = { open: false, byLogin: { 'ann@example.com': { actor: 'r-ann', name: 'Ann A.', roles: ['review', 'approve', 'resolve'] } } };
  const t = setup({ reviewers: roster });
  const gate = async (name) => (await t.call({ path: '/api/gate', query: { production: PRODUCTION, gate: GATE }, cookie: t.session(name) })).json;
  assert.deepEqual((await gate('ann')).events.viewer, { actor: 'r-ann', name: 'Ann A.', roles: ['review', 'approve', 'resolve'] });
  assert.equal((await gate('ben')).events.viewer, null);
  assert.equal(JSON.stringify(await gate('ann')).includes('byLogin'), false);
  assert.equal((await t.post('ben', [event()])).json.counted, false);
  assert.equal((await t.post('ann', [event()])).json.counted, true);
  const { events } = (await t.read('ann')).json;
  assert.deepEqual(events.map((record) => [record.actor, record.provisional]), [[null, true], ['r-ann', true]]);
  assert.deepEqual(actorFor({ reviewersJson: JSON.stringify({ open: true, byLogin: {} }) }, 'Ben@Example.com'), { actor: 'ben@example.com', name: null, roles: ['review', 'approve'] });
  assert.equal(actorFor({ reviewersJson: 'not json' }, 'ben@example.com'), null);
  assert.equal(actorFor({}, 'ben@example.com'), null);
});

test('reading: the Mac\'s records in its order after the cursor, then what is still waiting, in pages', async () => {
  const t = setup();
  const first = event('propose', { text: 'The city had 12 gates.' }), second = event();
  await t.post('ann', [first]);
  let reply = (await t.read('ben')).json;
  assert.deepEqual([reply.cursor, reply.more, reply.foldVersion, reply.events.length], ['0', false, 1, 1]);
  assert.deepEqual([reply.events[0].provisional, reply.events[0].actor, reply.events[0].actorName, reply.events[0].contentSha256], [true, 'ann@example.com', 'Ann', null]);
  t.macRecords();
  await t.post('ben', [second]);
  reply = (await t.read('ben', '0')).json;
  assert.equal(reply.cursor, '1');
  assert.deepEqual(reply.events.map((record) => [record.event.eventId, Boolean(record.provisional), record.resultKey || null]),
    [[first.eventId, false, 'f'.repeat(64)], [second.eventId, true, null]]);
  reply = (await t.read('ben', '1')).json;
  assert.deepEqual(reply.events.map((record) => record.event.eventId), [second.eventId], 'a waiting event is listed on every read until the Mac has it');
  // a record stored before its sender was on the roster is resolved as the list is now
  t.macRecords((record) => ({ ...record, actor: null, actorName: null, roles: [] }));
  reply = (await t.read('ann', '1')).json;
  assert.deepEqual([reply.events[0].actor, reply.cursor], ['ben@example.com', '2']);
  // a long history comes in pages
  const big = setup();
  for (let n = 0; n < 3; n += 1) await big.post('ann', Array.from({ length: 200 }, () => event('listen', { subject: { type: 'audio', key: ROW.audioKey }, listen: { from: 0, to: 1, rate: 1, basis: 'clip' } })));
  big.macRecords();
  reply = (await big.read('ben')).json;
  assert.deepEqual([reply.events.length, reply.cursor, reply.more], [EVENT_PAGE, String(EVENT_PAGE), true]);
  reply = (await big.read('ben', reply.cursor)).json;
  assert.deepEqual([reply.events.length, reply.cursor, reply.more], [100, '600', false]);
});

test('a step shows as submitted to every page as soon as someone\'s decision waits for the Mac', async () => {
  const t = setup();
  t.docs.decisions.set('c-1', { decisionId: 'c-1', gateKey: STEP, revision: 1, state: 'queued', receivedAt: '2026-12-06T05:00:00.000Z',
    reviewer: { login: 'ben@example.com', name: 'Ben' }, decision: { verdict: 'approved' } });
  assert.deepEqual((await t.read('ann')).json.gate, { state: 'submitted', revision: 1 });
});

test('the page client on the hosted site: two reviewers see each other at once, then the Mac\'s records take over', async () => {
  const t = setup();
  const ann = await t.page('ann'), ben = await t.page('ben');
  assert.equal(ann.live, true);
  assert.equal(ann.me.actor, 'ann@example.com');
  const row = ann.table.rows[0];
  ann.propose(row, 'The city had 12 gates.');
  await ann.sync();
  assert.equal(ann.waiting(), 0);
  await ben.sync();
  let state = ben.state();
  assert.deepEqual(state.edits.replace, { u0001: 'The city had 12 gates.' });
  assert.equal(ben.records()[0].provisional, true);
  ben.act('text', row.key, 'accept', { target: ben.records()[0].event.eventId, seen: { rowId: row.id } });
  await ben.sync();
  await ann.sync();
  assert.deepEqual(ann.state().rows[0].text.endorsers, ['ann@example.com', 'ben@example.com']);
  t.macRecords();
  await ann.sync();
  await ben.sync();
  for (const who of [ann, ben]) {
    assert.deepEqual(who.records().map((record) => Boolean(record.provisional)), [false, false]);
    assert.deepEqual(who.state().rows[0].text.endorsers, ['ann@example.com', 'ben@example.com']);
    assert.equal(who.status.offline, false);
  }
  // an event the Mac refused is no longer listed as waiting: the page stops counting it
  ann.act('text', row.key, 'flag', { note: 'check this', seen: { rowId: row.id } });
  await ann.sync();
  await ben.sync();
  assert.equal(ben.records().length, 3);
  for (const doc of t.docs.events.values()) if (doc.state === 'queued') Object.assign(doc, { state: 'refused', queue: null });
  await ben.sync();
  assert.equal(ben.records().length, 2);
});
