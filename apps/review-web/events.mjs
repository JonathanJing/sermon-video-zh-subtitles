// The page's side of review events. What a reviewer does becomes an event at once: it is kept on this
// device until the production Mac has it, and everyone's events are read back every few seconds, so
// two people on the same step see each other's work and nothing waits for one big submit.
//
// The shared state is never stored: it is computed from the events (fold.mjs, the same function the
// Mac runs). This module has no DOM in it, so tests run it under node against the real service.
//
// Two modes, one code path for the page:
//   live   the step saves events (gate.events.enabled): they are posted to api/events and read back.
//   local  a demo, or a step that still takes one decision: the events stay on this device and only
//          shape the decision this page sends.
import { FOLD_VERSION, fold } from "./fold.mjs";

const TEXT = ["accept", "propose", "flag"], CUT = ["remove", "join", "keep"];
const BATCH = 50;

// Which of a reviewer's earlier events a new one takes the place of.
export function slotOf(event) {
  if (TEXT.includes(event.act)) return "text";
  if (CUT.includes(event.act)) return "cut";
  if (event.act === "resolve") return `resolve:${event.dimension}`;
  // "I am done" and "I heard this version elsewhere" are two statements; one does not take the other's place.
  if (event.act === "declare" && event.declare === "heard_elsewhere") return "declare:heard_elsewhere";
  return event.act; // answer, declare, issue, listen
}

const TRACK_CHANGED = ["fixed", "rerendered", "unclear"];   // what the last request for changes did to a sentence

const FIELD_KINDS = ["decisions", "confirm"];               // steps made of a few answers

// `localFields`: the answers of such a step when the Mac gave no keys (a demo, or a step that still
// takes one decision): [{ id, key: "local:<id>", default, required }].
export function tableOf(gate, localFields = []) {
  const data = gate.data || {};
  if (FIELD_KINDS.includes(gate.kind)) return { kind: "fields", fields: data.fields || localFields };
  if (gate.kind === "track") {
    // Without keys (a demo, or a step that still takes one decision) the events stay on this device
    // and name things by number; nothing heard on an earlier version can then be carried over.
    return {
      kind: "track",
      track: { key: data.track.key || "local:track", seconds: data.track.seconds },
      rows: (data.rows || []).map(row => ({ id: row.id, key: row.textKey || `local:${row.id}`, dubKey: row.dubKey || `local-dub:${row.id}`,
        start: row.start, dur: row.dur, flagged: (row.flags || []).length > 0, changed: (row.flags || []).some(flag => TRACK_CHANGED.includes(flag)) })),
      earlier: data.earlier || [],
      previousMode: (data.previous && data.previous.listeningMode) || null,
    };
  }
  return {
    kind: gate.kind,
    rows: (data.rows || []).map(row => ({ id: row.id, key: row.textKey || `local:${row.id}`, text: row.english,
      wordCount: row.wordCount ?? null, lineage: row.lineage || null })),
    spans: ((data.scripture && data.scripture.spans) || []).map(span => ({ spanId: span.spanId, key: span.key || `local:${span.spanId}`,
      kind: span.kind, required: span.status === "pending", recutNeeded: Boolean(span.recutNeeded), recutUnitIds: span.recutUnitIds || [],
      recutMergeUnitIds: span.recutMergeUnitIds || [], unitIds: span.sourceUnitIds || [] })),
  };
}

// The Mac's canonical_text (review_events.py): NFC, no space before punctuation, single spaces.
export function sameText(a, b) {
  const tidy = text => String(text ?? "").normalize("NFC").replace(/\s+([,.;:!?])/g, "$1").replace(/\s+/g, " ").trim();
  return tidy(a) === tidy(b);
}

function randomId() {
  if (globalThis.crypto && globalThis.crypto.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

function memoryStorage() {
  const map = new Map();
  return { getItem: key => (map.has(key) ? map.get(key) : null), setItem: (key, value) => { map.set(key, String(value)); }, removeItem: key => { map.delete(key); } };
}

export function createReview(gate, options = {}) {
  const { demo = false, base = "", fetcher = globalThis.fetch && globalThis.fetch.bind(globalThis), onChange = () => {},
    onSignIn = () => {}, now = () => new Date().toISOString(), interval = 5000 } = options;
  let storage = options.storage, canStore = true;
  if (!storage) {
    try { storage = globalThis.localStorage; storage.setItem("sermon-review-probe", "1"); storage.removeItem("sermon-review-probe"); }
    catch { storage = memoryStorage(); canStore = false; } // private mode: say so, and keep working until the page closes
  }
  const settings = gate.events && gate.events.enabled ? gate.events : null;
  const live = Boolean(settings) && !demo;
  const me = live ? settings.viewer : { actor: "me", name: null, roles: ["review", "approve", "resolve"] };
  const table = tableOf(gate, options.fields);
  const scope = `${gate.production}:${gate.gateId}`;
  // Events are about content, not about a version, so the unsent ones survive a new version of the step.
  // Local ones name rows by number (there are no keys), so they belong to exactly the version they were made on.
  const storeKey = live ? `sermon-review-outbox:${scope}` : `sermon-review-local:${scope}:${gate.revision}:${JSON.stringify(gate.bindings || {})}`;

  let device = storage.getItem("sermon-review-device");
  if (!device) { device = `d-${randomId().replace(/-/g, "").slice(0, 12)}`; storage.setItem("sermon-review-device", device); }

  const known = new Map();      // eventId -> record as the Mac returned it
  const mine = new Map();       // eventId -> record made here; replaced by the Mac's copy once it comes back
  let outbox = [];              // live: events the Mac does not have yet. local: every event made here.
  let cursor = "0", timer = null, busy = null;
  const status = { state: gate.state, revision: gate.revision, outdated: false, offline: false, refused: [], lastSyncAt: null, counted: me !== null, canStore };

  const wrap = event => ({ event, actor: me ? me.actor : null, actorName: me ? me.name : null, roles: me ? me.roles : [], receivedAt: event.client.at, local: true });
  function readOutbox() {
    try { outbox = JSON.parse(storage.getItem(storeKey) || "[]"); } catch { outbox = []; }
    for (const event of outbox) if (!known.has(event.eventId)) mine.set(event.eventId, wrap(event));
  }
  function writeOutbox() {
    try { storage.setItem(storeKey, JSON.stringify(outbox)); } catch { status.canStore = false; }
  }
  readOutbox();

  const records = () => [...known.values(), ...[...mine.values()].filter(record => !known.has(record.event.eventId))];
  // `extra`: records that are not events yet (the stretch of audio being played right now), for display only.
  const state = (extra = []) => fold(table, extra.length ? [...records(), ...extra] : records(), settings ? settings.policy : null);

  // My events on one subject that still stand, by slot: what a new event of that slot replaces.
  // A position on a sentence follows its result onto the new sentence once an edit is applied (fold.mjs),
  // so for the text slot the fold says which of my events stand on this row: one of them may have been
  // made on the sentence this one replaced, and a new wording or a retraction has to take its place too.
  function standing(key, slot) {
    if (!me) return [];
    const all = records().filter(record => record.actor === me.actor);
    const replaced = new Set(all.flatMap(record => record.event.replaces || []));
    const live = all.filter(record => !replaced.has(record.event.eventId));
    if (slot === "text") {
      const row = (state().rows || []).find(row => row.key === key);
      if (row && row.text && row.text.stances) {
        const ids = new Set(row.text.stances.filter(stance => stance.actor === me.actor).map(stance => stance.eventId));
        return live.filter(record => ids.has(record.event.eventId)).map(record => record.event.eventId);
      }
    }
    return live.filter(record => record.event.subject.key === key && slotOf(record.event) === slot).map(record => record.event.eventId);
  }

  // Taking a position back also takes back "I am done": the review is open again for this person.
  function undeclareDone() {
    const done = standing("gate", "declare");
    if (done.length) push("gate", "gate", "retract", {}, done);
  }

  function push(type, key, act, fields = {}, replaces = []) {
    const event = { schemaVersion: "sermon-review-event-v1", eventId: `ev-${randomId()}`, production: gate.production, gateId: gate.gateId,
      subject: { type, key }, act, replaces, client: { device, at: now() }, seen: { revision: gate.revision, ...(fields.seen || {}) }, ...fields };
    if (fields.seen) event.seen = { revision: gate.revision, ...fields.seen };
    mine.set(event.eventId, wrap(event));
    outbox.push(event);
    return event.eventId;
  }

  // One action. A new position replaces my earlier one of the same kind on the same thing; saying
  // "I am done" is taken back first, because acting again means not done.
  function act(type, key, name, fields = {}) {
    const slot = slotOf({ act: name, dimension: fields.dimension, declare: fields.declare });
    if (name !== "listen" && name !== "declare") undeclareDone();
    const id = push(type, key, name, fields, name === "listen" ? [] : standing(key, slot));
    writeOutbox();
    onChange();
    if (live) flushSoon();
    return id;
  }

  function retract(type, key, slot) {
    const ids = standing(key, slot);
    if (!ids.length) return null;
    if (!slot.startsWith("declare")) undeclareDone();
    const id = push(type, key, "retract", {}, ids);
    writeOutbox();
    onChange();
    if (live) flushSoon();
    return id;
  }

  // Typing the sentence back as it stands takes the proposal back (design 3.2): it is neither a new
  // wording nor an endorsement of the original. Compared the way the Mac compares text.
  function propose(row, text) {
    if (sameText(text, row.text)) return retract("text", row.key, "text");
    return act("text", row.key, "propose", { text, seen: { rowId: row.id } });
  }

  let soon = null;
  function flushSoon() {
    if (soon) return;
    soon = setTimeout(() => { soon = null; sync(); }, 150); // a short pause batches a burst of taps into one request
  }

  async function request(method, url, body) {
    const response = await fetcher(base + url, { method, cache: "no-store", headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined });
    if (response.status === 401) { onSignIn(); throw new Error("sign-in"); }
    const reply = await response.json().catch(() => ({}));
    if (!response.ok) { const error = new Error(reply.message || `HTTP ${response.status}`); error.reply = reply; throw error; }
    return reply;
  }

  async function flush() {
    while (outbox.length) {
      const batch = outbox.slice(0, BATCH);
      const reply = await request("POST", "api/events", { production: gate.production, gate: gate.gateId, events: batch });
      const stored = new Set(reply.stored || []);
      const refused = new Map((reply.refused || []).map(item => [item.eventId, item]));
      for (const item of refused.values()) status.refused.push(item);
      // Read what another tab may have added, then drop what the Mac has or will never take.
      try { outbox = JSON.parse(storage.getItem(storeKey) || "[]"); } catch { /* keep ours */ }
      outbox = outbox.filter(event => !stored.has(event.eventId) && !refused.has(event.eventId));
      for (const id of refused.keys()) mine.delete(id);
      writeOutbox();
      status.counted = reply.counted !== false;
      if (reply.foldVersion !== FOLD_VERSION) status.outdated = true;
      if (reply.gate) Object.assign(status, { state: reply.gate.state, revision: reply.gate.revision });
    }
  }

  // The hosted site shows an event before the production Mac has taken it in: such a copy is
  // provisional (no keys yet, reviewer as the site knows them) and gives way to the Mac's record.
  async function pull() {
    for (let more = true; more;) {
      const reply = await request("GET", `api/events?production=${encodeURIComponent(gate.production)}&gate=${encodeURIComponent(gate.gateId)}&cursor=${encodeURIComponent(cursor)}`);
      const waiting = new Set();
      for (const record of reply.events || []) {
        const id = record.event.eventId, held = known.get(id);
        if (record.provisional) {
          waiting.add(id);
          if (!held) known.set(id, record);
        } else if (!held || held.provisional || (record.contentSha256 || "") < (held.contentSha256 || "")) {
          // two contents under one id: every machine keeps the same one (the smaller content hash)
          known.set(id, record);
        }
        mine.delete(id);
      }
      // A provisional copy the site no longer lists was recorded (its record is in this reply or an
      // earlier one) or refused by the Mac: either way the provisional copy no longer counts.
      for (const [id, record] of known) if (record.provisional && !waiting.has(id)) known.delete(id);
      cursor = reply.cursor;
      more = reply.more === true;
      if (reply.foldVersion !== FOLD_VERSION) status.outdated = true;
      if (reply.gate) Object.assign(status, { state: reply.gate.state, revision: reply.gate.revision });
    }
  }

  // Send what is waiting, then read what is new. One at a time; a failure leaves everything where it was.
  function sync() {
    if (!live) return Promise.resolve(status);
    if (busy) return busy;
    busy = (async () => {
      try {
        await flush();
        await pull();
        status.offline = false;
        status.lastSyncAt = now();
      } catch (error) {
        status.offline = true;
        status.error = String(error.message || error);
      } finally {
        busy = null;
        onChange();
      }
      return status;
    })();
    return busy;
  }

  function start() {
    if (!live || timer) return;
    sync();
    timer = setInterval(sync, interval);
    if (globalThis.addEventListener) {
      // Another tab on this device changed the waiting list: show the same thing here.
      globalThis.addEventListener("storage", event => { if (event.key === storeKey) { readOutbox(); onChange(); } });
      globalThis.addEventListener("online", sync);
    }
  }
  function stop() { if (timer) clearInterval(timer); timer = null; }
  function clearLocal() { if (!live) { outbox = []; mine.clear(); try { storage.removeItem(storeKey); } catch { /* nothing kept */ } } }

  return { live, me, table, status, state, records, act, retract, propose, standing, sync, start, stop, clearLocal, wrap,
    waiting: () => (live ? outbox.length : 0), foldVersion: FOLD_VERSION };
}
