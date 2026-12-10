import assert from "node:assert/strict";
import test from "node:test";
import { createService, signToken } from "../services/review/core.mjs";

class Storage {
  constructor(values = new Map()) { this.values = new Map(values); }
  get length() { return this.values.size; }
  key(index) { return [...this.values.keys()][index] ?? null; }
  getItem(key) { return this.values.get(key) ?? null; }
  setItem(key, value) { this.values.set(key, value); }
  removeItem(key) { this.values.delete(key); }
}

class Element {
  constructor(text = "") {
    this.textContent = text;
    this.children = [];
    this.listeners = new Map();
    this.dataset = {};
    this.classList = new Set();
    this.classList.remove = this.classList.delete;
    this.value = "";
  }
  addEventListener(event, listener) { this.listeners.set(event, listener); }
  click() { return this.disabled ? undefined : this.listeners.get("click")?.(); }
  setAttribute() {}
  append(...nodes) { this.children.push(...nodes); }
  before() {}
  after(...nodes) { this.afterNodes = nodes; }
  replaceChildren(...nodes) { this.children = nodes; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  scrollIntoView() {}
}

const who = (letter) => ({ source: "google", login: `${letter}@example.test`, name: `Reviewer ${letter.toUpperCase()}` });
const gateFor = (viewer = who("a"), revision = 1) => ({
  production: "20261209-synthetic",
  gateId: "l1.english-review",
  kind: "english",
  locale: null,
  revision,
  bindings: { anchorsSha256: String(revision).repeat(64) },
  state: "open",
  viewer,
});
const reply = (status, value) => ({ status, ok: status >= 200 && status < 300, json: async () => value });
const summary = (overrides = {}) => ({
  decisionId: "c-original",
  revision: 1,
  verdict: "approved",
  reviewer: "Reviewer A",
  submittedAt: "2026-12-09T18:00:00Z",
  outcome: "queued",
  ...overrides,
});
const text = (node) => typeof node === "string" ? node : [node.textContent, ...node.children.map(text)].join(" ");

globalThis.location = { search: "", pathname: "/english.html" };
globalThis.addEventListener = () => {};
const { createDraft, setupDecision } = await import("../apps/review-web/gate.mjs");

function page(t, load, { gate = gateFor(), tab = new Storage() } = {}) {
  const els = new Map();
  const el = id => {
    if (!els.has(id)) els.set(id, new Element(id));
    return els.get(id);
  };
  t.mock.method(globalThis, "fetch", load);
  const queue = [];
  t.mock.method(globalThis, "setTimeout", (callback) => {
    queue.push(callback);
    return queue.length;
  });
  t.mock.method(globalThis, "clearTimeout", id => { if (id) queue[id - 1] = null; });
  globalThis.Node = Element;
  globalThis.sessionStorage = tab;
  const listeners = new Map();
  t.mock.method(globalThis, "addEventListener", (event, listener) => listeners.set(event, listener));
  globalThis.document = {
    getElementById: el,
    querySelectorAll: query => query.startsWith("main input") ? [el("note")] : [],
    addEventListener() {},
    createElement: () => new Element(),
    createTextNode: text => text,
  };
  const draft = createDraft(gate);
  draft.load();
  setupDecision(gate, {
    draft,
    collect: verdict => ({ payload: { choice: verdict }, summary: [verdict], hasIssues: true }),
  });
  return {
    el, tab, gate, draft,
    notifyPeerSave(event) { listeners.get("storage")(event); },
    async poll() {
      const index = queue.findIndex(Boolean);
      assert.notEqual(index, -1);
      const callback = queue[index];
      queue[index] = null;
      await callback();
    },
  };
}

test("drafts isolate authenticated accounts and preserve both copies of a duplicated tab", () => {
  globalThis.localStorage = new Storage();
  const sessionA = new Storage();
  globalThis.sessionStorage = sessionA;
  const base = createDraft(gateFor());
  base.save({ heard: ["s001"], declared: true });
  assert.equal(createDraft(gateFor(who("b"))).load(), null);
  const sessionB = new Storage(sessionA.values);
  const a = createDraft(gateFor());
  globalThis.sessionStorage = sessionB;
  const b = createDraft(gateFor());
  assert.deepEqual(b.load().heard, ["s001"]);
  b.save({ heard: ["s001", "s003"] });
  globalThis.sessionStorage = sessionA;
  assert.deepEqual(a.load().heard, ["s001"]);
  a.save({ heard: ["s001", "s002"] });
  assert.deepEqual(createDraft(gateFor()).load().heard, ["s001", "s002"]);
  globalThis.sessionStorage = sessionB;
  assert.deepEqual(createDraft(gateFor()).load().heard, ["s001", "s003"]);
  b.clear();
  assert.equal(createDraft(gateFor()).load(), null);
  globalThis.sessionStorage = sessionA;
  assert.deepEqual(createDraft(gateFor()).load().heard, ["s001", "s002"]);
});

test("only another tab saving for this account and revision displays a draft warning", t => {
  globalThis.localStorage = new Storage();
  const view = page(t, async () => { throw new Error("unexpected request"); });
  const notice = view.el("hint").afterNodes[0];
  const peerSave = (gate) => {
    const before = new Set(localStorage.values.keys());
    createDraft(gate).save({ edits: { s1: "Peer edit" } });
    const [key] = [...localStorage.values.keys()].filter(item => !before.has(item));
    view.notifyPeerSave({ key, newValue: localStorage.getItem(key) });
  };
  peerSave(gateFor(who("b")));
  peerSave(gateFor(who("a"), 2));
  assert.equal(notice.hidden, true);
  peerSave(gateFor());
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /另一个标签页/);
});

test("a lost POST response survives a reload and safely retries the exact original decision", async t => {
  globalThis.localStorage = new Storage();
  const origin = "https://review.example.test", key = "synthetic".repeat(8), reviewer = who("a");
  const now = Date.UTC(2026, 11, 9);
  const cookie = "__session=" + signToken(key, { t: "session", email: reviewer.login, name: reviewer.name, exp: now + 3600000 });
  const mirror = { gateJson: JSON.stringify(gateFor()) };
  const records = new Map();
  const service = createService({
    config: { origin, oauthClientId: "example", reviewers: [reviewer.login] },
    secrets: { sessionKey: () => key },
    store: {
      transaction: callback => callback({
        getDecision: async id => records.get(id),
        getGate: async () => mirror,
        listDecisions: async () => [...records.values()],
        createDecision: (id, record) => records.set(id, record),
        claimGate: (_key, active) => { mirror.activeDecision = active; },
      }),
      getReceipt: async () => null,
    },
    now: () => now,
  });
  const bodies = [];
  async function post(url, request) {
    assert.equal(url, "api/decisions");
    bodies.push(request.body);
    return service({
      method: "POST", path: "/api/decisions", origin, contentType: "application/json", cookie,
      rawBytes: Buffer.byteLength(request.body), body: JSON.parse(request.body),
    });
  }
  const first = page(t, async (url, request) => {
    await post(url, request);
    throw new Error("response lost");
  });
  first.el("approve").click();
  await first.el("confirm-send").click();
  assert.equal(first.el("request-changes").disabled, true);
  assert.match(first.el("submit-error").textContent, /无法确认/);
  t.mock.restoreAll();
  const second = page(t, async (url, request) => {
    const received = await post(url, request);
    return reply(received.status, received.json);
  }, { tab: first.tab });
  assert.equal(second.el("confirm-dialog").open, true);
  second.el("note").value = "an unrelated edit";
  await second.el("confirm-send").click();
  assert.equal(bodies.length, 2);
  assert.equal(bodies[1], bodies[0]);
  const submitted = JSON.parse(bodies[0]);
  assert.equal(submitted.verdict, "approved");
  assert.deepEqual(submitted.client.viewer, { login: "a@example.test", source: "google" });
  assert.equal(records.size, 1);
  const [accepted] = records.values();
  assert.equal(accepted.decision.verdict, "approved");
  assert.match(text(second.el("result")), new RegExp(accepted.decisionId));
  assert.match(text(second.el("result")), /同意 · Reviewer A/);
});

test("confirm cannot issue a duplicate submission while the first request is still in flight", async t => {
  globalThis.localStorage = new Storage();
  let resolve;
  let sent = 0;
  const view = page(t, () => {
    sent += 1;
    return new Promise(complete => { resolve = complete; });
  });
  view.el("approve").click();
  const first = view.el("confirm-send").click();
  assert.equal(view.el("confirm-send").disabled, true);
  assert.equal(view.el("confirm-cancel").disabled, true);
  view.el("confirm-send").click();
  assert.equal(sent, 1);
  resolve(reply(202, summary()));
  await first;
  assert.equal(view.el("confirm-dialog").open, false);
});

test("another account in the same browser cannot submit an old page", async t => {
  globalThis.localStorage = new Storage();
  const view = page(t, async (_url, request) => {
    assert.deepEqual(JSON.parse(request.body).client.viewer, { login: "a@example.test", source: "google" });
    return reply(409, { code: "reviewer_changed" });
  });
  view.draft.save({ heard: ["s001"] });
  view.el("approve").click();
  await view.el("confirm-send").click();
  assert.equal(view.el("approve").disabled, true);
  assert.match(text(view.el("label-strip")), /账号已更换/);
  assert.equal(view.el("result").children.length, 0);
  assert.deepEqual(view.draft.load(), { heard: ["s001"] });
});

test("polling stops an open old tab after another reviewer submits", async t => {
  globalThis.localStorage = new Storage();
  const view = page(t, async url => {
    assert.match(url, /statusOnly=1$/);
    return reply(200, { ...gateFor(), state: "submitted", lastDecision: summary({ reviewer: "Reviewer B" }) });
  });
  view.draft.save({ edits: { s1: "Original tab's edit" } });
  assert.equal(view.el("approve").disabled, false);
  await view.poll();
  assert.equal(view.el("approve").disabled, true);
  assert.equal(view.el("note").disabled, true);
  assert.match(text(view.el("result")), /Reviewer B/);
  assert.deepEqual(view.draft.load(), { edits: { s1: "Original tab's edit" } });
});

test("reopening a gate leaves the original receipt pinned to the decision that was submitted", async t => {
  globalThis.localStorage = new Storage();
  let requested = false;
  const view = page(t, async (url, request) => {
    if (request.method === "POST") return reply(202, summary());
    if (url.startsWith("api/gate?")) {
      return reply(200, { ...gateFor(who("a"), 2), lastDecision: summary({
        decisionId: "c-unrelated", revision: 2, reviewer: "Reviewer B",
      }) });
    }
    assert.match(url, /api\/decision\?.*&decisionId=c-original$/);
    requested = true;
    return reply(200, summary({ outcome: "applied" }));
  });
  view.el("approve").click();
  await view.el("confirm-send").click();
  await view.poll();
  assert.equal(requested, true);
  assert.equal(view.gate.revision, 1);
  assert.equal(view.el("approve").disabled, true);
  assert.match(text(view.el("label-strip")), /版本已经更新/);
  assert.match(text(view.el("result")), /已生效/);
  assert.match(text(view.el("result")), /c-original/);
  assert.doesNotMatch(text(view.el("result")), /c-unrelated|Reviewer B/);
});

test("a retryable application failure is polled until the same decision is applied", async t => {
  globalThis.localStorage = new Storage();
  let receiptPolls = 0;
  const view = page(t, async (url, request) => {
    if (request.method === "POST") return reply(202, summary());
    if (url.startsWith("api/gate?")) return reply(200, { ...gateFor(), state: "submitted" });
    receiptPolls += 1;
    return reply(200, summary(receiptPolls === 1 ? { outcome: "failed", retryable: true } : { outcome: "applied" }));
  });
  view.el("approve").click();
  await view.el("confirm-send").click();
  await view.poll();
  assert.match(text(view.el("result")), /处理失败/);
  await view.poll();
  assert.match(text(view.el("result")), /已生效/);
  assert.equal(receiptPolls, 2);
});
