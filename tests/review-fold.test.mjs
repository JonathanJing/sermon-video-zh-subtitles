// The page's copy of the shared review state runs the same cases as the Mac's (tests/test_review_fold.py,
// which also compares the two outputs field for field).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { FOLD_VERSION, fold } from "../apps/review-web/fold.mjs";

const fixture = JSON.parse(readFileSync(new URL("./fixtures/review-fold/cases.json", import.meta.url), "utf8"));

function check(state, expect) {
  const rows = new Map((state.rows || []).map(row => [row.id, row]));
  const fields = new Map((state.fields || []).map(field => [field.id, field]));
  for (const [id, want] of Object.entries(expect.fields || {})) {           // a step of a few answers
    const field = fields.get(id);
    const got = { status: field.answer.status, reason: field.answer.reason, by: field.answer.by, resolvedBy: field.answer.resolvedBy,
      value: field.value, changed: field.changed };
    for (const [name, value] of Object.entries(want)) {
      if (name !== "earlier") assert.deepEqual(got[name], value, `${id} ${name}`);
      else if (value === null) assert.equal(field.earlier, null, `${id} earlier`);
      else for (const [key, wanted] of Object.entries(value)) assert.deepEqual(field.earlier[key], wanted, `${id} earlier ${key}`);
    }
  }
  for (const [id, want] of Object.entries(expect.trackRows || {})) {       // a track step: what was heard and what is marked
    for (const [name, value] of Object.entries(want)) assert.deepEqual(rows.get(id)[name], value, `${id} ${name}`);
  }
  for (const [name, value] of Object.entries(expect.listening || {})) assert.deepEqual(state.listening[name], value, name);
  for (const name of ["issueIds", "marks"]) if (name in expect) assert.deepEqual(state[name], expect[name], name);
  for (const [id, want] of Object.entries(expect.rows || {})) {
    const row = rows.get(id);
    const got = {
      text: row.text.status, textResult: row.text.result, textReason: row.text.reason, endorsers: row.text.endorsers,
      cut: row.cut.status, cutResult: row.cut.result, blocked: row.blocked,
    };
    for (const [name, value] of Object.entries(want)) assert.deepEqual(got[name], value, `${id} ${name}`);
  }
  const spans = new Map((state.spans || []).map(span => [span.spanId, span]));
  for (const [id, want] of Object.entries(expect.spans || {})) {
    const span = spans.get(id);
    const got = { status: span.answer.status, value: span.answer.value, blocked: span.blocked };
    for (const [name, value] of Object.entries(want)) assert.deepEqual(got[name], value, `${id} ${name}`);
  }
  for (const name of ["approvable", "edits", "scripture", "uncounted", "answers"]) {
    if (name in expect) assert.deepEqual(state[name], expect[name], name);
  }
  if (expect.blockers) assert.deepEqual([...new Set(state.blockers.map(b => b.code))].sort(), [...expect.blockers].sort());
  for (const [name, value] of Object.entries(expect.counts || {})) assert.equal(state.counts[name], value, name);
  const done = new Map(state.participants.map(person => [person.actor, person.done]));
  for (const [actor, value] of Object.entries(expect.done || {})) assert.equal(done.get(actor), value, actor);
}

test("the cases are for this version of the function", () => {
  assert.equal(fixture.foldVersion, FOLD_VERSION);
});

for (const item of fixture.cases) {
  test(`shared state: ${item.name}`, () => {
    check(fold(item.table, item.records, item.policy), item.expect);
    const again = [...item.records, ...item.records].reverse();
    assert.deepEqual(fold(item.table, again, item.policy), fold(item.table, item.records, item.policy));
  });
}
