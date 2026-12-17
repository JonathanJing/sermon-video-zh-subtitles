// A stand-in for the hosted review site, for tests only: the real function core
// (services/review/core.mjs) and the real pages (apps/review-web), with the database and the bucket
// kept in memory. Started by tests/hosted_review_site.py:
//   node tests/support/hosted_review_site.mjs      prints {"port": N} and serves until stdin closes
//
// /admin/<name> is what the production Mac's sync does to the database with its own credentials
// (tools/ops/review_cloud_sync.py FirebaseCloud), plus two things only a test needs: a signed
// session for a reviewer, and a dump of every document. The site's own routes go through the
// function core unchanged; a request from this server's own origin counts as the site's origin.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { ApiError, createService, signToken } from "../../services/review/core.mjs";
import { eventOrder } from "../../services/review/firestore-store.mjs";

const ROOT = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const WEB = join(ROOT, "apps", "review-web");
const HOSTING = JSON.parse(await readFile(join(ROOT, "infra", "firebase", "review", "firebase.json"), "utf8")).hosting;
const SITE_HEADERS = Object.fromEntries(HOSTING.headers[0].headers.map(({ key, value }) => [key, value]));
const ORIGIN = "https://review.example.web.app";
const KEY = "k".repeat(48);
const REVIEWERS = ["ann@example.com", "ben@example.com", "cam@example.com", "owner@example.com"];
const TYPES = { ".html": "text/html; charset=utf-8", ".mjs": "text/javascript", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png" };

const docs = { productions: new Map(), gates: new Map(), decisions: new Map(), events: new Map(), objects: new Map() };
const created = { events: [], decisions: [] };            // creation order, as createTime gives it
const copy = (value) => (value === undefined ? undefined : structuredClone(value));
const decisionsOf = (key) => [...docs.decisions.values()].filter((doc) => doc.gateKey === key).map(copy);

const store = {
  async latestProduction() { return [...docs.productions.keys()].pop() || null; },
  async getProduction(name) { return copy(docs.productions.get(name)) || null; },
  async getGate(key) { return copy(docs.gates.get(key)) || null; },
  async getDecision(id) { return copy(docs.decisions.get(id)) || null; },
  async getReceipt(key, id) { const doc = docs.decisions.get(`${key}~${id}`); return doc ? copy(doc.receipt) : null; },
  async listDecisions(key) { return decisionsOf(key); },
  async createEvents(list) {
    let made = 0;
    for (const [id, value] of list) {
      if (docs.events.has(id)) continue;                    // create only
      docs.events.set(id, copy(value));
      created.events.push(id);
      made += 1;
    }
    return made;
  },
  async listQueuedEvents(key, limit) {
    return [...docs.events.values()].filter((doc) => doc.queue === key).sort((a, b) => String(a.receivedAt).localeCompare(String(b.receivedAt)))
      .slice(0, limit).map(copy);
  },
  async listEventsAfter(key, seq, limit) {
    const low = eventOrder(key, seq), high = `${key}#~`;
    return [...docs.events.values()].filter((doc) => typeof doc.order === "string" && doc.order > low && doc.order < high)
      .sort((a, b) => a.order.localeCompare(b.order)).slice(0, limit).map(copy);
  },
  async readData(sha256) { return JSON.parse(docs.objects.get(`objects/${sha256}.json`).bytes.toString("utf8")); },
  async signedUrl(object) { return `/admin/object?name=${encodeURIComponent(object)}`; },
  async transaction(callback) {
    const fresh = [], claimed = [];
    const result = await callback({
      async getDecision(id) { return copy(docs.decisions.get(id)) || null; },
      async getGate(key) { return copy(docs.gates.get(key)) || null; },
      async listDecisions(key) { return decisionsOf(key); },
      createDecision(id, value) { if (docs.decisions.has(id)) throw new Error("exists"); fresh.push([id, value]); },
      claimGate(key, activeDecision) { claimed.push([key, activeDecision]); },
    });
    for (const [key, activeDecision] of claimed) {
      const gate = docs.gates.get(key);
      if (gate) gate.activeDecision = copy(activeDecision);
    }
    for (const [id, value] of fresh) { docs.decisions.set(id, copy(value)); created.decisions.push(id); }
    return result;
  },
};

const clock = { offset: 0 };
const service = createService({ store, now: () => Date.now() + clock.offset, secrets: { sessionKey: () => KEY }, verifyGoogleCode: async () => null,
  config: { origin: ORIGIN, oauthClientId: "test.apps.googleusercontent.com", reviewers: REVIEWERS } });

const queued = (map, order) => order.filter((id) => map.get(id) && map.get(id).state === "queued").map((id) => [id, copy(map.get(id))]);
const admin = {
  session: ({ email, name }) => ({ cookie: `__session=${signToken(KEY, { t: "session", email, name: name || email, exp: Date.now() + 3600000 })}` }),
  dump: () => Object.fromEntries(Object.entries(docs).map(([name, map]) => [name, name === "objects" ? [...map.keys()] : Object.fromEntries(map)])),
  put_production: ({ production, fields }) => { docs.productions.set(production, { ...(docs.productions.get(production) || {}), ...fields }); },
  put_gate: ({ key, fields }) => { docs.gates.set(key, { ...(docs.gates.get(key) || {}), ...fields }); },
  put_object: ({ name, base64, contentType }) => { if (!docs.objects.has(name)) docs.objects.set(name, { bytes: Buffer.from(base64, "base64"), contentType }); },
  queued_decisions: () => queued(docs.decisions, created.decisions),
  // The Mac publishes what it did with a decision as a receipt under reviewDecisions/<gateKey>~<decisionId>.
  put_receipt: ({ key, fields }) => { docs.decisions.set(key, { ...(docs.decisions.get(key) || {}), ...fields }); },
  mark_decision: ({ id, fields }) => { if (!docs.decisions.has(id)) throw new Error("no such decision"); Object.assign(docs.decisions.get(id), fields); },
  queued_events: ({ limit }) => queued(docs.events, created.events).slice(0, limit),
  mark_event: ({ id, fields }) => { if (!docs.events.has(id)) throw new Error("no such event"); Object.assign(docs.events.get(id), fields); },
  // One commit: every record is written or none is. Only the named fields are set.
  put_events: ({ docs: list }) => {
    for (const [id, fields] of list) {
      if (!docs.events.has(id)) { docs.events.set(id, {}); created.events.push(id); }
      Object.assign(docs.events.get(id), fields);
    }
  },
};

async function body(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks);
}

const server = createServer(async (request, response) => {
  const url = new URL(request.url, "http://site");
  const own = `http://${request.headers.host}`;
  try {
    if (url.pathname.startsWith("/admin/")) {
      const name = url.pathname.slice(7);
      if (name === "object") {
        const object = docs.objects.get(url.searchParams.get("name"));
        response.writeHead(object ? 200 : 404, { "Content-Type": object ? object.contentType : "text/plain" });
        return response.end(object ? object.bytes : "");
      }
      const raw = await body(request);
      const result = admin[name](raw.length ? JSON.parse(raw.toString("utf8")) : {});
      response.writeHead(200, { "Content-Type": "application/json" });
      return response.end(JSON.stringify(result ?? null));
    }
    if (/^\/(api|files|auth)\//.test(url.pathname)) {
      const raw = request.method === "POST" ? await body(request) : Buffer.alloc(0);
      let parsed;
      try { parsed = raw.length ? JSON.parse(raw.toString("utf8")) : undefined; } catch { parsed = undefined; }
      const origin = request.headers.origin === own ? ORIGIN : request.headers.origin;
      const result = await service({ method: request.method, path: url.pathname, query: Object.fromEntries(url.searchParams), cookie: request.headers.cookie,
        origin, contentType: request.headers["content-type"], body: parsed, rawBytes: raw.length });
      const headers = { "Cache-Control": "private, no-store" };
      if (result.cookie) headers["Set-Cookie"] = result.cookie.replace("; Secure", "");
      if (result.redirect) { response.writeHead(result.status, { ...headers, Location: result.redirect }); return response.end(); }
      response.writeHead(result.status, { ...headers, "Content-Type": "application/json" });
      return response.end(JSON.stringify(result.json));
    }
    const relative = normalize(url.pathname === "/" ? "/index.html" : url.pathname);
    const path = join(WEB, relative);
    if (!path.startsWith(WEB)) throw new ApiError(404, "not_found", "no such file");
    const bytes = await readFile(path).catch(() => null);
    if (!bytes) { response.writeHead(404); return response.end(); }
    response.writeHead(200, { ...SITE_HEADERS, "Content-Type": TYPES[extname(path)] || "application/octet-stream" });
    return response.end(bytes);
  } catch (error) {
    if (error instanceof ApiError) {
      response.writeHead(error.status, { "Content-Type": "application/json" });
      return response.end(JSON.stringify({ code: error.code, message: error.message }));
    }
    response.writeHead(500, { "Content-Type": "application/json" });
    return response.end(JSON.stringify({ code: "harness_error", message: String(error && error.stack || error) }));
  }
});

server.listen(0, "127.0.0.1", () => { console.log(JSON.stringify({ port: server.address().port })); });
process.stdin.resume();
process.stdin.on("end", () => { server.close(); process.exit(0); });
