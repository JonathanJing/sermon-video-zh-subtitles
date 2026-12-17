"""The shared review state: one function, written twice.

`tools/ops/review_fold.py` decides. `apps/review-web/fold.mjs` shows the same answer on the page before
the Mac replies. Both run the cases in `tests/fixtures/review-fold/cases.json`, and this file also runs
the page's copy under node and compares every output with Python's, field for field.
"""

from __future__ import annotations

import copy
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))

import review_fold  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "review-fold" / "cases.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))
PAGE_FOLD = ROOT / "apps" / "review-web" / "fold.mjs"


def check(state: dict, expect: dict) -> None:
    """`expect` names only what the case is about; everything it names must match exactly."""
    rows = {row["id"]: row for row in state.get("rows", [])}
    fields = {field["id"]: field for field in state.get("fields", [])}
    for field_id, want in expect.get("fields", {}).items():      # a step of a few answers
        field = fields[field_id]
        got = {"status": field["answer"]["status"], "reason": field["answer"]["reason"], "by": field["answer"]["by"],
               "resolvedBy": field["answer"]["resolvedBy"], "value": field["value"], "changed": field["changed"]}
        for name, value in want.items():
            if name == "earlier" and value is not None:
                assert field["earlier"] is not None and {key: field["earlier"][key] for key in value} == value, (field_id, field["earlier"], value)
            else:
                assert (field["earlier"] if name == "earlier" else got[name]) == value, (field_id, name, got, value)
    for row_id, want in expect.get("trackRows", {}).items():      # a track step: what was heard and what is marked
        for name, value in want.items():
            assert rows[row_id][name] == value, (row_id, name, rows[row_id][name], value)
    for name, value in expect.get("listening", {}).items():
        assert state["listening"][name] == value, (name, state["listening"][name], value)
    for name in ("issueIds", "marks"):
        if name in expect:
            assert state[name] == expect[name], (name, state[name], expect[name])
    for row_id, want in expect.get("rows", {}).items():
        row = rows[row_id]
        got = {
            "text": row["text"]["status"],
            "textResult": row["text"]["result"],
            "textReason": row["text"]["reason"],
            "endorsers": row["text"]["endorsers"],
            "cut": row["cut"]["status"],
            "cutResult": row["cut"]["result"],
            "blocked": row["blocked"],
        }
        for name, value in want.items():
            assert got[name] == value, (row_id, name, got[name], value)
    spans = {span["spanId"]: span for span in state.get("spans", [])}
    for span_id, want in expect.get("spans", {}).items():
        span = spans[span_id]
        got = {"status": span["answer"]["status"], "value": span["answer"]["value"], "blocked": span["blocked"]}
        for name, value in want.items():
            assert got[name] == value, (span_id, name, got[name], value)
    for name in ("approvable", "edits", "scripture", "uncounted", "answers"):
        if name in expect:
            assert state[name] == expect[name], (name, state[name], expect[name])
    if "blockers" in expect:
        assert sorted({blocker["code"] for blocker in state["blockers"]}) == sorted(expect["blockers"]), state["blockers"]
    for name, value in expect.get("counts", {}).items():
        assert state["counts"][name] == value, (name, state["counts"][name], value)
    done = {person["actor"]: person["done"] for person in state["participants"]}
    for actor, value in expect.get("done", {}).items():
        assert done[actor] is value, (actor, done)


def test_the_cases_are_for_this_version_of_the_function():
    assert CASES["foldVersion"] == review_fold.FOLD_VERSION
    names = [case["name"] for case in CASES["cases"]]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("case", CASES["cases"], ids=[case["name"] for case in CASES["cases"]])
def test_python_gives_the_expected_state(case):
    check(review_fold.fold(case["table"], case["records"], case["policy"]), case["expect"])


@pytest.mark.parametrize("case", CASES["cases"], ids=[case["name"] for case in CASES["cases"]])
def test_order_and_repeats_do_not_change_the_state(case):
    """Events arrive from two entries, late, and more than once. The state may not depend on any of it."""
    first = review_fold.fold(case["table"], case["records"], case["policy"])
    rng = random.Random(case["name"])
    for _ in range(5):
        records = copy.deepcopy(case["records"]) + copy.deepcopy(case["records"][: rng.randint(0, len(case["records"]))])
        rng.shuffle(records)
        assert review_fold.fold(case["table"], records, case["policy"]) == first


def test_the_function_does_not_change_what_it_is_given():
    for case in CASES["cases"]:
        table, records = copy.deepcopy(case["table"]), copy.deepcopy(case["records"])
        review_fold.fold(table, records, case["policy"])
        assert table == case["table"] and records == case["records"]


ENGLISH = [case for case in CASES["cases"] if case["table"]["kind"] == "english"]
FIELDS = [case for case in CASES["cases"] if case["table"]["kind"] == "fields"]
TRACK = [case for case in CASES["cases"] if case["table"]["kind"] == "track"]


def test_a_blocked_state_never_carries_edits_that_were_not_agreed():
    for case in ENGLISH:
        state = review_fold.fold(case["table"], case["records"], case["policy"])
        settled = {row["id"] for row in state["rows"] if row["text"]["status"] in ("agreed", "resolved")}
        assert set(state["edits"]["replace"]) <= settled, case["name"]
        assert state["approvable"] is (not state["blockers"]), case["name"]


def test_the_table_checks_say_no_exactly_when_the_table_tool_would_exit():
    """The checks exist so that an approval is never accepted and then found impossible to apply
    (`l1_anchor.py revise` exits). So for every case: the tool exits on the settled edits if and only
    if the state names one of the conflicts that mirror its exits. One check is stricter than the
    tool on purpose: deleting a sentence that a confirmed reading cuts would drop only its first piece."""
    sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
    import l1_anchor

    mirrored = {"join_first", "join_into_removed", "recut_word_count", "recut_merge_removed"}
    seen = set()
    for case in ENGLISH:
        state = review_fold.fold(case["table"], case["records"], case["policy"])
        text = {row["id"]: row["text"] for row in case["table"]["rows"]}
        units, t = [], 0.0
        for row in case["table"]["rows"]:
            words = [{"text": f"w{n}", "start": t + n * 0.4, "end": t + n * 0.4 + 0.3} for n in range(row["wordCount"])]
            units.append({"sourceUnitId": row["id"], "english": row["text"], "words": words, "start": words[0]["start"],
                          "end": words[-1]["end"], "boundary": {"pauseAfterSeconds": 0.5, "clauseComplete": True}})
            t = words[-1]["end"] + 0.5
        manifest = {"counts": {"sourceUnits": len(units)}, "sourceUnits": units}
        confirmed = [span for span in case["table"]["spans"]
                     if state["scripture"].get(span["spanId"]) == "confirmed" and span["kind"] == "direct_quote" and span["recutNeeded"]]
        edits = {"replace": state["edits"]["replace"], "drop": state["edits"]["drop"],
                 "splitBefore": [{"sourceUnitId": unit, "word": 1} for span in confirmed for unit in span["recutUnitIds"]],
                 "mergeWithPrevious": sorted({*state["edits"]["mergeWithPrevious"], *(u for span in confirmed for u in span["recutMergeUnitIds"])})}
        found = {conflict["code"] for conflict in state["conflicts"]}
        if "recut_removed" in found:
            continue
        codes = found & mirrored
        try:
            l1_anchor.revise_manifest(manifest, edits)
            exited = False
        except SystemExit:
            exited = True
        assert exited is bool(codes), (case["name"], codes, edits)
        seen |= codes
        assert text == {row["id"]: row["text"] for row in case["table"]["rows"]}
    assert seen == mirrored, "every mirrored exit has a case"


NODE_SCRIPT = """
import { readFileSync } from "node:fs";
const { fold, FOLD_VERSION } = await import(process.argv[1]);
const cases = JSON.parse(readFileSync(process.argv[2], "utf8")).cases;
const out = { foldVersion: FOLD_VERSION, states: cases.map((c) => fold(c.table, c.records, c.policy)) };
process.stdout.write(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_and_the_mac_compute_the_same_state(tmp_path):
    """The page's copy is a convenience. If it ever differs from Python's, this is where it shows."""
    rng = random.Random(20261208)
    cases = []
    for case in CASES["cases"]:
        cases.append(case)
        records = copy.deepcopy(case["records"]) + copy.deepcopy(case["records"][:2])
        rng.shuffle(records)
        cases.append({**case, "name": case["name"] + " (shuffled, repeated)", "records": records})
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", NODE_SCRIPT, PAGE_FOLD.as_uri(), str(path)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    page = json.loads(result.stdout)
    assert page["foldVersion"] == review_fold.FOLD_VERSION
    for case, state in zip(cases, page["states"], strict=True):
        mac = json.loads(json.dumps(review_fold.fold(case["table"], case["records"], case["policy"])))
        assert state == mac, case["name"]


# ---- a track: listening adds up and is never credited to someone who did not do it
def test_combined_listening_never_says_one_person_heard_the_whole_track():
    assert len(TRACK) >= 25
    for case in TRACK:
        state = review_fold.fold(case["table"], case["records"], case["policy"])
        listening, total = state["listening"], state["listening"]["trackSeconds"]
        alone = {person["actor"] for person in listening["reviewers"] if person["secondsAt1x"] * 100 >= 98 * total and total}
        assert set(listening["wholeTrackAlone"]) == alone, case["name"]
        if listening["scope"] == "combined":
            assert not alone and len(listening["reviewers"]) >= 2 and listening["basis"] == "measured", case["name"]
        if listening["scope"] == "single":
            assert alone, case["name"]
        assert (listening["scope"] is None) == (not (listening["mode"] == "whole_track" and listening["basis"] == "measured")), case["name"]
        assert state["approvable"] is (not state["blockers"]) and state["issueIds"] == sorted(state["marks"]), case["name"]
        for row in state["rows"]:
            assert set(row["heardBy"]) <= {person["actor"] for person in listening["reviewers"]}, case["name"]


def test_more_listening_never_lowers_what_was_heard():
    """Listening is a union of facts: adding a listen event can only add seconds and sentences."""
    for case in TRACK:
        listens = [record for record in case["records"] if record["event"]["act"] == "listen"]
        rest = [record for record in case["records"] if record["event"]["act"] != "listen"]
        previous = None
        for count in range(len(listens) + 1):
            listening = review_fold.fold(case["table"], rest + listens[:count], case["policy"])["listening"]
            now = (listening["heardSecondsAt1x"], listening["heardSecondsAnySpeed"], listening["heardSentences"])
            assert previous is None or all(a >= b for a, b in zip(now, previous)), case["name"]
            previous = now


# ---- a step of a few answers
def test_a_field_has_a_value_exactly_when_it_is_not_in_dispute():
    assert len(FIELDS) >= 20
    for case in FIELDS:
        state = review_fold.fold(case["table"], case["records"], case["policy"])
        pending = {field["id"] for field in state["fields"] if field["answer"]["status"] == "pending"}
        assert set(state["answers"]) == {field["id"] for field in state["fields"]} - pending, case["name"]
        assert state["approvable"] is (not state["blockers"]), case["name"]
        for field in state["fields"]:
            if field["answer"]["status"] == "untouched":
                assert field["value"] == field["default"], case["name"]      # nobody answered: the offered value, never an old answer
            if field["earlier"]:
                assert field["changed"] and field["answer"]["status"] == "untouched", case["name"]
