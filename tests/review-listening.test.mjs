// The track page's listen tracker: what it reports for what was played.
import test from "node:test";
import assert from "node:assert/strict";
import { createListenTracker, playedRanges } from "../apps/review-web/listening.mjs";

function tracker(options = {}) {
  const sent = [];
  return { sent, tracker: createListenTracker({ send: stretch => sent.push(stretch), ...options }) };
}
function play(t, from, to, rate = 1, step = 0.25) {
  for (let at = from; at <= to + 1e-9; at += step * rate) t.tick(Math.round(at * 1000) / 1000, rate);
}

test("playing is reported in stretches of ten seconds, and the rest when it stops", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 25);
  assert.deepEqual(sent, [{ from: 0, to: 10, rate: 1, basis: "timeupdate" }, { from: 10, to: 20, rate: 1, basis: "timeupdate" }]);
  assert.deepEqual(t.current(), { from: 20, to: 25, rate: 1, basis: "timeupdate" });
  t.stop();
  assert.deepEqual(sent[2], { from: 20, to: 25, rate: 1, basis: "timeupdate" });
  assert.equal(t.current(), null);
  t.stop();
  assert.equal(sent.length, 3, "stopping twice reports nothing twice");
});

test("a seek ends the stretch where it was and credits nothing in between", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 4);
  play(t, 60, 63);
  t.stop();
  assert.deepEqual(sent.map(s => [s.from, s.to]), [[0, 4], [60, 63]]);
  play(t, 30, 31);
  play(t, 10, 12);                                    // back
  t.stop();
  assert.deepEqual(sent.slice(2).map(s => [s.from, s.to]), [[30, 31], [10, 12]]);
});

test("another speed is its own stretch and says its speed", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 5);
  play(t, 5.4, 20, 1.5);
  t.stop();
  assert.deepEqual(sent[0], { from: 0, to: 5, rate: 1, basis: "timeupdate" });
  assert.ok(sent.slice(1).every(s => s.rate === 1.5) && sent[1].from === 5.4);
  const last = sent[sent.length - 1].to;
  assert.ok(last > 19.6 && last <= 20, "up to the last position the page saw");
  assert.ok(sent.slice(1).every((s, i, all) => i === 0 || s.from === all[i - 1].to), "the stretches join up");
});

test("a tap on play and pause reports nothing", () => {
  const { sent, tracker: t } = tracker();
  t.tick(12.3, 1);
  t.stop();
  assert.deepEqual(sent, []);
});

test("what the browser played while the page was not watching is reported once, as such", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 8);
  // the screen went off: the browser kept playing to 95 s and the page saw one late timeupdate
  t.tick(95, 1);
  t.reconcile([[0, 95]]);
  assert.deepEqual(sent, [{ from: 0, to: 8, rate: 1, basis: "timeupdate" }, { from: 8, to: 95, rate: 1, basis: "played_ranges" }]);
  t.reconcile([[0, 95]]);
  assert.equal(sent.length, 2, "asking again reports nothing new");
  play(t, 95, 97);
  t.reconcile([[0, 97], [200, 230]]);
  assert.deepEqual(sent.slice(2), [{ from: 95, to: 97, rate: 1, basis: "timeupdate" }, { from: 200, to: 230, rate: 1, basis: "played_ranges" }]);
});

test("an unwatched gap after a change of speed is reported at that speed", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 4);
  t.tick(4.5, 2);                                     // sped up, then the screen went off
  t.reconcile([[0, 60]]);
  assert.deepEqual(sent[sent.length - 1], { from: 4, to: 60, rate: 2, basis: "played_ranges" });
  t.reconcile([[0, 60], [60, 70]]);
  assert.deepEqual(sent[sent.length - 1], { from: 60, to: 70, rate: 1, basis: "played_ranges" }, "back at 1x, nothing says otherwise");
});

test("the playhead running on a moment after the last timeupdate is not an unwatched stretch", () => {
  const { sent, tracker: t } = tracker();
  play(t, 0, 12.25);
  t.stop();
  t.reconcile([[0, 12.6]]);
  assert.deepEqual(sent.map(s => s.basis), ["timeupdate", "timeupdate"]);
});

test("an audio element's played ranges are read as pairs", () => {
  const audio = { played: { length: 2, start: i => [0, 30][i], end: i => [12, 41.5][i] } };
  assert.deepEqual(playedRanges(audio), [[0, 12], [30, 41.5]]);
  assert.deepEqual(playedRanges({}), []);
});
