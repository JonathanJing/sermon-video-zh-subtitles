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

Standard library only.
"""
from __future__ import annotations

import json
import re
import unicodedata

FOLD_VERSION = 1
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
        grouped: dict[str, list] = {}
        for r, result in proposals.get(key, []):
            if result != key:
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
