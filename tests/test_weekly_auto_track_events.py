"""The Saturday flow with several reviewers on a track review, offline.

The real driver runs up to the three track reviews (the Claude CLI, the renderer and the merge are
replaced, as in test_weekly_auto_tracks.py). Simulated pages then send review events the way
`apps/review-web/track.mjs` does: stretches of the track as they are played, and a mark on a
sentence that has a problem. The cases are the ones the design walks through
(docs/design/multi-reviewer-review-events.zh.md, 3.7 and section 8): listening is added up across
reviewers, and a record never says one person heard a whole track they did not.
"""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from review_events_helpers import Page, viewer  # noqa: E402
from test_weekly_auto_tracks import NAME, REVIEWER, approve_track, make, to_track_reviews  # noqa: E402,F401  (make is a fixture)
import review_events  # noqa: E402
import review_gates  # noqa: E402

ZH = "l3.review.zh-Hans"
ANN, BEN, CAM = viewer("ann"), viewer("ben"), viewer("cam")
OWNER = viewer("owner", "local")
END = 19.9                                                     # the fake merge's track, six sentences


def page(driver, who, gate_id=ZH):
    return Page(driver.store, NAME, gate_id, who)


def refused(call):
    with pytest.raises(review_gates.GateError) as caught:
        call()
    return caught.value


def receipt(tmp_path, locale="zh-Hans"):
    return json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "reviews" / f"{locale}.json").read_text())


def run_dir(tmp_path):
    return tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-zh"


def test_the_track_step_opens_with_keys_for_the_track_and_for_every_sentence(make, tmp_path):
    driver = to_track_reviews(make)
    ann = page(driver, ANN)
    assert ann.gate["events"]["enabled"] is True and ann.gate["events"]["policy"]["wholeTrack"] == "combined"
    data = ann.gate["data"]
    assert data["track"]["key"] == review_events.audio_file_key(data["track"]["reviewMp3Sha256"]) and data["earlier"] == []
    rows = data["rows"]
    assert all(len(row["textKey"]) == 64 and len(row["dubKey"]) == 64 for row in rows)
    assert len({row["dubKey"] for row in rows}) == len(rows), "the fake renders the same bytes for every sentence; they are still six sentences"
    index = json.loads((driver.store.gate_dir(NAME, ZH) / "revisions" / "r1.json").read_text())
    assert index["kind"] == "track" and index["track"]["key"] == data["track"]["key"] and index["bindings"] == ann.gate["bindings"]
    assert [(row["id"], row["dubKey"], row["start"], row["dur"]) for row in index["rows"]] == [(row["id"], row["dubKey"], row["start"], row["dur"]) for row in rows]
    schema = json.loads((ROOT / "schemas" / "sermon-review-gate-v1.schema.json").read_text(encoding="utf-8"))
    __import__("jsonschema").validate(ann.gate, schema)
    state = ann.state()
    assert state["kind"] == "track" and state["listening"]["mode"] == "partial" and not state["approvable"], "two flagged sentences, nothing heard yet"
    assert state["listening"]["missing"] == ["s0002", "s0003"]


def test_two_reviewers_each_hear_half_and_the_record_says_it_was_the_two_together(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben, cam = page(driver, ANN), page(driver, BEN), page(driver, CAM)
    ann.listen(0, 10.5)
    assert ann.state()["listening"]["mode"] == "flagged_only", "both flagged sentences lie in Ann's half"
    ben.listen(10, END)
    state = ben.state()
    heard = state["listening"]
    assert (heard["mode"], heard["basis"], heard["scope"], heard["wholeTrackAlone"]) == ("whole_track", "measured", "combined", [])
    assert [(entry["actor"], entry["secondsAt1x"]) for entry in heard["reviewers"]] == [("ann@example.com", 11), ("ben@example.com", 10)]
    assert heard["heardSecondsAt1x"] == 20 and heard["trackSeconds"] == 20 and state["approvable"]
    ann.done()
    ben.done()
    # the person who approves did not listen at all: approving checks the sum, it does not claim to be the listening
    decision = cam.decide(key="t" * 20)
    for locale in ("ko", "es"):
        approve_track(driver, locale, mode="whole_track")       # a page without events on a step nobody sent events to still works
    record = driver.advance(NAME)
    assert record["state"] == "tracks_ready"
    kept = receipt(tmp_path)
    assert kept["humanApproval"] is True and kept["reviewer"]["login"] == CAM["login"]
    assert kept["reviewMode"] == "whole_track" and kept["reviewModeBasis"] == "measured"
    scope = kept["reviewScope"]
    assert scope["mode"] == "review_events" and scope["listeningScope"] == "combined" and scope["listeners"] == ["ann@example.com", "ben@example.com"]
    assert (scope["units"], scope["issueUnits"], scope["approvedByDefaultUnits"], scope["heardUnits"]) == (6, 0, 6, 6)
    assert kept["listening"]["wholeTrackAlone"] == [] and "cam@example.com" not in json.dumps(kept["listening"]), "Cam approved and heard nothing"
    evidence_path = driver.store.gate_dir(NAME, ZH) / scope["evidence"]["file"]
    assert scope["evidence"]["file"] == f"review-evidence-{decision['decisionId']}.json" and scope["evidence"]["eventCount"] == 5
    evidence = json.loads(evidence_path.read_text())
    assert evidence["kind"] == "track" and evidence["locale"] == "zh-Hans" and evidence["decisionId"] == decision["decisionId"]
    assert "no single reviewer heard the whole track" in evidence["note"] and "2 reviewers" in evidence["note"]
    assert evidence["listening"] == kept["listening"] and evidence["bindings"] == decision["decision"]["bindings"]
    assert [person["actor"] for person in evidence["reviewers"]] == ["ann@example.com", "ben@example.com"]
    verdict = json.loads((tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-review" / "human-review-verdict.json").read_text())
    assert verdict["reviewMode"] == "whole_track" and verdict["locales"]["zh-Hans"]["listeningScope"] == "combined" and verdict["locales"]["zh-Hans"]["listeners"] == 2
    assert "zh-Hans" in verdict["note"] and "没有一位审核人单独听完整轨" in verdict["note"]
    assert "listeningScope" not in verdict["locales"]["ko"], "a step decided on a page without events keeps the record it always had"
    assert receipt(tmp_path, "ko")["reviewScope"]["mode"] == "page_checks"


def test_one_reviewer_alone_is_recorded_as_one_reviewer(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, END)
    ben.listen(3, 6)
    ann.done()
    ben.done()
    ann.decide(key="t" * 20)
    driver.advance(NAME)
    kept = receipt(tmp_path)
    assert kept["reviewScope"]["listeningScope"] == "single" and kept["listening"]["wholeTrackAlone"] == ["ann@example.com"]
    assert kept["reviewScope"]["listeners"] == ["ann@example.com", "ben@example.com"]


def test_a_half_heard_at_another_speed_is_not_a_whole_track(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, 10.5)
    ben.listen(10, END, rate=1.5)
    heard = ben.state()["listening"]
    assert heard["mode"] == "flagged_only" and heard["scope"] is None, "the flagged sentences were heard, the track was not heard in full at 1x"
    assert heard["heardSecondsAt1x"] == 11 and heard["heardSecondsAnySpeed"] == 20 and heard["playbackRates"] == [1, 1.5]
    ann.done()
    ben.decide(key="t" * 20)
    driver.advance(NAME)
    kept = receipt(tmp_path)
    assert kept["reviewMode"] == "flagged_only" and kept["reviewScope"]["listeningScope"] is None


def test_an_approval_is_refused_while_a_flagged_sentence_is_unheard_and_says_which(make):
    driver = to_track_reviews(make)
    ann = page(driver, ANN)
    ann.listen(0, 6)                                           # s0002 heard, s0003 not
    error = refused(lambda: ann.decide(key="t" * 20))
    assert error.status == 409 and error.code == "state_changed"
    assert error.details["blockers"] == [{"code": "listening_partial", "rows": ["s0003"], "spans": []}]
    assert driver.store.gate(NAME, ZH)["state"] == "open"
    ann.listen_clip("s0003")                                   # the sentence on its own counts as that sentence heard
    assert ann.state()["listening"]["mode"] == "flagged_only"
    ann.decide(key="u" * 20)
    assert driver.store.gate(NAME, ZH)["state"] == "submitted"


def test_a_statement_is_recorded_as_a_statement_with_its_author(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, 10.5)
    ben.heard_elsewhere()                                      # "I heard the whole track on the production machine"
    heard = ben.state()["listening"]
    assert (heard["mode"], heard["basis"], heard["scope"], heard["declaredBy"]) == ("whole_track", "declared", None, ["ben@example.com"])
    ann.done()
    ben.decide(key="t" * 20)
    driver.advance(NAME)
    kept = receipt(tmp_path)
    assert kept["reviewMode"] == "whole_track" and kept["reviewModeBasis"] == "declared" and kept["listening"]["heardSecondsAt1x"] == 11
    evidence = json.loads((driver.store.gate_dir(NAME, ZH) / kept["reviewScope"]["evidence"]["file"]).read_text())
    assert "own statement" in evidence["note"]


def test_a_page_that_counts_differently_from_the_mac_is_told_what_differs(make):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, 10.5)
    seen = ann.state()                                         # Ann's page before Ben's listening and Ben's mark arrive
    ben.listen(10, END)
    ben.issue("s0005", "读错了一个字", "reading")
    error = refused(lambda: ann.store.record_decision(ann.decision(key="t" * 20, state=seen), ANN, check=review_events.decision_check(driver.store, ANN)))
    kinds = {difference["kind"] for difference in error.details["differences"]}
    assert error.code == "state_changed" and kinds == {"issues", "listening", "participants"}
    # with the current state the approval is still refused: a sentence is marked
    error = refused(lambda: ann.decide(key="u" * 20, confirm_unfinished=True))
    assert error.details["blockers"] == [{"code": "issues_open", "rows": ["s0005"], "spans": []}]


def test_marks_by_two_reviewers_go_to_one_repair_and_only_the_new_audio_has_to_be_heard(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, 10.5)
    ben.listen(10, END)
    first = ann.issue("s0006", "有杂音", "audio")
    ben.issue("s0006", "结尾被切掉了", "audio", "sync")
    ben.issue("s0005", "", "audio")
    wrong = ann.issue("s0001", "这句没问题，点错了")
    ann.clear_issue("s0001")
    state = ann.state()
    assert state["issueIds"] == ["s0005", "s0006"] and wrong
    assert state["marks"]["s0006"] == {"tags": ["audio", "sync"], "note": "有杂音 | 结尾被切掉了"}
    before = {row["id"]: row for row in ann.gate["data"]["rows"]}
    ann.done()
    decision = ben.decide("changes_requested", key="t" * 20)
    record = driver.advance(NAME)
    assert record["repairs"]["zh-Hans"][0]["state"] == "done" and record["stages"]["wait.tracks"]["state"] == "waiting"
    assert driver.run_command.count["repair"] == {f"{NAME}-zh": [["s0005"], ["s0006"]]}, "one repair round for both reviewers' marks; MLX renders the two sentences one each"
    issues = json.loads((run_dir(tmp_path) / "repair" / "issues-r1.json").read_text())
    assert issues["rows"] == {"s0005": {"tags": ["audio"], "note": ""}, "s0006": {"tags": ["audio", "sync"], "note": "有杂音 | 结尾被切掉了"}}
    assert issues["listening"]["mode"] == "whole_track" and issues["listening"]["scope"] == "combined"
    assert issues["reviewEvents"]["file"] == f"review-evidence-{decision['decisionId']}.json" and issues["reviewer"]["login"] == BEN["login"]

    # version 2: what was heard on version 1 still counts for the four sentences whose audio is the same
    ann.load()
    ben.load()
    data = ann.gate["data"]
    assert ann.gate["revision"] == 2 and data["previous"]["listeningMode"] == "whole_track" and data["previous"]["rerendered"] == ["s0005", "s0006"]
    after = {row["id"]: row for row in data["rows"]}
    assert [unit for unit in after if after[unit]["dubKey"] != before[unit]["dubKey"]] == ["s0005", "s0006"]
    assert all(after[unit]["textKey"] == before[unit]["textKey"] for unit in after), "nothing was reworded"
    assert [item["trackKey"] for item in data["earlier"]] == [review_events.audio_file_key(decision["decision"]["bindings"]["reviewMp3Sha256"])]
    state = ann.state()
    rows = {row["id"]: row for row in state["rows"]}
    assert [unit for unit, row in rows.items() if row["heard"]] == ["s0001", "s0002", "s0003", "s0004"]
    # the two handed over inside s0004: it was heard by the two together and by neither alone, and the record says exactly that
    assert rows["s0001"]["heardBy"] == ["ann@example.com"] and rows["s0004"]["heardBy"] == [] and rows["s0004"]["heardAt1x"]
    assert state["listening"]["mode"] == "partial" and state["listening"]["missing"] == ["s0005", "s0006"] and state["listening"]["requiredSet"] == "changed"
    assert rows["s0006"]["issue"] == "addressed" and state["issueIds"] == [], "the marked audio was made again: the marks no longer block"
    assert first in [mark["eventId"] for mark in rows["s0006"]["issues"]], "and the page can still show what was asked"
    error = refused(lambda: ann.decide(key="u" * 20, confirm_unfinished=True))
    assert error.details["blockers"] == [{"code": "listening_partial", "rows": ["s0005", "s0006"], "spans": []}]

    ben.listen_clip("s0005")
    ben.listen_clip("s0006")
    heard = ben.state()["listening"]
    assert heard["mode"] == "changed_only" and heard["earlierMode"] == "whole_track" and heard["scope"] is None
    ann.done()
    ben.decide(key="v" * 20)
    for locale in ("ko", "es"):
        approve_track(driver, locale, mode="whole_track")
    record = driver.advance(NAME)
    assert record["state"] == "tracks_ready"
    kept = receipt(tmp_path)
    assert kept["reviewMode"] == "whole_track" and kept["listening"]["mode"] == "changed_only", "the track as a whole was heard the way version 1 was"
    assert kept["earlierRounds"][0]["listening"]["scope"] == "combined" and kept["earlierRounds"][0]["round"] == "r1"


def test_playing_the_new_part_of_the_next_version_makes_a_whole_track_again(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, END)
    ann.issue("s0006", "有杂音", "audio")
    ann.decide("changes_requested", key="t" * 20)
    driver.advance(NAME)
    ben.load()
    ben.listen(14, END)                                        # Ben plays the re-dubbed end of the new track; the rest was heard by Ann on version 1
    heard = ben.state()["listening"]
    assert (heard["mode"], heard["scope"], heard["wholeTrackAlone"]) == ("whole_track", "combined", [])
    # MLX re-rendered s0006 alone, so Ann's version-1 listening still counts for the five sentences whose audio did not change;
    # the re-rendered end is the six seconds Ben played on the new track
    assert [(entry["actor"], entry["secondsAt1x"]) for entry in heard["reviewers"]] == [("ann@example.com", 16), ("ben@example.com", 6)]


def test_a_reworded_sentence_starts_clean_and_its_whole_batch_is_heard_again(make, tmp_path):
    driver = to_track_reviews(make)
    ann = page(driver, ANN)
    ann.listen(0, END)
    ann.issue("s0002", "这句不对，改成 那城有神的荣耀", "translation")
    ann.decide("changes_requested", key="t" * 20)
    driver.advance(NAME)
    ann.load()
    state = ann.state()
    rows = {row["id"]: row for row in state["rows"]}
    assert ann.row("s0002")["target"] == "那城有神的荣耀" and rows["s0002"]["issues"] == [], "the mark was about the old wording"
    # only the reworded sentence's audio was rendered again: the rest of her listening still counts
    assert [unit for unit, row in rows.items() if row["heard"]] == ["s0001", "s0003", "s0004", "s0005", "s0006"]
    assert state["listening"]["missing"] == ["s0002"]


def test_an_owner_can_set_a_mark_aside_and_the_track_can_then_be_approved(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben, owner = page(driver, ANN), page(driver, BEN), page(driver, OWNER)
    ann.listen(0, END)
    mark = ben.issue("s0004", "语气太平", "other")
    assert refused(lambda: ann.decide(key="t" * 20, confirm_unfinished=True)).details["blockers"][0]["code"] == "issues_open"
    ann.dismiss("s0004", [mark])                               # a reviewer cannot set another reviewer's mark aside
    assert ann.state()["issueIds"] == ["s0004"]
    owner.dismiss("s0004", [mark])
    state = ann.state()
    assert state["issueIds"] == [] and state["approvable"]
    ann.decide(key="u" * 20, confirm_unfinished=True)
    driver.advance(NAME)
    kept = receipt(tmp_path)
    evidence = json.loads((driver.store.gate_dir(NAME, ZH) / kept["reviewScope"]["evidence"]["file"]).read_text())
    assert kept["humanApproval"] is True and evidence["issueIds"] == []
    assert [person["actor"] for person in evidence["participants"]] == ["ann@example.com", "ben@example.com", "local:owner"]


def test_a_mark_that_arrives_between_the_approval_and_the_driver_reopens_the_step(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, END)
    ann.decide(key="t" * 20)
    ben.listen(0, 5)                                           # more listening after the approval changes nothing
    ben.issue("s0003", "数字读错", "facts")                    # a problem the approver never saw does
    record = driver.advance(NAME)
    assert not (tmp_path / "artifacts" / "weekly-auto" / NAME / "reviews" / "zh-Hans.json").exists()
    gate = driver.store.gate(NAME, ZH)
    assert gate["state"] == "open" and gate["revision"] == 2 and record["stages"]["wait.tracks"]["state"] == "waiting"
    assert "[同行] 按新意见重开 · 中文音轨" in driver.notifier().titles()
    ann.load()
    state = ann.state()
    assert state["issueIds"] == ["s0003"] and state["listening"]["mode"] == "whole_track", "same track, same keys: nothing is heard twice"


def test_listening_after_the_approval_does_not_reopen_and_a_late_mark_is_told_once(make, tmp_path):
    driver = to_track_reviews(make)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.listen(0, END)
    ann.decide(key="t" * 20)
    ben.listen(0, 5)
    driver.advance(NAME)
    assert receipt(tmp_path)["reviewMode"] == "whole_track" and driver.store.gate(NAME, ZH)["state"] == "applied"
    ben.listen(5, END)
    driver.advance(NAME)
    assert not [title for title in driver.notifier().titles() if "之后" in title and "意见" in title], "listening is not an opinion"
    ben.issue("s0003", "数字读错", "facts")
    driver.advance(NAME)
    driver.advance(NAME)
    late = [title for title in driver.notifier().titles() if "批准之后" in title]
    assert len(late) == 1 and driver.store.gate(NAME, ZH)["state"] == "applied", "kept, told once, applied to nothing"
    assert receipt(tmp_path)["reviewMode"] == "whole_track"


def test_a_decision_from_a_page_without_events_is_refused_once_events_exist(make):
    driver = to_track_reviews(make)
    page(driver, ANN).listen(0, 5)
    error = refused(lambda: driver.store.record_decision(
        approve_decision(driver), REVIEWER, check=review_events.decision_check(driver.store, REVIEWER)))
    assert error.status == 409 and error.code == "page_outdated"


def approve_decision(driver):
    gate = driver.store.descriptor(NAME, ZH, REVIEWER)
    return {"schemaVersion": "sermon-review-decision-v1", "gateId": ZH, "kind": "track", "production": NAME, "locale": "zh-Hans",
            "revision": gate["revision"], "bindings": gate["bindings"], "verdict": "approved",
            "checks": {"translation": True, "voice": True, "sync": True},
            "payload": {"locale": "zh-Hans", "rows": {}, "issueIds": [], "listening": {"mode": "whole_track", "basis": "measured", "shareAt1x": 1.0}},
            "note": "", "idempotencyKey": "w" * 20, "client": {"submittedAt": "2026-12-06T06:00:00Z", "userAgent": "t"}}
