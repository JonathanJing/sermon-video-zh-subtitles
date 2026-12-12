// The shared review state: a pure function of a table and a set of review events.
//
// This is tools/ops/review_fold.py written again for the page. Both are pinned by the cases in
// tests/fixtures/review-fold/ and compared output for output by tests/test_review_fold.py. A rule
// changed in one file is changed in the other, and FOLD_VERSION goes up in both and in the cases.
// The Mac's copy is the authority: this one draws the page and assembles the decision, and a
// decision that does not match what the Mac computes comes back with the differences.
//
// No DOM, no clock, no network: the same module runs under node for its tests.

export const FOLD_VERSION = 3;
export const DEFAULT_POLICY = {
  untouched: "default_pass", minEndorsers: 1, derivedSplit: "confirm", derivedMerge: "auto",
  approveWhileOthersUnfinished: "warn", wholeTrack: "combined", backgroundPlayed: "measured",
};
const TEXT_ACTS = ["accept", "propose", "flag"], CUT_ACTS = ["remove", "join", "keep"];
const TIDY = /[ \t\n\r\f\v 　]+([,.;:!?])/g, SPACE = /[ \t\n\r\f\v 　]+/g;

export const policyWithDefaults = policy => ({ ...DEFAULT_POLICY, ...(policy || {}) });

// JSON with sorted keys and no spaces: the same text Python's json.dumps(sort_keys=True) writes.
export function canon(value) {
  if (Array.isArray(value)) return `[${value.map(canon).join(",")}]`;
  if (value && typeof value === "object") return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${canon(value[key])}`).join(",")}}`;
  return JSON.stringify(value);
}

export function tokenCount(text) {
  const tidy = text.normalize("NFC").replace(TIDY, "$1").replace(SPACE, " ").trim();
  return tidy ? tidy.split(" ").length : 0;
}

const sorted = values => [...values].sort();
const unique = values => sorted(new Set(values));
// Python compares strings by code point; the default sort here compares UTF-16 units. Ids, keys and
// reviewer ids are ASCII, so the two orders agree.
const byActorThenEvent = (a, b) => (a.actor < b.actor ? -1 : a.actor > b.actor ? 1 : a.eventId < b.eventId ? -1 : a.eventId > b.eventId ? 1 : 0);

function status(positions, resolves, untouched = "untouched") {
  if (!positions.length) return { status: untouched, result: null, reason: null, resolvedBy: null };
  const valid = resolves.filter(r => r.result !== null && positions.every(p => p.result === r.result || r.covers.includes(p.eventId)));
  if (valid.length) {
    const results = unique(valid.map(r => r.result));
    if (results.length === 1) return { status: "resolved", result: results[0], reason: null, resolvedBy: unique(valid.map(r => r.actor))[0] };
    return { status: "pending", result: null, reason: "resolve_conflict", resolvedBy: null };
  }
  const results = new Set(positions.map(p => p.result));
  const only = results.size === 1 ? [...results][0] : null;
  if (results.size === 1 && only !== null && !only.startsWith("?")) return { status: "agreed", result: only, reason: null, resolvedBy: null };
  const perActor = new Map();
  for (const p of positions) perActor.set(p.actor, (perActor.get(p.actor) || new Set()).add(p.result));
  const reason = [...perActor.values()].some(found => found.size > 1) ? "self_conflict"
    : [...results].some(r => r !== null && r.startsWith("?")) ? "unknown_target"
      : results.has(null) && results.size === 1 ? "flag" : "disagree";
  return { status: "pending", result: null, reason, resolvedBy: null };
}

export function fold(table, records, policyInput) {
  if (table.kind === "track") return foldTrack(table, records, policyInput);
  if (table.kind === "fields") return foldFields(table, records, policyInput);
  const policy = policyWithDefaults(policyInput);
  const once = new Map();
  const order = (a, b) => (a.event.eventId < b.event.eventId ? -1 : a.event.eventId > b.event.eventId ? 1
    : (a.contentSha256 || "") < (b.contentSha256 || "") ? -1 : (a.contentSha256 || "") > (b.contentSha256 || "") ? 1 : 0);
  for (const r of [...records].sort(order)) {
    if (!once.has(r.event.eventId)) once.set(r.event.eventId, r); // the same event delivered twice is one event
  }
  records = [...once.values()];
  const counted = records.filter(r => r.actor);
  const byId = new Map(counted.map(r => [r.event.eventId, r]));
  const replaced = new Set(counted.flatMap(r => (r.event.replaces || []).map(target => `${target}\n${r.actor}`)));
  const live = counted.filter(r => !replaced.has(`${r.event.eventId}\n${r.actor}`));

  const sibling = new Map();
  for (const r of counted) {
    if (r.event.act !== "propose" || !r.resultKey) continue;
    const pair = `${r.event.subject.key}\n${r.event.text}`;
    if (!sibling.has(pair) || r.resultKey < sibling.get(pair)) sibling.set(pair, r.resultKey);
  }
  function resultOf(record) {
    const event = record.event;
    if (event.act === "propose") return record.resultKey || sibling.get(`${event.subject.key}\n${event.text}`) || `text:${event.text}`;
    if (event.act === "accept") {
      if (event.target === "base") return event.subject.key;
      const target = byId.get(event.target);
      return target && target.event.act === "propose" ? resultOf(target) : `?${event.target}`;
    }
    return null;
  }

  const textDirect = new Map(), textInherited = new Map(), cutDirect = new Map(), answers = new Map(), resolves = new Map(), proposals = new Map();
  const push = (map, key, value) => { if (!map.has(key)) map.set(key, []); map.get(key).push(value); };
  const worded = new Map();                          // every wording ever proposed for a key, taken back or not
  for (const r of counted) if (r.event.subject.type === "text" && r.event.act === "propose") push(worded, r.event.subject.key, [r, resultOf(r)]);
  for (const r of live) {
    const { subject: { type, key }, act } = r.event;
    if (type === "text" && TEXT_ACTS.includes(act)) {
      const result = resultOf(r);
      push(textDirect, key, [r, result]);
      if (act !== "flag" && result !== key) push(textInherited, result, r);
      if (act === "propose") push(proposals, key, [r, result]);
    } else if (type === "text" && CUT_ACTS.includes(act)) push(cutDirect, key, r);
    else if (act === "answer") push(answers, key, r);
    else if (act === "resolve" && (r.roles || []).some(role => role === "resolve" || role === "owner")) push(resolves, `${key}\n${r.event.dimension}`, r);
  }

  const rows = [], endorsing = new Set();
  for (const row of table.rows) {
    const key = row.key, lineage = row.lineage ?? null;
    const stances = [
      ...(textDirect.get(key) || []).map(([r, result]) => ({ actor: r.actor, act: r.event.act, eventId: r.event.eventId, result, inherited: false })),
      ...(textInherited.get(key) || []).map(r => ({ actor: r.actor, act: r.event.act, eventId: r.event.eventId, result: key, inherited: true })),
    ].sort(byActorThenEvent);
    let settled = (resolves.get(`${key}\ntext`) || []).map(r => {
      const target = (r.event.result || {}).target;
      const proposal = target !== "base" ? byId.get(target) : null;
      const result = target === "base" ? key : (proposal && proposal.event.act === "propose" ? resultOf(proposal) : null);
      return { actor: r.actor, result, covers: r.event.covers };
    });
    const untouched = { machine: "machine_changed", split: "derived", merged: "derived" }[(lineage || {}).kind] || "untouched";
    const text = status(stances, settled, untouched);
    if (text.result === null && ["untouched", "derived", "machine_changed"].includes(text.status)) text.result = key;
    const candidates = [{ result: key, text: row.text, base: true, proposalIds: [], by: unique(stances.filter(s => s.result === key).map(s => s.actor)) }];
    // The wordings on offer: every proposal that stands, and a withdrawn one that someone still agrees
    // with or that a ruling chose (an agreement or a ruling is a position for that wording, and the
    // wording is known), so a decided row always has its text.
    const standingFor = new Set([...stances.map(s => s.result), ...settled.map(s => s.result)]);
    const grouped = new Map();
    for (const [r, result] of proposals.get(key) || []) if (result !== key) push(grouped, result, r);
    for (const [r, result] of worded.get(key) || []) if (result !== key && standingFor.has(result) && !grouped.has(result)) push(grouped, result, r);
    for (const result of sorted(grouped.keys())) {
      const ids = sorted(grouped.get(result).map(r => r.event.eventId));
      candidates.push({ result, text: byId.get(ids[0]).event.text, base: false, proposalIds: ids,
        by: unique(stances.filter(s => s.result === result).map(s => s.actor)) });
    }
    const decided = text.status === "agreed" || text.status === "resolved";
    const chosen = decided ? candidates.find(c => c.result === text.result) : null;
    text.resultText = chosen ? chosen.text : null;
    text.endorsers = decided ? unique(stances.filter(s => s.result === text.result).map(s => s.actor)) : [];
    text.stances = stances;
    text.candidates = candidates;

    const explicit = (cutDirect.get(key) || []).map(r => ({ actor: r.actor, result: r.event.act, eventId: r.event.eventId, implicit: false }));
    const positions = [...explicit];
    if (explicit.some(p => p.result === "remove")) {
      const spoke = new Set(explicit.map(p => p.actor)), seen = new Set();
      for (const s of stances) {
        if (s.act === "flag" || spoke.has(s.actor) || seen.has(s.actor)) continue;
        seen.add(s.actor);
        positions.push({ actor: s.actor, result: "keep", eventId: s.eventId, implicit: true });
      }
    }
    positions.sort(byActorThenEvent);
    settled = (resolves.get(`${key}\ncut`) || []).map(r => {
      const value = (r.event.result || {}).cut;
      return { actor: r.actor, result: CUT_ACTS.includes(value) ? value : null, covers: r.event.covers };
    });
    const cut = status(positions, settled);
    if (cut.status === "untouched") cut.result = "keep";
    cut.by = cut.result ? unique(positions.filter(p => p.result === cut.result && !p.implicit).map(p => p.actor)) : [];
    cut.stances = positions;
    for (const s of stances) endorsing.add(s.actor);
    for (const p of explicit) endorsing.add(p.actor);
    rows.push({ id: row.id, key, text, cut, lineage, blocked: [] });
  }

  const spans = [];
  for (const span of table.spans || []) {
    const positions = (answers.get(span.key) || []).map(r => ({ actor: r.actor, result: canon(r.event.value), eventId: r.event.eventId })).sort(byActorThenEvent);
    const settled = (resolves.get(`${span.key}\nanswer`) || []).map(r => ({ actor: r.actor,
      result: r.event.result && "value" in r.event.result ? canon(r.event.result.value) : null, covers: r.event.covers }));
    const answer = status(positions, settled);
    answer.value = answer.result !== null ? JSON.parse(answer.result) : null;
    answer.by = answer.result !== null ? unique(positions.filter(p => p.result === answer.result).map(p => p.actor)) : [];
    answer.stances = positions;
    for (const p of positions) endorsing.add(p.actor);
    spans.push({ spanId: span.spanId, key: span.key, required: Boolean(span.required), answer, blocked: [] });
  }

  // ---- combinations the revise step would refuse, found before anyone approves
  const position = new Map(rows.map((row, index) => [row.id, index]));
  const cutOf = row => (row.cut.status !== "pending" ? row.cut.result : null);
  const conflicts = [];
  rows.forEach((row, index) => {
    if (cutOf(row) !== "join") return;
    if (index === 0) conflicts.push({ code: "join_first", rows: [row.id], spans: [] });
    else if (cutOf(rows[index - 1]) === "remove") conflicts.push({ code: "join_into_removed", rows: [rows[index - 1].id, row.id], spans: [] });
  });
  if (rows.length && !rows.some(row => cutOf(row) === "keep" || cutOf(row) === null)) conflicts.push({ code: "nothing_left", rows: [], spans: [] });
  (table.spans || []).forEach((span, at) => {
    if (spans[at].answer.value !== "confirmed" || span.kind !== "direct_quote" || !span.recutNeeded) return;
    for (const unit of span.recutUnitIds || []) {
      if (!position.has(unit)) continue;
      const row = rows[position.get(unit)], source = table.rows[position.get(unit)];
      if (source.wordCount === null || source.wordCount === undefined) continue;
      const text = row.text.status === "agreed" || row.text.status === "resolved" ? row.text.resultText : source.text;
      // the tool would cut the sentence first and then drop only its first piece
      if (cutOf(row) === "remove") conflicts.push({ code: "recut_removed", rows: [unit], spans: [span.spanId] });
      else if (tokenCount(text) !== source.wordCount) conflicts.push({ code: "recut_word_count", rows: [unit], spans: [span.spanId] });
    }
    for (const unit of span.recutMergeUnitIds || []) {
      if (!position.has(unit)) continue;
      const index = position.get(unit);
      if (cutOf(rows[index]) === "remove" || (index > 0 && cutOf(rows[index - 1]) === "remove")) {
        conflicts.push({ code: "recut_merge_removed", rows: index > 0 ? [rows[index - 1].id, unit] : [unit], spans: [span.spanId] });
      }
    }
  });
  const bySpan = new Map(spans.map(span => [span.spanId, span]));
  for (const conflict of conflicts) {
    for (const unit of conflict.rows) rows[position.get(unit)].blocked.push(conflict.code);
    for (const spanId of conflict.spans) bySpan.get(spanId).blocked.push(conflict.code);
  }

  // ---- what stands in the way of an approval, and what an approval would apply
  const listed = (code, units, spanIds = []) => (units.length || spanIds.length ? [{ code, rows: units, spans: spanIds }] : []);
  const settledCut = (row, value) => (row.cut.status === "agreed" || row.cut.status === "resolved") && row.cut.result === value;
  const removed = rows.filter(row => settledCut(row, "remove")).map(row => row.id);
  const joined = rows.filter(row => settledCut(row, "join")).map(row => row.id);
  const openRows = rows.filter(row => !removed.includes(row.id));
  const unconfirmed = openRows.filter(row => row.text.status === "derived"
    && policy[row.lineage.kind === "split" ? "derivedSplit" : "derivedMerge"] === "confirm").map(row => row.id);
  const blockers = [
    ...listed("pending_text", openRows.filter(row => row.text.status === "pending").map(row => row.id)),
    ...listed("machine_changed", openRows.filter(row => row.text.status === "machine_changed").map(row => row.id)),
    ...listed("pending_cut", rows.filter(row => row.cut.status === "pending").map(row => row.id)),
    ...listed("derived_unconfirmed", unconfirmed),
    ...listed("span_unanswered", [], spans.filter(span => span.required && span.answer.status === "untouched").map(span => span.spanId)),
    ...listed("span_pending", [], spans.filter(span => span.answer.status === "pending").map(span => span.spanId)),
    ...conflicts,
  ];
  const replace = {};
  for (const row of openRows) {
    if ((row.text.status === "agreed" || row.text.status === "resolved") && row.text.result !== row.key) replace[row.id] = row.text.resultText;
  }

  const people = new Map();
  for (const r of counted) {
    if (!people.has(r.actor)) people.set(r.actor, { actor: r.actor, name: r.actorName || r.actor, events: 0, lastAt: "", done: false });
    const person = people.get(r.actor), at = r.receivedAt || r.event.client.at;
    person.events += 1;
    if (at > person.lastAt) person.lastAt = at;
  }
  for (const r of live) if (r.event.act === "declare" && r.event.declare === "done") people.get(r.actor).done = true;
  const count = name => rows.filter(row => row.text.status === name).length;
  const scripture = {};
  for (const span of spans) if (span.answer.status === "agreed" || span.answer.status === "resolved") scripture[span.spanId] = span.answer.value;
  return {
    foldVersion: FOLD_VERSION, policy, eventCount: counted.length, uncounted: records.length - counted.length,
    rows, spans, conflicts, blockers, approvable: blockers.length === 0,
    edits: { replace, mergeWithPrevious: joined, drop: removed },
    scripture,
    participants: sorted(people.keys()).map(actor => people.get(actor)),
    counts: { rows: rows.length, untouched: count("untouched"), agreed: count("agreed"), resolved: count("resolved"), derived: count("derived"),
      pending: count("pending"), machineChanged: count("machine_changed"), removed: removed.length, joined: joined.length,
      replaced: Object.keys(replace).length,
      defaultPassed: rows.filter(row => row.text.status === "untouched" && row.cut.status === "untouched").length,
      reviewers: endorsing.size, participants: people.size },
  };
}

// ---- a dubbed track: what was heard, by whom, and which sentences are marked (fold_track in review_fold.py)
const WHOLE_TRACK_PERCENT = 98;

// The whole seconds a stretch [start, end) touches: [first, stop).
function seconds(start, end, total) {
  const first = Math.max(0, Math.floor(start));
  const last = Math.max(first + 1, Math.ceil(end));
  return { start: first, stop: total === undefined ? last : Math.min(total, last) };
}
const mark = (set, span) => { for (let s = span.start; s < span.stop; s += 1) set.add(s); };
const within = (set, span) => { for (let s = span.start; s < span.stop; s += 1) if (!set.has(s)) return false; return true; };
const join = (...sets) => { const out = new Set(); for (const set of sets) for (const value of set) out.add(value); return out; };
const numbers = values => [...values].sort((a, b) => a - b);

function people(counted, live) {
  const found = new Map();
  for (const r of counted) {
    if (!found.has(r.actor)) found.set(r.actor, { actor: r.actor, name: r.actorName || r.actor, events: 0, lastAt: "", done: false });
    const person = found.get(r.actor), at = r.receivedAt || r.event.client.at;
    person.events += 1;
    if (at > person.lastAt) person.lastAt = at;
  }
  for (const r of live) if (r.event.act === "declare" && r.event.declare === "done") found.get(r.actor).done = true;
  return sorted(found.keys()).map(actor => found.get(actor));
}

// A step made of a few answers: the kickoff choices, the checks after publishing. A field's key
// holds the value the page offered; when the offer changes, only that field is asked again.
export function foldFields(table, recordsInput, policyInput) {
  const policy = policyWithDefaults(policyInput);
  const once = new Map();
  const ordered = [...recordsInput].sort((a, b) => (a.event.eventId < b.event.eventId ? -1 : a.event.eventId > b.event.eventId ? 1
    : (a.contentSha256 || "") < (b.contentSha256 || "") ? -1 : (a.contentSha256 || "") > (b.contentSha256 || "") ? 1 : 0));
  for (const r of ordered) if (!once.has(r.event.eventId)) once.set(r.event.eventId, r);
  const records = [...once.values()];
  const counted = records.filter(r => r.actor);
  const replaced = new Set(counted.flatMap(r => (r.event.replaces || []).map(target => `${target}\n${r.actor}`)));
  const live = counted.filter(r => !replaced.has(`${r.event.eventId}\n${r.actor}`));

  const answers = new Map(), resolves = new Map();
  const push = (map, key, value) => { if (!map.has(key)) map.set(key, []); map.get(key).push(value); };
  for (const r of live) {
    const event = r.event;
    if (event.subject.type !== "field") continue;
    if (event.act === "answer") push(answers, event.subject.key, r);
    else if (event.act === "resolve" && (r.roles || []).some(role => role === "resolve" || role === "owner")) push(resolves, event.subject.key, r);
  }
  const answered = key => {
    const positions = (answers.get(key) || []).map(r => ({ actor: r.actor, result: canon(r.event.value), eventId: r.event.eventId })).sort(byActorThenEvent);
    const settled = (resolves.get(key) || []).map(r => ({ actor: r.actor,
      result: r.event.result && "value" in r.event.result ? canon(r.event.result.value) : null, covers: r.event.covers }));
    const answer = status(positions, settled);
    answer.value = answer.result !== null ? JSON.parse(answer.result) : null;
    answer.by = answer.result !== null ? unique(positions.filter(p => p.result === answer.result).map(p => p.actor)) : [];
    answer.stances = positions;
    return answer;
  };

  const takingPart = new Set();
  const fields = table.fields.map(field => {
    const answer = answered(field.key);
    for (const p of answer.stances) takingPart.add(p.actor);
    let earlier = null;
    if (answer.status === "untouched") {
      for (const key of field.earlierKeys || []) {   // newest first: the last offer somebody answered
        const old = answered(key);
        if (old.status === "untouched") continue;
        earlier = { key, status: old.status, value: old.value, by: old.by, actors: unique(old.stances.map(p => p.actor)) };
        break;
      }
    }
    const decided = answer.status === "agreed" || answer.status === "resolved";
    const offered = field.default === undefined ? null : field.default;
    return { id: field.id, key: field.key, required: Boolean(field.required), default: offered, changed: Boolean(field.changed), answer, earlier,
      value: decided ? answer.value : answer.status === "untouched" ? offered : null };
  });
  const listed = (code, ids) => (ids.length ? [{ code, fields: ids }] : []);
  const blockers = [
    ...listed("field_pending", fields.filter(f => f.answer.status === "pending").map(f => f.id)),
    ...listed("field_unanswered", fields.filter(f => f.required && f.answer.status === "untouched" && !f.earlier).map(f => f.id)),
    ...listed("field_changed", fields.filter(f => f.answer.status === "untouched" && f.earlier).map(f => f.id)),
  ];
  const tally = name => fields.filter(f => f.answer.status === name).length;
  return {
    foldVersion: FOLD_VERSION, policy, kind: "fields", eventCount: counted.length, uncounted: records.length - counted.length,
    fields, blockers, approvable: blockers.length === 0,
    answers: Object.fromEntries(fields.filter(f => f.answer.status !== "pending").map(f => [f.id, f.value])),
    participants: people(counted, live),
    counts: { fields: fields.length, untouched: tally("untouched"), agreed: tally("agreed"), resolved: tally("resolved"), pending: tally("pending"),
      changed: fields.filter(f => f.changed).length, reviewers: takingPart.size, participants: new Set(counted.map(r => r.actor)).size },
  };
}

export function foldTrack(table, recordsInput, policyInput) {
  const policy = policyWithDefaults(policyInput);
  const once = new Map();
  const ordered = [...recordsInput].sort((a, b) => (a.event.eventId < b.event.eventId ? -1 : a.event.eventId > b.event.eventId ? 1
    : (a.contentSha256 || "") < (b.contentSha256 || "") ? -1 : (a.contentSha256 || "") > (b.contentSha256 || "") ? 1 : 0));
  for (const r of ordered) if (!once.has(r.event.eventId)) once.set(r.event.eventId, r);
  const records = [...once.values()];
  const counted = records.filter(r => r.actor);
  const replaced = new Set(counted.flatMap(r => (r.event.replaces || []).map(target => `${target}\n${r.actor}`)));
  const live = counted.filter(r => !replaced.has(`${r.event.eventId}\n${r.actor}`));

  const track = table.track, rowsIn = table.rows;
  const total = Math.max(0, Math.ceil(track.seconds || 0));
  const spans = rowsIn.map(row => seconds(row.start, row.start + row.dur, total));
  const size = span => Math.max(0, span.stop - span.start);
  const earlier = new Map((table.earlier || []).filter(item => item.trackKey !== track.key).map(item => [item.trackKey, item.rows]));
  const dubKeys = new Set(rowsIn.map(row => row.dubKey));

  const here = new Map(), before = new Map(), clips = new Map(), bases = new Map(), rates = new Set();
  const buckets = (map, key) => { if (!map.has(key)) map.set(key, { normal: new Set(), other: new Set() }); return map.get(key); };
  const into = (map, key) => { if (!map.has(key)) map.set(key, new Set()); return map.get(key); };
  for (const r of live) {
    const event = r.event;
    if (event.act !== "listen") continue;
    const heard = event.listen, key = event.subject.key, actor = r.actor;
    if (heard.basis === "played_ranges" && policy.backgroundPlayed === "excluded") continue;
    if (dubKeys.has(key)) { into(clips, actor).add(key); continue; }
    let target, limit;
    if (key === track.key) { target = buckets(here, actor); limit = total; rates.add(Math.floor(heard.rate * 100 + 0.5) / 100); }
    else if (earlier.has(key)) target = buckets(before, `${actor}\n${key}`);
    else continue;
    into(bases, actor).add(heard.basis);
    mark(Math.abs(heard.rate - 1) < 0.01 ? target.normal : target.other, seconds(heard.from, heard.to, limit));
  }

  function carried(actors) {
    const atNormal = new Set(), atAny = new Set();
    for (const [key, oldRows] of earlier) {
      let normal = new Set(), anything = new Set();
      for (const actor of actors) {
        const found = before.get(`${actor}\n${key}`);
        if (found) { normal = join(normal, found.normal); anything = join(anything, found.normal, found.other); }
      }
      if (!anything.size) continue;
      for (const old of oldRows) {
        const span = seconds(old.start, old.start + old.dur);
        if (within(anything, span)) { atAny.add(old.dubKey); if (within(normal, span)) atNormal.add(old.dubKey); }
      }
    }
    return [atNormal, atAny];
  }

  function cover(actors) {
    let normal = new Set(), other = new Set(), clip = new Set();
    for (const actor of actors) {
      if (here.has(actor)) { normal = join(normal, here.get(actor).normal); other = join(other, here.get(actor).other); }
      if (clips.has(actor)) clip = join(clip, clips.get(actor));
    }
    const [carriedNormal, carriedAny] = carried(actors);
    const full = rowsIn.map((row, i) => (size(spans[i]) > 0 && within(normal, spans[i])) || carriedNormal.has(row.dubKey));
    const was = rowsIn.map(row => carriedNormal.has(row.dubKey));      // heard on an earlier track, not on this one
    const at1x = new Set(normal);
    rowsIn.forEach((row, i) => {
      if (was[i]) mark(at1x, spans[i]);
      // the pause next to a sentence heard on an earlier track was heard there too, when its neighbour was heard as well
      if (i + 1 < rowsIn.length && full[i] && full[i + 1] && (was[i] || was[i + 1])) mark(at1x, { start: spans[i].stop, stop: spans[i + 1].start });
    });
    if (rowsIn.length && was[0]) mark(at1x, { start: 0, stop: spans[0].start });
    if (rowsIn.length && was[rowsIn.length - 1]) mark(at1x, { start: spans[rowsIn.length - 1].stop, stop: total });
    const inside = set => new Set([...set].filter(s => s >= 0 && s < total));
    const anything = join(normal, other);
    const heard = rowsIn.map((row, i) => (size(spans[i]) > 0 && within(anything, spans[i])) || carriedAny.has(row.dubKey) || clip.has(row.dubKey));
    const seen = inside(at1x);
    return { at1x: seen, any: inside(join(seen, other)), heard, full };
  }

  const actors = unique([...here.keys(), ...clips.keys(), ...[...before.keys()].map(key => key.split("\n")[0])]);
  const alone = new Map(actors.map(actor => [actor, cover([actor])]));
  const together = cover(actors);
  const enough = set => total > 0 && set.size * 100 >= WHOLE_TRACK_PERCENT * total;
  const wholeAlone = actors.filter(actor => enough(alone.get(actor).at1x));
  const measuredWhole = wholeAlone.length > 0 || (policy.wholeTrack === "combined" && enough(together.at1x));
  const declared = unique(live.filter(r => r.event.act === "declare" && r.event.declare === "heard_elsewhere").map(r => r.actor));

  const dismissed = new Set();
  for (const r of live) {
    const event = r.event, roles = r.roles || [];
    if (event.act === "resolve" && event.dimension === "text" && (event.result || {}).issue === "dismiss" && (roles.includes("resolve") || roles.includes("owner"))) {
      for (const id of event.covers || []) dismissed.add(id);
    }
  }
  const marksByKey = new Map();
  for (const r of live) {
    const event = r.event;
    if (event.act === "issue" && event.subject.type === "text" && !dismissed.has(event.eventId)) {
      if (!marksByKey.has(event.subject.key)) marksByKey.set(event.subject.key, []);
      marksByKey.get(event.subject.key).push(r);
    }
  }

  const changedOnly = table.previousMode === "whole_track" || table.previousMode === "flagged_only";
  const rows = [], issueIds = [], marks = {}, missing = [];
  let required = 0;
  rowsIn.forEach((row, i) => {
    const found = (marksByKey.get(row.key) || []).map(r => {
      const value = r.event.value && typeof r.event.value === "object" && !Array.isArray(r.event.value) ? r.event.value : {};
      return { actor: r.actor, eventId: r.event.eventId, tags: unique((value.tags || []).map(String)), note: String(value.note || ""),
        // the sound was made again after the mark: it no longer blocks, and the page asks whether it still holds
        addressed: Boolean(value.dubKey) && value.dubKey !== row.dubKey };
    }).sort(byActorThenEvent);
    const open = found.filter(item => !item.addressed);
    if (open.length) {
      issueIds.push(row.id);
      marks[row.id] = { tags: unique(open.flatMap(item => item.tags)), note: open.map(item => item.note).filter(Boolean).join(" | ") };
    }
    const needed = Boolean(changedOnly ? row.changed : row.flagged);
    if (needed) { required += 1; if (!together.heard[i]) missing.push(row.id); }
    rows.push({ id: row.id, key: row.key, dubKey: row.dubKey, heard: together.heard[i], heardBy: actors.filter(actor => alone.get(actor).heard[i]),
      heardAt1x: together.full[i], required: needed, issues: found, issue: open.length ? "open" : found.length ? "addressed" : null });
  });

  let mode, basis = "measured";
  if (measuredWhole) mode = "whole_track";
  else if (declared.length) { mode = "whole_track"; basis = "declared"; }
  else if (!missing.length) mode = changedOnly ? "changed_only" : "flagged_only";
  else mode = "partial";
  let best = together.at1x;
  if (policy.wholeTrack !== "combined" && actors.length) {
    best = alone.get(actors[0]).at1x;
    for (const actor of actors) if (alone.get(actor).at1x.size > best.size) best = alone.get(actor).at1x;
  }
  const listening = {
    trackSeconds: total, heardSecondsAt1x: best.size, heardSecondsAnySpeed: together.any.size, combinedSecondsAt1x: together.at1x.size,
    mode, basis,
    // "combined": the 98% is several reviewers' listening put together and none of them reached it alone
    scope: measuredWhole ? (wholeAlone.length ? "single" : "combined") : null,
    wholeTrackAlone: wholeAlone, declaredBy: declared,
    requiredSet: changedOnly ? "changed" : "flagged", flaggedSentences: required, flaggedUnheard: missing.length, missing,
    heardSentences: rows.filter(row => row.heard).length, playbackRates: numbers(rates),
    earlierMode: changedOnly ? table.previousMode : null,
    reviewers: actors.map(actor => ({ actor, secondsAt1x: alone.get(actor).at1x.size, secondsAnySpeed: alone.get(actor).any.size,
      sentencesHeard: alone.get(actor).heard.filter(Boolean).length,
      measuredBy: unique([...(bases.get(actor) || []), ...(clips.has(actor) && clips.get(actor).size ? ["clip"] : [])]) })),
  };
  const blockers = [
    ...(issueIds.length ? [{ code: "issues_open", rows: issueIds, spans: [] }] : []),
    ...(mode === "partial" ? [{ code: "listening_partial", rows: missing, spans: [] }] : []),
  ];
  const participants = people(counted, live);
  return {
    foldVersion: FOLD_VERSION, kind: "track", policy, eventCount: counted.length, uncounted: records.length - counted.length,
    rows, listening, issueIds, marks, blockers, approvable: blockers.length === 0, participants,
    counts: { rows: rows.length, issues: issueIds.length, addressed: rows.filter(row => row.issue === "addressed").length,
      heard: listening.heardSentences, listeners: actors.length, participants: participants.length },
  };
}
