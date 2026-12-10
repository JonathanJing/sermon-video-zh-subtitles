// The hosted review site's API: the same routes the Mac's review_gate_server.py serves
// (GET api/gates, GET api/gate, GET files/..., POST api/decisions, POST and GET api/events),
// plus Google sign-in.
//
// Nothing here approves anything. The Mac mirrors its gates into Firestore; a decision posted
// here is stored as `queued` and the Mac's sync (tools/ops/review_cloud_sync.py) hands it to
// the same local store and driver as a decision posted over Tailscale, which check the hashes
// against the files again before any receipt is written.
//
// Review events are stored here as they arrive, so reviewers on the hosted site see each other at
// once and nothing is lost while the Mac is away. The function computes no keys and no state: the
// Mac's sync takes each stored event into its own log, where it gets its reviewer, its keys and its
// place in the order, and writes that record back. Until then a page sees the event as provisional.
import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';

export const PRODUCTION = /^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$/;
export const GATE_ID = /^l[0-9]\.[A-Za-z0-9.-]{1,60}$/;
export const VERDICTS = ['approved', 'changes_requested'];
export const MAX_NOTE = 4000;
export const MAX_BODY = 2 * 1024 * 1024;
export const SESSION_DAYS = 14;
export const MAX_EVENTS = 200;
export const MAX_EVENT_BYTES = 16 * 1024;
export const EVENT_PAGE = 500;
const EVENT_ID = /^[A-Za-z0-9][A-Za-z0-9-]{15,63}$/;
const LOGIN_MINUTES = 10;
const ACTIVE = ['queued', 'claimed', 'recorded'];
const CLOUD_DECISION_ID = /^c-[0-9a-f]{24}$/;
const LOCAL_DECISION_ID = /^d-[0-9]{8}T[0-9]{6}-[0-9a-f]{8,24}$/;

export class ApiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

const fail = (status, code, message) => { throw new ApiError(status, code, message); };
export const gateKey = (production, gateId) => `${production}~${gateId}`;
const b64 = (value) => Buffer.from(value).toString('base64url');

// ---- session cookie: payload.signature, HMAC-SHA256 with the session key from Secret Manager
export function signToken(key, payload) {
  const body = b64(JSON.stringify(payload));
  return `${body}.${createHmac('sha256', key).update(body).digest('base64url')}`;
}

export function verifyToken(key, token, now) {
  if (typeof token !== 'string' || token.length > 4096) return null;
  const [body, signature, extra] = token.split('.');
  if (!body || !signature || extra !== undefined) return null;
  const expected = Buffer.from(createHmac('sha256', key).update(body).digest('base64url'));
  const given = Buffer.from(signature);
  if (given.length !== expected.length || !timingSafeEqual(given, expected)) return null;
  try {
    const payload = JSON.parse(Buffer.from(body, 'base64url').toString('utf8'));
    return payload && typeof payload.exp === 'number' && payload.exp > now ? payload : null;
  } catch { return null; }
}

export function readCookie(header, name = '__session') {
  for (const part of String(header || '').split(';')) {
    const [key, ...rest] = part.trim().split('=');
    if (key === name) return rest.join('=');
  }
  return null;
}

function cookie(value, maxAgeSeconds) {
  return `__session=${value}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${maxAgeSeconds}`;
}

// Only a same-site path may follow sign-in: no scheme, no host, no protocol-relative "//".
export function safeNext(next) {
  return typeof next === 'string' && /^\/(?![/\\])[A-Za-z0-9._~\-/?=&%]*$/.test(next) && next.length <= 512 ? next : '/index.html';
}

// ---- the decision itself: the same rules as review_gates.validate_decision
function sameBindings(a, b) {
  const left = Object.entries(a || {}).sort(), right = Object.entries(b || {}).sort();
  return JSON.stringify(left) === JSON.stringify(right);
}

export function validateDecision(gate, decision) {
  const bad = (message, status = 400, code = 'invalid_decision') => fail(status, code, message);
  if (!decision || typeof decision !== 'object' || Array.isArray(decision)) bad('决定必须是一个 JSON 对象');
  if (decision.schemaVersion !== 'sermon-review-decision-v1') bad('不认识的决定版本');
  for (const name of ['gateId', 'kind', 'production', 'locale']) {
    if ((decision[name] ?? null) !== (gate[name] ?? null)) bad(`决定里的 ${name} 与这个审核任务不符`);
  }
  if (!VERDICTS.includes(decision.verdict)) bad('结论只能是批准或要求修改');
  const checks = decision.checks;
  if (!checks || typeof checks !== 'object' || Array.isArray(checks) || Object.values(checks).some((v) => typeof v !== 'boolean')) bad('确认项必须是布尔值');
  if (decision.verdict === 'approved' && !Object.values(checks).every(Boolean)) bad('还有确认项没有勾，不能批准');
  if (!decision.payload || typeof decision.payload !== 'object' || Array.isArray(decision.payload)) bad('决定缺少内容');
  if (typeof decision.note !== 'string' || decision.note.length > MAX_NOTE) bad('备注太长或格式不对');
  const key = decision.idempotencyKey;
  if (typeof key !== 'string' || key.length < 16 || key.length > 64) bad('缺少幂等键');
  const client = decision.client;
  if (!client || typeof client.submittedAt !== 'string' || typeof client.userAgent !== 'string') bad('缺少提交设备信息');
  if (gate.state !== 'open') bad('这个审核任务现在不能提交', 409, 'not_open');
  if (decision.revision !== gate.revision || !sameBindings(decision.bindings, gate.bindings)) bad('页面展示的版本已经过期，请刷新后重新审', 409, 'stale');
}

// ---- review events
// Who a signed-in reviewer is on a step, from the list the Mac mirrors next to the step. With no
// roster on the Mac every whitelisted sign-in is its own reviewer who may review and approve.
export function actorFor(mirror, login) {
  let reviewers = null;
  try { reviewers = JSON.parse(mirror.reviewersJson || 'null'); } catch { reviewers = null; }
  const key = String(login || '').toLowerCase();
  if (!reviewers || !key) return null;
  const known = (reviewers.byLogin || {})[key];
  if (known) return { actor: known.actor, name: known.name, roles: known.roles || [] };
  return reviewers.open ? { actor: key, name: null, roles: ['review', 'approve'] } : null;
}

// The envelope only: enough to store the event under the right step. The Mac checks the whole
// shape when it takes the event in, and an event it refuses never counts anywhere.
export function eventProblem(event, production, gateId) {
  if (!event || typeof event !== 'object' || Array.isArray(event)) return 'an event is a JSON object';
  if (event.schemaVersion !== 'sermon-review-event-v1') return 'unknown event version';
  if (typeof event.eventId !== 'string' || !EVENT_ID.test(event.eventId)) return 'eventId must be 16 to 64 letters, digits or hyphens';
  if (event.production !== production || event.gateId !== gateId) return 'the event names another production or step';
  const subject = event.subject;
  if (!subject || typeof subject !== 'object' || typeof subject.type !== 'string' || typeof subject.key !== 'string') return 'subject needs a type and a key';
  if (typeof event.act !== 'string') return 'an event says what was done';
  if (Buffer.byteLength(JSON.stringify(event)) > MAX_EVENT_BYTES) return 'the event is too large';
  return null;
}

export function eventDocId(production, gateId, event, login) {
  const digest = createHash('sha256').update(JSON.stringify([event, String(login || '').toLowerCase()])).digest('hex').slice(0, 16);
  return `${production}~${gateId}~${event.eventId}~c${digest}`;
}

// ---- the reviewer and the receipt of a decision the cloud stored
function sameReviewer(a, b) {
  return typeof a?.login === 'string' && a.login.toLowerCase() === b.login.toLowerCase() && a.source === b.source;
}

function checkExpectedReviewer(decision, viewer) {
  const expected = decision.client?.viewer;
  if (typeof expected?.login !== 'string' || !expected.login || typeof expected.source !== 'string' || !expected.source) {
    fail(409, 'reviewer_required', '请重新打开审核页，核对当前审核人');
  }
  if (!sameReviewer(expected, viewer)) fail(409, 'reviewer_changed', '登录账号已变化，请用当前账号重新打开审核页');
}

function decisionContent(decision) {
  const { submittedAt, userAgent, viewer, ...evidence } = decision.client;
  return { ...decision, client: evidence };
}

function cloudReceipt(record, local = null) {
  const base = {
    schemaVersion: 'sermon-review-decision-status-v1',
    decisionId: record.decisionId, revision: record.revision, verdict: record.decision.verdict,
    submittedAt: record.receivedAt, reviewer: record.reviewer.name || record.reviewer.login,
  };
  if (local && local.decisionId === record.localDecisionId && (local.revision ?? record.revision) === record.revision
      && local.verdict === base.verdict && local.reviewer === base.reviewer) {
    return { ...local, ...base };
  }
  const refused = record.state === 'refused';
  return {
    ...base, outcome: refused ? (['stale', 'not_open'].includes(record.refusal?.code) ? 'rejected_stale' : 'failed') : 'queued',
    message: refused ? (record.refusal?.message || '生产机没有接受这个决定') : '已存到云端，等生产机领取并核对哈希',
    receiptSha256: null, nextStage: null,
  };
}

function mirroredReceipt(mirror) {
  if (!mirror?.lastDecisionJson) return null;
  const gate = JSON.parse(mirror.gateJson);
  return { schemaVersion: 'sermon-review-decision-status-v1', revision: gate.revision,
    ...JSON.parse(mirror.lastDecisionJson) };
}

export function presentGate(mirror, decisions, viewer, production, gateId) {
  const gate = JSON.parse(mirror.gateJson);
  const current = decisions.filter((decision) => decision.revision === gate.revision);
  const active = current.find((decision) => decision.decisionId === mirror.activeDecision?.decisionId && ACTIVE.includes(decision.state))
    || current.find((decision) => ACTIVE.includes(decision.state));
  const refused = current.filter((decision) => decision.state === 'refused')
    .sort((a, b) => a.receivedAt.localeCompare(b.receivedAt)).at(-1);
  // The production machine alone publishes the effective result for this revision.
  const receipt = mirroredReceipt(mirror) || (active || refused ? cloudReceipt(active || refused) : null);
  let lastDecision = null;
  if (receipt) {
    const { schemaVersion, revision, retryable, ...summary } = receipt;
    lastDecision = summary;
  }
  if (gate.events && gate.events.enabled) gate.events = { ...gate.events, viewer: actorFor(mirror, viewer && viewer.login) };
  const state = active && gate.state === 'open' ? 'submitted' : gate.state;
  return {
    ...gate, state, viewer,
    assetsBase: `files/${encodeURIComponent(production)}/${encodeURIComponent(gateId)}/`,
    lastDecision,
  };
}

export function createService({ store, config, secrets, verifyGoogleCode, now = () => Date.now(), random = (n) => randomBytes(n) }) {
  const origin = config.origin;
  const reviewers = new Set((config.reviewers || []).map((email) => email.toLowerCase()));
  if (!/^https:\/\/[^/]+$/.test(origin || '')) throw new Error('HTTPS origin required');
  if (reviewers.size === 0) throw new Error('at least one reviewer email required');
  const redirectUri = `${origin}/auth/callback`;

  function viewerFrom(request) {
    const session = verifyToken(secrets.sessionKey(), readCookie(request.cookie), now());
    if (!session || session.t !== 'session' || !reviewers.has(String(session.email).toLowerCase())) return null;
    return { login: session.email.toLowerCase(), name: session.name || session.email, source: 'google' };
  }

  function requireViewer(request) {
    const viewer = viewerFrom(request);
    if (!viewer) fail(401, 'login_required', '请先用 Google 账号登录');
    return viewer;
  }

  async function login(request) {
    const state = random(18).toString('base64url');
    const nonce = random(18).toString('base64url');
    const pending = signToken(secrets.sessionKey(), { t: 'login', state, nonce, next: safeNext(request.query.next), exp: now() + LOGIN_MINUTES * 60000 });
    const query = new URLSearchParams({ client_id: config.oauthClientId, redirect_uri: redirectUri, response_type: 'code',
      scope: 'openid email profile', state, nonce, prompt: 'select_account' });
    if (reviewers.size === 1) query.set('login_hint', [...reviewers][0]);
    return { status: 302, redirect: `https://accounts.google.com/o/oauth2/v2/auth?${query}`, cookie: cookie(pending, LOGIN_MINUTES * 60) };
  }

  async function callback(request) {
    const pending = verifyToken(secrets.sessionKey(), readCookie(request.cookie), now());
    if (!pending || pending.t !== 'login' || typeof request.query.state !== 'string' || request.query.state !== pending.state) {
      fail(400, 'login_expired', '登录已过期，请重新打开审核页');
    }
    if (typeof request.query.code !== 'string' || !request.query.code) fail(400, 'login_cancelled', '没有完成 Google 登录');
    const identity = await verifyGoogleCode(request.query.code, redirectUri);
    if (!identity || identity.nonce !== pending.nonce || identity.emailVerified !== true) fail(403, 'login_refused', 'Google 没有确认这个邮箱');
    const email = String(identity.email || '').toLowerCase();
    if (!reviewers.has(email)) fail(403, 'not_a_reviewer', '这个 Google 账号不能查看审核页');
    const session = signToken(secrets.sessionKey(), { t: 'session', email, name: identity.name || email, exp: now() + SESSION_DAYS * 86400000 });
    return { status: 302, redirect: pending.next, cookie: cookie(session, SESSION_DAYS * 86400) };
  }

  async function index(request) {
    const viewer = requireViewer(request);
    const production = request.query.production || await store.latestProduction();
    if (!production) fail(404, 'no_production', '还没有生产');
    if (!PRODUCTION.test(production)) fail(404, 'unknown_production', '没有这个生产');
    const doc = await store.getProduction(production);
    if (!doc) fail(404, 'unknown_production', '没有这个生产');
    return { status: 200, json: { ...JSON.parse(doc.indexJson), sync: { host: 'firebase', lastSyncAt: doc.syncedAt || null }, viewer } };
  }

  function reviewKey(production, gateId) {
    if (typeof production !== 'string' || !PRODUCTION.test(production)) fail(404, 'unknown_production', '没有这个生产');
    if (typeof gateId !== 'string' || !GATE_ID.test(gateId)) fail(404, 'unknown_gate', '没有这个审核任务');
    return gateKey(production, gateId);
  }

  async function loadMirror(production, gateId) {
    const mirror = await store.getGate(reviewKey(production, gateId));
    if (!mirror) fail(404, 'unknown_gate', '没有这个审核任务');
    return mirror;
  }

  async function localReceipt(key, decisionId) {
    if (typeof decisionId !== 'string' || !LOCAL_DECISION_ID.test(decisionId)) return null;
    const receipt = await store.getReceipt(key, decisionId);
    if (receipt) return receipt;
    // During rollout the old synchronizer still publishes the current local receipt.
    const fallback = mirroredReceipt(await store.getGate(key));
    return fallback?.decisionId === decisionId ? fallback : null;
  }

  async function decisionById(request) {
    requireViewer(request);
    const { production, gate: gateId, decisionId } = request.query;
    const key = reviewKey(production, gateId);
    if (typeof decisionId === 'string' && CLOUD_DECISION_ID.test(decisionId)) {
      const record = await store.getDecision(decisionId);
      if (record?.gateKey === key) {
        return { status: 200, json: cloudReceipt(record, await localReceipt(key, record.localDecisionId)) };
      }
    } else {
      const receipt = await localReceipt(key, decisionId);
      if (receipt) return { status: 200, json: receipt };
    }
    return fail(404, 'unknown_decision', '没有这个决定');
  }

  async function gate(request) {
    const viewer = requireViewer(request);
    const { production, gate: gateId } = request.query;
    const mirror = await loadMirror(production, gateId);
    const decisions = await store.listDecisions(gateKey(production, gateId));
    const presented = presentGate(mirror, decisions, viewer, production, gateId);
    if (request.query.statusOnly === '1') presented.schemaVersion = 'sermon-review-gate-status-v1';
    else presented.data = await store.readData(mirror.dataSha256);
    return { status: 200, json: presented };
  }

  async function file(request) {
    requireViewer(request);
    const parts = request.path.split('/');                  // "", "files", production, gate, ...path
    if (parts.length < 5) fail(404, 'unknown_asset', '没有这个文件');
    const production = decodeURIComponent(parts[2]), gateId = decodeURIComponent(parts[3]);
    const relative = parts.slice(4).map(decodeURIComponent).join('/');
    const mirror = await loadMirror(production, gateId);
    const asset = (mirror.assets || {})[relative];
    if (!asset) fail(404, 'unknown_asset', '没有这个文件');
    return { status: 302, redirect: await store.signedUrl(asset.object, asset.contentType) };
  }

  function requireJsonPost(request) {
    const viewer = requireViewer(request);
    if (request.origin !== origin) fail(403, 'forbidden_origin', '不接受来自其他网站的提交');
    if ((request.contentType || '').split(';')[0].trim().toLowerCase() !== 'application/json') fail(415, 'unsupported_type', '只接受 JSON');
    if (!(request.rawBytes > 0 && request.rawBytes <= MAX_BODY)) fail(413, 'too_large', '提交内容为空或太大');
    return viewer;
  }

  async function eventGate(production, gateId) {
    const mirror = await loadMirror(production, gateId);
    const gate = JSON.parse(mirror.gateJson);
    if (!gate.events || !gate.events.enabled) fail(409, 'events_disabled', '这一步没有启用逐步保存');
    return { mirror, gate };
  }

  // Store what can be stored. A step that is submitted, a new version or a sentence that has since
  // changed are not reasons to refuse: the event is a fact, and the Mac decides what it counts for.
  async function postEvents(request) {
    const viewer = requireJsonPost(request);
    const body = request.body && typeof request.body === 'object' && !Array.isArray(request.body) ? request.body : {};
    const { production, gate: gateId, events } = body;
    const { mirror, gate } = await eventGate(production, gateId);
    if (!Array.isArray(events) || events.length < 1 || events.length > MAX_EVENTS) fail(400, 'invalid_events', 'events 必须是 1 到 200 条事件');
    const key = gateKey(production, gateId);
    const receivedAt = new Date(now()).toISOString();
    const stored = [], refused = [], docs = [];
    for (const event of events) {
      const problem = eventProblem(event, production, gateId);
      if (problem) { refused.push({ eventId: event && typeof event.eventId === 'string' ? event.eventId : null, code: 'invalid_event', message: problem }); continue; }
      stored.push(event.eventId);
      docs.push([eventDocId(production, gateId, event, viewer.login), {
        schemaVersion: 'sermon-review-cloud-event-v1', gateKey: key, production, gateId, eventId: event.eventId, state: 'queued', queue: key,
        eventJson: JSON.stringify(event), reviewer: viewer, receivedAt, expiresAt: new Date(now() + 60 * 86400000),
      }]);
    }
    const added = docs.length ? await store.createEvents(docs) : 0;   // create only: the same event sent again changes nothing
    return { status: 200, json: { stored, refused, added, foldVersion: gate.events.foldVersion, counted: actorFor(mirror, viewer.login) !== null,
      gate: { state: gate.state, revision: gate.revision } } };
  }

  // Everyone's events on a step: first the ones the Mac has taken in, in the Mac's order after the
  // cursor, then the ones still waiting for the Mac, marked provisional.
  async function getEvents(request) {
    const viewer = requireViewer(request);
    const { production, gate: gateId } = request.query;
    const { mirror, gate } = await eventGate(production, gateId);
    const text = request.query.cursor === undefined || request.query.cursor === '' ? '0' : request.query.cursor;
    if (typeof text !== 'string' || !/^[0-9]{1,9}$/.test(text)) fail(400, 'bad_cursor', 'cursor 不对');
    const key = gateKey(production, gateId);
    // Waiting ones are read first: an event the Mac records between the two reads is then in the second.
    const waiting = await store.listQueuedEvents(key, EVENT_PAGE);
    const recorded = await store.listEventsAfter(key, Number(text), EVENT_PAGE);
    const decisions = await store.listDecisions(key);
    let cursor = Number(text);
    const events = [];
    for (const doc of recorded) {
      const record = JSON.parse(doc.recordJson);
      if (record.actor == null) {                           // stored before the sender was on the roster: resolved as the roster is now
        const actor = actorFor(mirror, doc.login);
        if (actor) Object.assign(record, { actor: actor.actor, actorName: actor.name, roles: actor.roles });
      }
      events.push(record);
      cursor = Math.max(cursor, doc.seq);
    }
    for (const doc of waiting) {
      const actor = actorFor(mirror, doc.reviewer && doc.reviewer.login);
      events.push({ event: JSON.parse(doc.eventJson), actor: actor ? actor.actor : null, actorName: actor ? (actor.name || doc.reviewer.name || null) : null,
        roles: actor ? actor.roles : [], receivedAt: doc.receivedAt, contentSha256: null, provisional: true });
    }
    const presented = presentGate(mirror, decisions, viewer, production, gateId);
    return { status: 200, json: { events, cursor: String(cursor), more: recorded.length >= EVENT_PAGE, foldVersion: gate.events.foldVersion,
      gate: { state: presented.state, revision: gate.revision } } };
  }

  async function decide(request) {
    const viewer = requireJsonPost(request);
    const decision = request.body;
    if (!decision || typeof decision !== 'object' || Array.isArray(decision)) fail(400, 'invalid_decision', '决定必须是一个 JSON 对象');
    checkExpectedReviewer(decision, viewer);
    const key = reviewKey(decision.production, decision.gateId);
    if (typeof decision.idempotencyKey !== 'string' || decision.idempotencyKey.length < 16 || decision.idempotencyKey.length > 64) {
      fail(400, 'invalid_decision', '缺少幂等键');
    }
    const decisionId = `c-${createHash('sha256').update(`${key}\n${decision.idempotencyKey}`).digest('hex').slice(0, 24)}`;
    const record = await store.transaction(async (tx) => {
      const existing = await tx.getDecision(decisionId);
      if (existing) {
        if (!sameReviewer(existing.reviewer, viewer) || !isDeepStrictEqual(decisionContent(existing.decision), decisionContent(decision))) {
          fail(409, 'idempotency_conflict', '这个提交编号已绑定到另一份决定');
        }
        return existing;
      }
      const mirror = await tx.getGate(key);
      if (!mirror) fail(404, 'unknown_gate', '没有这个审核任务');
      const gateNow = JSON.parse(mirror.gateJson);
      validateDecision(gateNow, decision);
      const reserved = mirror.activeDecision?.revision === gateNow.revision
        ? await tx.getDecision(mirror.activeDecision.decisionId) : null;
      // Older open reservations predate the gate stamp. Account for them until the mirror advances.
      if ((reserved && ACTIVE.includes(reserved.state))
          || (await tx.listDecisions(key)).some((d) => d.revision === gateNow.revision && ACTIVE.includes(d.state))) {
        fail(409, 'not_open', '这一版已经有一个决定在等生产机处理');
      }
      const created = {
        schemaVersion: 'sermon-review-cloud-decision-v1', decisionId, gateKey: key, production: decision.production,
        gateId: decision.gateId, revision: gateNow.revision, state: 'queued', receivedAt: new Date(now()).toISOString(),
        reviewer: viewer, decision, expiresAt: new Date(now() + 90 * 86400000),
      };
      tx.createDecision(decisionId, created);
      // Two transactions for different IDs still contend on the same gate document.
      tx.claimGate(key, { revision: gateNow.revision, decisionId });
      return created;
    });
    return { status: 202, json: cloudReceipt(record, await localReceipt(key, record.localDecisionId)) };
  }

  return async function handle(request) {
    const { method, path } = request;
    if (method === 'GET' && path === '/auth/login') return login(request);
    if (method === 'GET' && path === '/auth/callback') return callback(request);
    if (method === 'GET' && path === '/auth/logout') return { status: 302, redirect: '/index.html', cookie: cookie('', 0) };
    if ((method === 'GET' || method === 'HEAD') && path === '/api/gates') return index(request);
    if ((method === 'GET' || method === 'HEAD') && path === '/api/gate') return gate(request);
    if ((method === 'GET' || method === 'HEAD') && path === '/api/decision') return decisionById(request);
    if ((method === 'GET' || method === 'HEAD') && path.startsWith('/files/')) return file(request);
    if (method === 'POST' && path === '/api/decisions') return decide(request);
    if (method === 'POST' && path === '/api/events') return postEvents(request);
    if ((method === 'GET' || method === 'HEAD') && path === '/api/events') return getEvents(request);
    return fail(404, 'not_found', '没有这个接口');
  };
}
