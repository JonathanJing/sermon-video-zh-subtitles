// The page's event client on an English table: what a new position replaces, taking a wording back, and
// "I am done". The shared state itself is covered by the fixture cases (tests/review-fold.test.mjs).
import test from "node:test";
import assert from "node:assert/strict";
import { createReview, sameText } from "../apps/review-web/events.mjs";

const K1 = "1".repeat(64), K2 = "2".repeat(64);
function storage() {
  const map = new Map();
  return { getItem: key => (map.has(key) ? map.get(key) : null), setItem: (key, value) => { map.set(key, String(value)); }, removeItem: key => { map.delete(key); } };
}
function gate({ live = false, revision = 1, key = K1, text = "The city had twelve gates." } = {}) {
  return { kind: "english", production: "p", gateId: "l1.english-review", revision, state: "open", bindings: { a: "aa" },
    data: { rows: [{ id: "u0001", textKey: key, english: text, wordCount: 5, lineage: null }] },
    events: live ? { enabled: true, foldVersion: 3, policy: null, viewer: { actor: "b", name: "B", roles: ["review", "approve"] } } : null };
}
// A Mac that already holds some records and takes whatever the page sends.
function mac(records) {
  const stored = [];
  const reply = body => ({ status: 200, ok: true, json: async () => body });
  const fetcher = async (url, init = {}) => {
    if ((init.method || "GET") === "POST") {
      const sent = JSON.parse(init.body).events;
      stored.push(...sent);
      return reply({ stored: sent.map(event => event.eventId), refused: [], counted: true, foldVersion: 3, gate: { state: "open", revision: 2 } });
    }
    return reply({ events: records, cursor: "9", more: false, foldVersion: 3, gate: { state: "open", revision: 2 } });
  };
  return { fetcher, stored };
}
const record = (n, actor, act, key, fields) => ({ event: { schemaVersion: "sermon-review-event-v1", eventId: `ev-${String(n).padStart(16, "0")}`, production: "p",
  gateId: "l1.english-review", subject: { type: "text", key }, act, replaces: [], client: { device: `d-${actor}`, at: "2026-12-12T05:00:00Z" }, ...fields },
  actor, actorName: actor.toUpperCase(), roles: ["review", "approve"], receivedAt: "2026-12-12T05:00:01Z" });

test("after an edit is applied, a new wording from its author takes the place of the applied proposal", async () => {
  // Version 1: B proposed "12 gates" on K1 and A agreed; the edit was applied and version 2 shows the sentence as K2.
  const records = [{ ...record(17, "b", "propose", K1, { text: "The city had 12 gates." }), resultKey: K2 },
    record(18, "a", "accept", K1, { target: "ev-0000000000000017" })];
  const { fetcher, stored } = mac(records);
  const review = createReview(gate({ live: true, revision: 2, key: K2, text: "The city had 12 gates." }), { storage: storage(), fetcher });
  await review.sync();
  const row = review.table.rows[0];
  assert.deepEqual(review.state().rows[0].text.endorsers, ["a", "b"], "both positions followed the result onto the new sentence");
  assert.deepEqual(review.standing(K2, "text"), ["ev-0000000000000017"], "B's applied proposal is B's position on the new sentence");
  review.propose(row, "The city had 12 gates, Noah said.");
  await review.sync();
  const sent = stored.find(event => event.act === "propose");
  assert.deepEqual(sent.replaces, ["ev-0000000000000017"], "the new wording replaces the applied proposal, which is on another key");
  const text = review.state().rows[0].text;
  assert.notEqual(text.reason, "self_conflict", "B holds one position, not two");
  assert.deepEqual([text.status, text.reason], ["pending", "disagree"]);
  // and B can take the inherited endorsement back altogether
  review.retract("text", K2, "text");
  await review.sync();
  assert.deepEqual(review.standing(K2, "text"), []);
  assert.deepEqual(review.state().rows[0].text.endorsers, ["a"]);
});

test("typing the sentence back as it stands takes the proposal back; it is not an endorsement", () => {
  const review = createReview(gate(), { storage: storage() });
  const row = review.table.rows[0];
  review.propose(row, "The city had 12 gates.");
  assert.deepEqual(review.state().rows[0].text.endorsers, ["me"]);
  review.propose(row, "The city had twelve gates .");           // the original, apart from a space before the full stop
  assert.deepEqual(review.standing(K1, "text"), []);
  const text = review.state().rows[0].text;
  assert.deepEqual([text.status, text.endorsers], ["untouched", []], "no position at all, so nothing was endorsed");
  assert.equal(review.propose(row, "The city had twelve gates."), null, "nothing to take back is nothing sent");
});

test("taking a position back also takes back I am done", () => {
  const review = createReview(gate(), { storage: storage() });
  const row = review.table.rows[0];
  review.propose(row, "The city had 12 gates.");
  review.act("gate", "gate", "declare", { declare: "done" });
  assert.equal(review.standing("gate", "declare").length, 1);
  review.retract("text", K1, "text");
  assert.equal(review.standing("gate", "declare").length, 0, "acting again means not done, whichever way");
});

test("text is compared the way the Mac compares it", () => {
  assert.equal(sameText("Hello , world", "Hello, world"), true);
  assert.equal(sameText("Hello  world !", "Hello world!"), true);
  assert.equal(sameText("Hello world.", "Hello world"), false);
});
