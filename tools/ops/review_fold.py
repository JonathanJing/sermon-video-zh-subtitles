#!/usr/bin/env python3
"""The shared review state: a pure function of a table and a set of review events.

    fold(table, records, policy) -> state

Same inputs, same output, on any machine and for any order or repetition of the records. Nothing
here reads a clock, a file or the network. apps/review-web/fold.mjs is the same function for the
page; both are pinned by tests/fixtures/review-fold/ and compared output for output by
tests/test_review_fold.py. Any change to the rules raises FOLD_VERSION in both files and in the
fixtures. The Mac's copy is the authority: a page that disagrees gets its decision back with the
differences, it cannot approve anything by itself.

Rules: docs/design/multi-reviewer-review-events.zh.md, sections 3.2 to 3.7. In short:

  - a reviewer's position is each of their events that no later event of theirs replaces
  - a position on a wording points at a result (the base text, or a proposed text); a position
    follows its result: once a proposal is applied, its endorsers stand behind the new sentence
  - nobody acted: untouched (passes by default, and is counted as that)
    all positions name one result: agreed; they differ, or someone flagged it: pending
    a resolver settled exactly the positions that differ: resolved
  - some combinations cannot be applied even though each sentence is settled; those are table
    conflicts and block the approval like a pending sentence

A track step (table kind "track") has its own rules, in fold_track: what was listened to is a
union of facts, never a position; a problem mark stands until its author takes it back, a
resolver dismisses it, or the sentence is dubbed again.

Standard library only.
"""
from __future__ import annotations

import json
import re
import unicodedata

FOLD_VERSION = 3
DEFAULT_POLICY = {
    "untouched": "default_pass",                # sentences nobody acted on pass by default
    "minEndorsers": 1,
    "derivedSplit": "confirm",                  # pieces of a verse cut need one confirmation
    "derivedMerge": "auto",
    "approveWhileOthersUnfinished": "warn",     # or "block"
    "wholeTrack": "combined",                   # several reviewers' 1x listening adds up; or "single"
    "backgroundPlayed": "measured",             # ranges the browser recorded while locked count; or "excluded"
}
TEXT_ACTS, CUT_ACTS = ("accept", "propose", "flag"), ("remove", "join", "keep")
_TIDY = re.compile(r"[ \t\n\r\f\v 　]+([,.;:!?])")
_SPACE = re.compile(r"[ \t\n\r\f\v 　]+")


def policy_with_defaults(policy: dict | None) -> dict:
    return {**DEFAULT_POLICY, **(policy or {})}


def canon(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def token_count(text: str) -> int:
    text = _SPACE.sub(" ", _TIDY.sub(r"\1", unicodedata.normalize("NFC", text))).strip()
    return len(text.split(" ")) if text else 0


def _status(positions: list[dict], resolves: list[dict], untouched: str = "untouched") -> dict:
    """positions: [{actor, eventId, result}] where result None is a flag. resolves: [{actor, result, covers}]."""
    if not positions:
        return {"status": untouched, "result": None, "reason": None, "resolvedBy": None}
    valid = [r for r in resolves if r["result"] is not None
             and all(p["eventId"] in r["covers"] for p in positions if p["result"] != r["result"])]
    if valid:
        results = sorted({r["result"] for r in valid})
        if len(results) == 1:
            return {"status": "resolved", "result": results[0], "reason": None, "resolvedBy": sorted({r["actor"] for r in valid})[0]}
        return {"status": "pending", "result": None, "reason": "resolve_conflict", "resolvedBy": None}
    results = {p["result"] for p in positions}
    if len(results) == 1 and None not in results and not next(iter(results)).startswith("?"):
        return {"status": "agreed", "result": next(iter(results)), "reason": None, "resolvedBy": None}
    per_actor: dict[str, set] = {}
    for p in positions:
        per_actor.setdefault(p["actor"], set()).add(p["result"])
    reason = ("self_conflict" if any(len(found) > 1 for found in per_actor.values())
              else "unknown_target" if any(r is not None and r.startswith("?") for r in results)
              else "flag" if None in results and len(results) == 1 else "disagree")
    return {"status": "pending", "result": None, "reason": reason, "resolvedBy": None}


def fold(table: dict, records: list[dict], policy: dict | None = None) -> dict:
    if table.get("kind") == "track":
        return fold_track(table, records, policy)
    if table.get("kind") == "fields":
        return fold_fields(table, records, policy)
    policy = policy_with_defaults(policy)
    unique: dict[str, dict] = {}
    for r in sorted(records, key=lambda r: (r["event"]["eventId"], r.get("contentSha256") or "")):
        unique.setdefault(r["event"]["eventId"], r)  # the same event delivered twice is one event
    records = list(unique.values())
    counted = [r for r in records if r.get("actor")]
    by_id = {r["event"]["eventId"]: r for r in counted}
    replaced = {(target, r["actor"]) for r in counted for target in r["event"].get("replaces") or []}
    live = [r for r in counted if (r["event"]["eventId"], r["actor"]) not in replaced]

    sibling: dict[tuple, str] = {}
    for r in counted:
        event = r["event"]
        if event["act"] == "propose" and r.get("resultKey"):
            pair = (event["subject"]["key"], event["text"])
            sibling[pair] = min(sibling.get(pair, r["resultKey"]), r["resultKey"])

    def result_of(record: dict):
        event = record["event"]
        if event["act"] == "propose":
            return record.get("resultKey") or sibling.get((event["subject"]["key"], event["text"])) or "text:" + event["text"]
        if event["act"] == "accept":
            if event["target"] == "base":
                return event["subject"]["key"]
            target = by_id.get(event["target"])
            return result_of(target) if target and target["event"]["act"] == "propose" else "?" + event["target"]
        return None

    text_direct, text_inherited, cut_direct, answers, resolves, proposals = {}, {}, {}, {}, {}, {}
    worded: dict[str, list] = {}                       # every wording ever proposed for a key, taken back or not
    for r in counted:
        if r["event"]["subject"]["type"] == "text" and r["event"]["act"] == "propose":
            worded.setdefault(r["event"]["subject"]["key"], []).append((r, result_of(r)))
    for r in live:
        event = r["event"]
        kind, key, act = event["subject"]["type"], event["subject"]["key"], event["act"]
        if kind == "text" and act in TEXT_ACTS:
            result = result_of(r)
            text_direct.setdefault(key, []).append((r, result))
            if act != "flag" and result != key:
                text_inherited.setdefault(result, []).append(r)
            if act == "propose":
                proposals.setdefault(key, []).append((r, result))
        elif kind == "text" and act in CUT_ACTS:
            cut_direct.setdefault(key, []).append(r)
        elif act == "answer":
            answers.setdefault(key, []).append(r)
        elif act == "resolve" and ({"resolve", "owner"} & set(r.get("roles") or [])):
            resolves.setdefault((key, event["dimension"]), []).append(r)

    rows, endorsing = [], set()
    for row in table["rows"]:
        key, lineage = row["key"], row.get("lineage")
        stances = [{"actor": r["actor"], "act": r["event"]["act"], "eventId": r["event"]["eventId"], "result": result, "inherited": False}
                   for r, result in text_direct.get(key, [])]
        stances += [{"actor": r["actor"], "act": r["event"]["act"], "eventId": r["event"]["eventId"], "result": key, "inherited": True}
                    for r in text_inherited.get(key, [])]
        stances.sort(key=lambda s: (s["actor"], s["eventId"]))
        settled = []
        for r in resolves.get((key, "text"), []):
            target = (r["event"]["result"] or {}).get("target")
            proposal = by_id.get(target) if target != "base" else None
            result = key if target == "base" else (result_of(proposal) if proposal and proposal["event"]["act"] == "propose" else None)
            settled.append({"actor": r["actor"], "result": result, "covers": r["event"]["covers"]})
        untouched = {"machine": "machine_changed", "split": "derived", "merged": "derived"}.get((lineage or {}).get("kind"), "untouched")
        text = _status(stances, settled, untouched)
        if text["result"] is None and text["status"] in ("untouched", "derived", "machine_changed"):
            text["result"] = key
        candidates = [{"result": key, "text": row["text"], "base": True, "proposalIds": [],
                       "by": sorted({s["actor"] for s in stances if s["result"] == key})}]
        # The wordings on offer: every proposal that stands, and a withdrawn one that someone still agrees
        # with or that a ruling chose (an agreement or a ruling is a position for that wording, and the
        # wording is known), so a decided row always has its text.
        standing_for = {s["result"] for s in stances} | {s["result"] for s in settled}
        grouped: dict[str, list] = {}
        for r, result in proposals.get(key, []):
            if result != key:
                grouped.setdefault(result, []).append(r)
        for r, result in worded.get(key, []):
            if result != key and result in standing_for and result not in grouped:
                grouped.setdefault(result, []).append(r)
        for result in sorted(grouped):
            ids = sorted(r["event"]["eventId"] for r in grouped[result])
            candidates.append({"result": result, "text": by_id[ids[0]]["event"]["text"], "base": False, "proposalIds": ids,
                               "by": sorted({s["actor"] for s in stances if s["result"] == result})})
        decided = text["status"] in ("agreed", "resolved")
        text["resultText"] = next((c["text"] for c in candidates if c["result"] == text["result"]), None) if decided else None
        text["endorsers"] = sorted({s["actor"] for s in stances if s["result"] == text["result"]}) if decided else []
        text["stances"], text["candidates"] = stances, candidates

        explicit = [{"actor": r["actor"], "result": r["event"]["act"], "eventId": r["event"]["eventId"], "implicit": False}
                    for r in cut_direct.get(key, [])]
        positions = list(explicit)
        if any(p["result"] == "remove" for p in explicit):
            spoke = {p["actor"] for p in explicit}
            seen = set()
            for s in stances:
                if s["act"] != "flag" and s["actor"] not in spoke and s["actor"] not in seen:
                    seen.add(s["actor"])
                    positions.append({"actor": s["actor"], "result": "keep", "eventId": s["eventId"], "implicit": True})
        positions.sort(key=lambda p: (p["actor"], p["eventId"]))
        settled = [{"actor": r["actor"], "result": (r["event"]["result"] or {}).get("cut") if (r["event"]["result"] or {}).get("cut") in CUT_ACTS else None,
                    "covers": r["event"]["covers"]} for r in resolves.get((key, "cut"), [])]
        cut = _status(positions, settled)
        if cut["status"] == "untouched":
            cut["result"] = "keep"
        cut["by"] = sorted({p["actor"] for p in positions if p["result"] == cut["result"] and not p["implicit"]}) if cut["result"] else []
        cut["stances"] = positions
        endorsing |= {s["actor"] for s in stances} | {p["actor"] for p in explicit}
        rows.append({"id": row["id"], "key": key, "text": text, "cut": cut, "lineage": lineage, "blocked": []})

    spans = []
    for span in table.get("spans") or []:
        positions = sorted(({"actor": r["actor"], "result": canon(r["event"]["value"]), "eventId": r["event"]["eventId"]}
                            for r in answers.get(span["key"], [])), key=lambda p: (p["actor"], p["eventId"]))
        settled = [{"actor": r["actor"], "result": canon(r["event"]["result"]["value"]) if "value" in (r["event"]["result"] or {}) else None,
                    "covers": r["event"]["covers"]} for r in resolves.get((span["key"], "answer"), [])]
        answer = _status(positions, settled)
        answer["value"] = json.loads(answer["result"]) if answer["result"] is not None else None
        answer["by"] = sorted({p["actor"] for p in positions if p["result"] == answer["result"]}) if answer["result"] is not None else []
        answer["stances"] = positions
        endorsing |= {p["actor"] for p in positions}
        spans.append({"spanId": span["spanId"], "key": span["key"], "required": bool(span.get("required")), "answer": answer, "blocked": []})

    # ---- combinations the revise step would refuse, found before anyone approves
    position = {row["id"]: index for index, row in enumerate(rows)}
    cut_of = lambda row: row["cut"]["result"] if row["cut"]["status"] != "pending" else None
    conflicts = []
    for index, row in enumerate(rows):
        if cut_of(row) == "join":
            if index == 0:
                conflicts.append({"code": "join_first", "rows": [row["id"]], "spans": []})
            elif cut_of(rows[index - 1]) == "remove":
                conflicts.append({"code": "join_into_removed", "rows": [rows[index - 1]["id"], row["id"]], "spans": []})
    if rows and not any(cut_of(row) in ("keep", None) for row in rows):
        conflicts.append({"code": "nothing_left", "rows": [], "spans": []})
    for span, folded in zip(table.get("spans") or [], spans):
        if folded["answer"]["value"] != "confirmed" or span.get("kind") != "direct_quote" or not span.get("recutNeeded"):
            continue
        for unit in span.get("recutUnitIds") or []:
            row, source = (rows[position[unit]], table["rows"][position[unit]]) if unit in position else (None, None)
            if row is None or source.get("wordCount") is None:
                continue
            text = row["text"]["resultText"] if row["text"]["status"] in ("agreed", "resolved") else source["text"]
            if cut_of(row) == "remove":
                # the tool would cut the sentence first and then drop only its first piece
                conflicts.append({"code": "recut_removed", "rows": [unit], "spans": [span["spanId"]]})
            elif token_count(text) != source["wordCount"]:
                conflicts.append({"code": "recut_word_count", "rows": [unit], "spans": [span["spanId"]]})
        for unit in span.get("recutMergeUnitIds") or []:
            if unit not in position:
                continue
            index = position[unit]
            if cut_of(rows[index]) == "remove" or (index > 0 and cut_of(rows[index - 1]) == "remove"):
                conflicts.append({"code": "recut_merge_removed", "rows": [rows[index - 1]["id"], unit] if index > 0 else [unit], "spans": [span["spanId"]]})
    by_span = {span["spanId"]: span for span in spans}
    for conflict in conflicts:
        for unit in conflict["rows"]:
            rows[position[unit]]["blocked"].append(conflict["code"])
        for span_id in conflict["spans"]:
            by_span[span_id]["blocked"].append(conflict["code"])

    # ---- what stands in the way of an approval, and what an approval would apply
    def listed(code: str, units: list, span_ids: list | None = None) -> list:
        return [{"code": code, "rows": units, "spans": span_ids or []}] if units or span_ids else []

    removed = [row["id"] for row in rows if row["cut"]["status"] in ("agreed", "resolved") and row["cut"]["result"] == "remove"]
    joined = [row["id"] for row in rows if row["cut"]["status"] in ("agreed", "resolved") and row["cut"]["result"] == "join"]
    open_rows = [row for row in rows if row["id"] not in removed]
    unconfirmed = [row["id"] for row in open_rows if row["text"]["status"] == "derived"
                   and policy["derivedSplit" if row["lineage"]["kind"] == "split" else "derivedMerge"] == "confirm"]
    blockers = (listed("pending_text", [row["id"] for row in open_rows if row["text"]["status"] == "pending"])
                + listed("machine_changed", [row["id"] for row in open_rows if row["text"]["status"] == "machine_changed"])
                + listed("pending_cut", [row["id"] for row in rows if row["cut"]["status"] == "pending"])
                + listed("derived_unconfirmed", unconfirmed)
                + listed("span_unanswered", [], [span["spanId"] for span in spans if span["required"] and span["answer"]["status"] == "untouched"])
                + listed("span_pending", [], [span["spanId"] for span in spans if span["answer"]["status"] == "pending"])
                + conflicts)
    replace = {row["id"]: row["text"]["resultText"] for row in open_rows
               if row["text"]["status"] in ("agreed", "resolved") and row["text"]["result"] != row["key"]}

    people: dict[str, dict] = {}
    for r in counted:
        person = people.setdefault(r["actor"], {"actor": r["actor"], "name": r.get("actorName") or r["actor"], "events": 0, "lastAt": "", "done": False})
        person["events"] += 1
        person["lastAt"] = max(person["lastAt"], r.get("receivedAt") or r["event"]["client"]["at"])
    for r in live:
        if r["event"]["act"] == "declare" and r["event"].get("declare") == "done":
            people[r["actor"]]["done"] = True
    statuses = [row["text"]["status"] for row in rows]
    return {
        "foldVersion": FOLD_VERSION, "policy": policy, "eventCount": len(counted), "uncounted": len(records) - len(counted),
        "rows": rows, "spans": spans, "conflicts": conflicts, "blockers": blockers, "approvable": not blockers,
        "edits": {"replace": replace, "mergeWithPrevious": joined, "drop": removed},
        "scripture": {span["spanId"]: span["answer"]["value"] for span in spans if span["answer"]["status"] in ("agreed", "resolved")},
        "participants": [people[actor] for actor in sorted(people)],
        "counts": {"rows": len(rows), **{name: statuses.count(status) for name, status in (
            ("untouched", "untouched"), ("agreed", "agreed"), ("resolved", "resolved"), ("derived", "derived"),
            ("pending", "pending"), ("machineChanged", "machine_changed"))},
            "removed": len(removed), "joined": len(joined), "replaced": len(replace),
            "defaultPassed": sum(1 for row in rows if row["text"]["status"] == "untouched" and row["cut"]["status"] == "untouched"),
            "reviewers": len(endorsing), "participants": len(people)},
    }


# ---- a step made of a few answers: the kickoff choices, the checks after publishing
def fold_fields(table: dict, records: list[dict], policy: dict | None = None) -> dict:
    """table: {kind, fields: [{id, key, default, required, changed, earlierKeys}]}

    A field's key holds the value the page offered, so an answer is an answer to that offer. When
    the offer changes, the field has a new key and nobody has answered it: the other fields keep
    their answers, and this one is asked again when someone had answered the earlier offer
    (`earlier` carries that answer, for the page to fill in). A field nobody answered takes the
    offered value. Values are compared as canonical JSON."""
    policy = policy_with_defaults(policy)
    unique: dict[str, dict] = {}
    for r in sorted(records, key=lambda r: (r["event"]["eventId"], r.get("contentSha256") or "")):
        unique.setdefault(r["event"]["eventId"], r)
    records = list(unique.values())
    counted = [r for r in records if r.get("actor")]
    replaced = {(target, r["actor"]) for r in counted for target in r["event"].get("replaces") or []}
    live = [r for r in counted if (r["event"]["eventId"], r["actor"]) not in replaced]

    answers, resolves = {}, {}
    for r in live:
        event = r["event"]
        if event["subject"]["type"] != "field":
            continue
        if event["act"] == "answer":
            answers.setdefault(event["subject"]["key"], []).append(r)
        elif event["act"] == "resolve" and ({"resolve", "owner"} & set(r.get("roles") or [])):
            resolves.setdefault(event["subject"]["key"], []).append(r)

    def answered(key: str) -> dict:
        positions = sorted(({"actor": r["actor"], "result": canon(r["event"]["value"]), "eventId": r["event"]["eventId"]}
                            for r in answers.get(key, [])), key=lambda p: (p["actor"], p["eventId"]))
        settled = [{"actor": r["actor"], "result": canon(r["event"]["result"]["value"]) if "value" in (r["event"]["result"] or {}) else None,
                    "covers": r["event"]["covers"]} for r in resolves.get(key, [])]
        answer = _status(positions, settled)
        answer["value"] = json.loads(answer["result"]) if answer["result"] is not None else None
        answer["by"] = sorted({p["actor"] for p in positions if p["result"] == answer["result"]}) if answer["result"] is not None else []
        answer["stances"] = positions
        return answer

    fields, taking_part = [], set()
    for field in table["fields"]:
        answer = answered(field["key"])
        taking_part |= {p["actor"] for p in answer["stances"]}
        earlier = None
        if answer["status"] == "untouched":
            for key in field.get("earlierKeys") or []:       # newest first: the last offer somebody answered
                old = answered(key)
                if old["status"] != "untouched":
                    earlier = {"key": key, "status": old["status"], "value": old["value"], "by": old["by"],
                               "actors": sorted({p["actor"] for p in old["stances"]})}
                    break
        decided = answer["status"] in ("agreed", "resolved")
        fields.append({"id": field["id"], "key": field["key"], "required": bool(field.get("required")), "default": field.get("default"),
                       "changed": bool(field.get("changed")), "answer": answer, "earlier": earlier,
                       "value": answer["value"] if decided else field.get("default") if answer["status"] == "untouched" else None})

    def listed(code: str, ids: list) -> list:
        return [{"code": code, "fields": ids}] if ids else []

    blockers = (listed("field_pending", [f["id"] for f in fields if f["answer"]["status"] == "pending"])
                + listed("field_unanswered", [f["id"] for f in fields if f["required"] and f["answer"]["status"] == "untouched" and not f["earlier"]])
                + listed("field_changed", [f["id"] for f in fields if f["answer"]["status"] == "untouched" and f["earlier"]]))
    statuses = [f["answer"]["status"] for f in fields]
    return {
        "foldVersion": FOLD_VERSION, "policy": policy, "kind": "fields", "eventCount": len(counted), "uncounted": len(records) - len(counted),
        "fields": fields, "blockers": blockers, "approvable": not blockers,
        "answers": {f["id"]: f["value"] for f in fields if f["answer"]["status"] != "pending"},
        "participants": _people(counted, live),
        "counts": {"fields": len(fields), "untouched": statuses.count("untouched"), "agreed": statuses.count("agreed"),
                   "resolved": statuses.count("resolved"), "pending": statuses.count("pending"),
                   "changed": sum(1 for f in fields if f["changed"]), "reviewers": len(taking_part), "participants": len({r["actor"] for r in counted})},
    }


# ---- a dubbed track: what was heard, by whom, and which sentences are marked
WHOLE_TRACK_PERCENT = 98


def _seconds(start: float, end: float, total: int | None = None) -> range:
    """The whole seconds a stretch [start, end) touches, as the page has always counted them."""
    first = max(0, int(start // 1))
    last = max(first + 1, int(-(-end // 1)))
    return range(first, last if total is None else min(total, last))


def _people(counted: list[dict], live: list[dict]) -> list[dict]:
    people: dict[str, dict] = {}
    for r in counted:
        person = people.setdefault(r["actor"], {"actor": r["actor"], "name": r.get("actorName") or r["actor"], "events": 0, "lastAt": "", "done": False})
        person["events"] += 1
        person["lastAt"] = max(person["lastAt"], r.get("receivedAt") or r["event"]["client"]["at"])
    for r in live:
        if r["event"]["act"] == "declare" and r["event"].get("declare") == "done":
            people[r["actor"]]["done"] = True
    return [people[actor] for actor in sorted(people)]


def fold_track(table: dict, records: list[dict], policy: dict | None = None) -> dict:
    """table: {kind, track: {key, seconds}, rows: [{id, key, dubKey, start, dur, flagged, changed}],
               earlier: [{trackKey, rows: [{dubKey, start, dur}]}], previousMode}

    Listening adds up. A second of this track counts as heard at 1x when someone played it at 1x
    on this track, or it lies in a sentence whose audio is unchanged and was heard in full at 1x
    on an earlier version of the track, or in the pause between two sentences heard that way.
    With policy wholeTrack "combined" the reviewers' seconds are joined before the 98% is taken;
    the result says whether anyone reached it alone, so nobody is recorded as having heard a
    whole track they did not. Listening on this track counts exactly the seconds played."""
    policy = policy_with_defaults(policy)
    unique: dict[str, dict] = {}
    for r in sorted(records, key=lambda r: (r["event"]["eventId"], r.get("contentSha256") or "")):
        unique.setdefault(r["event"]["eventId"], r)
    records = list(unique.values())
    counted = [r for r in records if r.get("actor")]
    replaced = {(target, r["actor"]) for r in counted for target in r["event"].get("replaces") or []}
    live = [r for r in counted if (r["event"]["eventId"], r["actor"]) not in replaced]

    track, rows_in = table["track"], table["rows"]
    total = max(0, int(-(-(track.get("seconds") or 0) // 1)))
    spans = [_seconds(row["start"], row["start"] + row["dur"], total) for row in rows_in]
    earlier = {item["trackKey"]: item["rows"] for item in table.get("earlier") or [] if item["trackKey"] != track["key"]}
    dub_keys = {row["dubKey"] for row in rows_in}

    here: dict[str, dict] = {}                              # actor -> {"normal": seconds, "other": seconds} on this track
    before: dict[tuple, dict] = {}                          # (actor, earlier track) -> the same on that track
    clips: dict[str, set] = {}                              # actor -> dub keys played on their own
    bases: dict[str, set] = {}
    rates: set = set()
    for r in live:
        event = r["event"]
        if event["act"] != "listen":
            continue
        heard, key, actor = event["listen"], event["subject"]["key"], r["actor"]
        if heard["basis"] == "played_ranges" and policy["backgroundPlayed"] == "excluded":
            continue
        if key in dub_keys:
            clips.setdefault(actor, set()).add(key)
            continue
        if key == track["key"]:
            buckets, limit = here.setdefault(actor, {"normal": set(), "other": set()}), total
            rates.add(int((heard["rate"] * 100 + 0.5) // 1) / 100)
        elif key in earlier:
            buckets, limit = before.setdefault((actor, key), {"normal": set(), "other": set()}), None
        else:
            continue                                        # a track or a clip no version of this step has
        bases.setdefault(actor, set()).add(heard["basis"])
        buckets["normal" if abs(heard["rate"] - 1) < 0.01 else "other"].update(_seconds(heard["from"], heard["to"], limit))

    def carried(actors: list[str]) -> tuple[set, set]:
        """Dub keys heard in full on an earlier track by these reviewers together: (at 1x, at any speed)."""
        at_normal, at_any = set(), set()
        for key, old_rows in earlier.items():
            normal, anything = set(), set()
            for actor in actors:
                buckets = before.get((actor, key))
                if buckets:
                    normal |= buckets["normal"]
                    anything |= buckets["normal"] | buckets["other"]
            if not anything:
                continue
            for old in old_rows:
                seconds = _seconds(old["start"], old["start"] + old["dur"])
                if all(s in anything for s in seconds):
                    at_any.add(old["dubKey"])
                    if all(s in normal for s in seconds):
                        at_normal.add(old["dubKey"])
        return at_normal, at_any

    def cover(actors: list[str]) -> dict:
        normal, other = set(), set()
        for actor in actors:
            normal |= here.get(actor, {}).get("normal", set())
            other |= here.get(actor, {}).get("other", set())
        carried_normal, carried_any = carried(actors)
        clip = set().union(*(clips.get(actor, set()) for actor in actors)) if actors else set()
        full = [bool(spans[i]) and (all(s in normal for s in spans[i]) or row["dubKey"] in carried_normal) for i, row in enumerate(rows_in)]
        was = [row["dubKey"] in carried_normal for row in rows_in]      # heard on an earlier track, not on this one
        seconds = set(normal)
        for i, row in enumerate(rows_in):
            if was[i]:
                seconds.update(spans[i])
            # the pause next to a sentence heard on an earlier track was heard there too, when its neighbour was heard as well
            if i + 1 < len(rows_in) and full[i] and full[i + 1] and (was[i] or was[i + 1]):
                seconds.update(range(spans[i].stop, spans[i + 1].start))
        if rows_in and was[0]:
            seconds.update(range(0, spans[0].start))
        if rows_in and was[-1]:
            seconds.update(range(spans[-1].stop, total))
        seconds = {s for s in seconds if 0 <= s < total}
        anything = normal | other
        heard = [bool(spans[i]) and all(s in anything for s in spans[i]) or row["dubKey"] in carried_any or row["dubKey"] in clip
                 for i, row in enumerate(rows_in)]
        return {"at1x": seconds, "any": {s for s in seconds | other if 0 <= s < total}, "heard": heard, "full": full}

    actors = sorted(set(here) | set(clips) | {actor for actor, _ in before})
    alone = {actor: cover([actor]) for actor in actors}
    together = cover(actors)
    enough = lambda seconds: total > 0 and len(seconds) * 100 >= WHOLE_TRACK_PERCENT * total
    whole_alone = [actor for actor in actors if enough(alone[actor]["at1x"])]
    measured_whole = bool(whole_alone) or (policy["wholeTrack"] == "combined" and enough(together["at1x"]))
    declared = sorted({r["actor"] for r in live if r["event"]["act"] == "declare" and r["event"].get("declare") == "heard_elsewhere"})

    # ---- problem marks
    dismissed = set()
    for r in live:
        event = r["event"]
        if event["act"] == "resolve" and event.get("dimension") == "text" and (event.get("result") or {}).get("issue") == "dismiss" \
                and ({"resolve", "owner"} & set(r.get("roles") or [])):
            dismissed.update(event.get("covers") or [])
    marks_by_key: dict[str, list] = {}
    for r in live:
        event = r["event"]
        if event["act"] == "issue" and event["subject"]["type"] == "text" and event["eventId"] not in dismissed:
            marks_by_key.setdefault(event["subject"]["key"], []).append(r)

    changed_only = table.get("previousMode") in ("whole_track", "flagged_only")
    rows, issue_ids, marks, missing, required = [], [], {}, [], 0
    for i, row in enumerate(rows_in):
        found = []
        for r in sorted(marks_by_key.get(row["key"], []), key=lambda r: (r["actor"], r["event"]["eventId"])):
            value = r["event"]["value"] if isinstance(r["event"].get("value"), dict) else {}
            found.append({"actor": r["actor"], "eventId": r["event"]["eventId"], "tags": sorted({str(tag) for tag in value.get("tags") or []}),
                          "note": str(value.get("note") or ""),
                          # the sound was made again after the mark: it no longer blocks, and the page asks whether it still holds
                          "addressed": bool(value.get("dubKey")) and value["dubKey"] != row["dubKey"]})
        open_marks = [mark for mark in found if not mark["addressed"]]
        if open_marks:
            issue_ids.append(row["id"])
            notes = [mark["note"] for mark in open_marks if mark["note"]]
            marks[row["id"]] = {"tags": sorted({tag for mark in open_marks for tag in mark["tags"]}), "note": " | ".join(notes)}
        heard_by = [actor for actor in actors if alone[actor]["heard"][i]]
        needed = bool(row.get("changed")) if changed_only else bool(row.get("flagged"))
        if needed:
            required += 1
            if not together["heard"][i]:
                missing.append(row["id"])
        rows.append({"id": row["id"], "key": row["key"], "dubKey": row["dubKey"], "heard": together["heard"][i], "heardBy": heard_by,
                     "heardAt1x": together["full"][i], "required": needed, "issues": found,
                     "issue": "open" if open_marks else "addressed" if found else None})

    if measured_whole:
        mode, basis = "whole_track", "measured"
    elif declared:
        mode, basis = "whole_track", "declared"
    elif not missing:
        mode, basis = ("changed_only" if changed_only else "flagged_only"), "measured"
    else:
        mode, basis = "partial", "measured"
    best = together["at1x"] if policy["wholeTrack"] == "combined" or not actors else max((alone[a]["at1x"] for a in actors), key=lambda found: (len(found), ))
    listening = {
        "trackSeconds": total, "heardSecondsAt1x": len(best), "heardSecondsAnySpeed": len(together["any"]),
        "combinedSecondsAt1x": len(together["at1x"]),
        "mode": mode, "basis": basis,
        # "combined": the 98% is several reviewers' listening put together and none of them reached it alone
        "scope": (("single" if whole_alone else "combined") if measured_whole else None),
        "wholeTrackAlone": whole_alone, "declaredBy": declared,
        "requiredSet": "changed" if changed_only else "flagged", "flaggedSentences": required, "flaggedUnheard": len(missing), "missing": missing,
        "heardSentences": sum(1 for row in rows if row["heard"]), "playbackRates": sorted(rates),
        "earlierMode": table.get("previousMode") if changed_only else None,
        "reviewers": [{"actor": actor, "secondsAt1x": len(alone[actor]["at1x"]), "secondsAnySpeed": len(alone[actor]["any"]),
                       "sentencesHeard": sum(1 for flag in alone[actor]["heard"] if flag),
                       "measuredBy": sorted(bases.get(actor, set()) | ({"clip"} if clips.get(actor) else set()))} for actor in actors],
    }
    blockers = ([{"code": "issues_open", "rows": issue_ids, "spans": []}] if issue_ids else []) \
        + ([{"code": "listening_partial", "rows": missing, "spans": []}] if mode == "partial" else [])
    participants = _people(counted, live)
    return {
        "foldVersion": FOLD_VERSION, "kind": "track", "policy": policy, "eventCount": len(counted), "uncounted": len(records) - len(counted),
        "rows": rows, "listening": listening, "issueIds": issue_ids, "marks": marks,
        "blockers": blockers, "approvable": not blockers, "participants": participants,
        "counts": {"rows": len(rows), "issues": len(issue_ids), "addressed": sum(1 for row in rows if row["issue"] == "addressed"),
                   "heard": listening["heardSentences"], "listeners": len(actors), "participants": len(participants)},
    }
