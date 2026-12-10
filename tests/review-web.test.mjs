// The track page on a step that still takes one decision (no review events): what was played is kept
// on the device as events, and the same state function says how the track was heard. These are the
// rules one reviewer has always been held to; with review events they hold for everyone added up
// (tests/review-fold.test.mjs runs the shared cases).
import test from "node:test";
import assert from "node:assert/strict";
import { createReview } from "../apps/review-web/events.mjs";
import { createListenTracker } from "../apps/review-web/listening.mjs";

function storage() {
  const map = new Map();
  return { getItem: key => (map.has(key) ? map.get(key) : null), setItem: (key, value) => { map.set(key, String(value)); }, removeItem: key => { map.delete(key); } };
}
function gate({ seconds = 60, previous = null, revision = 1 } = {}) {
  const rows = [{ id: "s1", start: 2, dur: 4, flags: ["revised"] }, { id: "s2", start: 20, dur: 5, flags: [] }, { id: "s3", start: 40, dur: 6, flags: previous ? ["rerendered"] : ["lag"] }];
  return { kind: "track", production: "p", gateId: "l3.review.zh-Hans", revision, state: "open", bindings: { trackWavSha256: "aa" },
    data: { locale: "zh-Hans", track: { seconds }, previous, rows } };
}
function page(options = {}, kept = storage()) {
  const review = createReview(gate(options), { storage: kept });
  const tracker = createListenTracker({ send: stretch => review.act("audio", review.table.track.key, "listen", { listen: stretch }) });
  const play = (from, to, rate = 1) => { for (let at = from; at <= to + 1e-9; at += 0.25 * rate) tracker.tick(Math.round(at * 1000) / 1000, rate); tracker.stop(); };
  const clip = id => review.act("audio", review.table.rows.find(row => row.id === id).dubKey, "listen", { listen: { from: 0, to: 1, rate: 1, basis: "clip" } });
  return { review, tracker, play, clip, kept, listening: () => review.state().listening };
}

test("a step without events keeps everything on this device and sends nothing", () => {
  const p = page();
  assert.equal(p.review.live, false);
  p.play(0, 30);
  assert.equal(p.review.waiting(), 0);
  assert.equal(p.listening().heardSecondsAt1x, 30);
  assert.equal(page({}, p.kept).listening().heardSecondsAt1x, 30, "the same version on the same device still has it after a reload");
  assert.equal(page({ revision: 2 }, p.kept).listening().heardSecondsAt1x, 0, "another version starts from nothing: without keys nothing can be carried over");
});

test("the whole track at 1x is a whole track; a seek credits nothing in between", () => {
  const p = page();
  p.play(0, 10);
  p.play(40, 60);
  let heard = p.listening();
  assert.equal(heard.heardSecondsAt1x, 30);
  assert.deepEqual([heard.mode, heard.missing], ["flagged_only", []], "both flagged sentences were heard, the track was not");
  p.play(10, 40);
  heard = p.listening();
  assert.deepEqual([heard.mode, heard.basis, heard.scope, heard.heardSecondsAt1x], ["whole_track", "measured", "single", 60]);
});

test("another speed counts as heard for a sentence and not for the whole track", () => {
  const p = page();
  p.play(0, 60, 1.5);
  const heard = p.listening();
  assert.equal(heard.heardSecondsAt1x, 0);
  assert.equal(heard.heardSecondsAnySpeed, 60);
  assert.deepEqual([heard.mode, heard.basis], ["flagged_only", "measured"]);
  assert.deepEqual(heard.playbackRates, [1.5]);
});

test("hearing every flagged sentence, in the track or on its own, is flagged only", () => {
  const p = page();
  p.play(1, 7);
  let heard = p.listening();
  assert.deepEqual([heard.mode, heard.flaggedSentences, heard.flaggedUnheard, heard.missing], ["partial", 2, 1, ["s3"]]);
  p.clip("s3");
  heard = p.listening();
  assert.deepEqual([heard.mode, heard.basis, heard.heardSentences], ["flagged_only", "measured", 2]);
});

test("a statement of having heard it elsewhere is recorded as a statement, and can be taken back", () => {
  const p = page();
  p.review.act("gate", "gate", "declare", { declare: "heard_elsewhere" });
  assert.deepEqual([p.listening().mode, p.listening().basis], ["whole_track", "declared"]);
  p.review.act("gate", "gate", "declare", { declare: "done" });
  assert.equal(p.listening().basis, "declared", "saying I am done does not take the statement back");
  assert.equal(p.review.standing("gate", "declare").length, 1);
  p.review.retract("gate", "gate", "declare:heard_elsewhere");
  assert.equal(p.listening().mode, "partial");
  assert.equal(p.review.standing("gate", "declare").length, 1, "and taking the statement back does not undo I am done");
});

test("after a repair only the changed sentences have to be heard, when the version before was heard properly", () => {
  const after = previous => page({ previous: { revision: 1, issues: 1, listeningMode: previous, fixed: [], rerendered: ["s3"], unclear: [] }, revision: 2 });
  const proper = after("whole_track");
  assert.deepEqual([proper.listening().mode, proper.listening().requiredSet, proper.listening().missing], ["partial", "changed", ["s3"]]);
  proper.clip("s3");
  assert.deepEqual([proper.listening().mode, proper.listening().earlierMode], ["changed_only", "whole_track"]);
  const loose = after("partial");
  loose.clip("s3");
  assert.deepEqual([loose.listening().mode, loose.listening().requiredSet, loose.listening().missing], ["partial", "flagged", ["s1"]], "the earlier version was not heard properly: every flagged sentence counts again");
});

test("a problem mark is one event per sentence, replaced when it changes and gone when taken back", () => {
  const p = page();
  const row = p.review.table.rows[1];
  p.review.act("text", row.key, "issue", { value: { tags: ["audio"], note: "", dubKey: row.dubKey } });
  p.review.act("text", row.key, "issue", { value: { tags: ["audio", "sync"], note: "结尾被切掉", dubKey: row.dubKey } });
  let state = p.review.state();
  assert.deepEqual(state.issueIds, ["s2"]);
  assert.deepEqual(state.marks.s2, { tags: ["audio", "sync"], note: "结尾被切掉" });
  assert.equal(state.approvable, false);
  p.review.retract("text", row.key, "issue");
  state = p.review.state();
  assert.deepEqual([state.issueIds, state.rows[1].issues], [[], []]);
});
