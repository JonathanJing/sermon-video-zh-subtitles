"""The Saturday flow with several reviewers on the English table, offline.

Each test walks the real driver (transcription, ffmpeg and WhisperX faked; the table tools run for
real) while two or three simulated pages send review events the way `apps/review-web` does. The
cases are the ones the design walks through (docs/design/multi-reviewer-review-events.zh.md, section 8),
including what went wrong on 2026-12-05: edits made by one reviewer were lost when another confirmed
a scripture reading and the table was cut again.
"""
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from review_events_helpers import Page, viewer  # noqa: E402
from test_weekly_auto import Run, driver, kickoff_payload, start, submit  # noqa: E402,F401  (driver is a fixture)
from test_weekly_auto_scripture import NAME, READING, ReadingRun  # noqa: E402
import review_events  # noqa: E402
import review_gates  # noqa: E402
import weekly_auto  # noqa: E402

GATE = "l1.english-review"
ANN, BEN, CAM = viewer("ann"), viewer("ben"), viewer("cam")
OWNER = viewer("owner", "local")                                # the person at the production Mac settles disagreements


def opened(driver, run=None):
    driver.run_command = run or ReadingRun()
    start(driver)
    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    driver.advance(NAME)                                        # the kickoff is applied; the English table waits
    return driver


def page(driver, who):
    return Page(driver.store, NAME, GATE, who)


def layer1(tmp_path):
    return tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-source" / "layer1"


def notices_sent(driver):
    return driver._notifier.titles()


def refused(call):
    with pytest.raises(review_gates.GateError) as caught:
        call()
    return caught.value


def test_the_step_opens_with_content_keys_and_a_record_of_what_it_showed(driver, tmp_path):
    opened(driver)
    ann = page(driver, ANN)
    assert ann.gate["events"]["enabled"] is True and ann.gate["events"]["viewer"]["roles"] == ["review", "approve"]
    assert ann.gate["events"]["policy"]["wholeTrack"] == "combined", "the owner's decision of 2026-12-08"
    rows = ann.gate["data"]["rows"]
    assert all(len(row["textKey"]) == 64 and len(row["audioKey"]) == 64 and row["wordCount"] > 0 for row in rows)
    assert len({row["textKey"] for row in rows}) == len(rows)
    span = ann.gate["data"]["scripture"]["spans"][0]
    assert len(span["key"]) == 64 and span["recutMergeUnitIds"] == ["u0004"]
    index = json.loads((driver.store.gate_dir(NAME, GATE) / "revisions" / "r1.json").read_text())
    assert [row["textKey"] for row in index["rows"]] == [row["textKey"] for row in rows] and index["bindings"] == ann.gate["bindings"]
    schema = json.loads((ROOT / "schemas" / "sermon-review-gate-v1.schema.json").read_text(encoding="utf-8"))
    __import__("jsonschema").validate(ann.gate, schema)


def test_edits_of_one_reviewer_survive_the_verse_cut_another_reviewer_asked_for(driver, tmp_path):
    """2026-12-05: one reviewer corrected sentences while another confirmed the reading. The table was
    cut again and renumbered; the corrections must still be there, with their author, on the new rows."""
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.propose("u0001", "Good morning, dear church.")
    first = ann.propose("u0007", "Is that not a picture of hope?")
    ann.propose("u0008", "So hold on to that hope this week.")
    ben.accept("u0007", target=first)                         # Ben saw Ann's wording and agrees with it
    ben.answer("s01", "confirmed")
    ann.done()
    state = ben.state()
    assert state["approvable"] and state["counts"]["reviewers"] == 2 and state["counts"]["defaultPassed"] == 5
    decision = ben.decide(key="b" * 20)                        # Ann is done, so nothing to confirm
    record = driver.advance(NAME)
    assert record["stages"]["wait.review"]["state"] == "waiting", "cut at the verses, then asked again"
    assert driver.store.outcome(NAME, GATE, decision["decisionId"])["outcome"] == "applied"

    ann.load()
    assert ann.gate["revision"] == 2 and ann.gate["state"] == "open"
    rows = {row["id"]: row for row in ann.gate["data"]["rows"]}
    assert rows["u0001"]["english"] == "Good morning, dear church." and rows["u0001"]["lineage"]["kind"] == "applied"
    assert rows["u0006"]["english"] == "Is that not a picture of hope?", "u0007 became u0006 after the merge"
    assert rows["u0003"]["lineage"] == {"kind": "merged", "from": ["u0003", "u0004"]}
    state = ann.state()
    by_id = {row["id"]: row for row in state["rows"]}
    assert by_id["u0001"]["text"]["status"] == "agreed" and by_id["u0001"]["text"]["endorsers"] == ["ann@example.com"]
    assert by_id["u0006"]["text"]["endorsers"] == ["ann@example.com", "ben@example.com"], "both still stand behind the applied wording"
    assert by_id["u0003"]["text"]["status"] == "derived" and state["approvable"], "a merge of settled sentences is not asked again"
    assert state["edits"] == {"replace": {}, "mergeWithPrevious": [], "drop": []}, "nothing is applied twice"
    assert state["scripture"] == {"s01": "confirmed"}, "the answer follows the reading, not its span id or its cut"

    final = ann.decide(key="c" * 20, confirm_unfinished=True)   # Ben acted and never said he was done
    record = driver.advance(NAME)
    assert record["state"] == "layer1_ready"
    package = json.loads((layer1(tmp_path) / "english-source.json").read_text())
    assert [unit["english"] for unit in package["units"]][0] == "Good morning, dear church."
    assert package["units"][-1]["english"] == "So hold on to that hope this week."
    receipt = json.loads((layer1(tmp_path) / "english-approval-receipt.json").read_text())
    assert receipt["humanApproval"] is True and receipt["reviewScope"]["mode"] == "review_events"
    assert receipt["reviewScope"]["reviewers"] == 2 and receipt["reviewScope"]["approvedByDefaultUnits"] == 3
    evidence_path = driver.store.gate_dir(NAME, GATE) / f"review-evidence-{final['decisionId']}.json"
    evidence = json.loads(evidence_path.read_text())
    assert receipt["reviewEvidence"]["sha256"] == weekly_auto.sha256_file(evidence_path)
    assert "humanApproval" not in evidence, "evidence for a receipt, never an approval"
    assert [person["actor"] for person in evidence["reviewers"]] == ["ann@example.com", "ben@example.com"]
    assert "@" not in json.dumps([row for row in evidence["rows"]]).replace("@example.com", ""), "only reviewer ids"
    scripture = json.loads((layer1(tmp_path) / "scripture-review.json").read_text())
    assert scripture["spans"] == [{"spanId": "s01", "decision": "confirmed"}]


def test_a_disagreement_blocks_approval_until_someone_who_may_settle_it_does(driver, tmp_path):
    opened(driver)
    ann, ben, owner = page(driver, ANN), page(driver, BEN), page(driver, OWNER)
    ben.answer("s01", "as_spoken")
    one = ann.propose("u0008", "So hold on to that hope this week.")
    two = ben.propose("u0008", "So hold on to this, this week.")
    error = refused(lambda: ben.decide(key="b" * 20, confirm_unfinished=True))
    assert (error.status, error.code) == (409, "state_changed")
    assert [blocker["code"] for blocker in error.details["blockers"]] == ["pending_text"] and error.details["blockers"][0]["rows"] == ["u0008"]
    assert driver.store.gate(NAME, GATE)["state"] == "open" and not driver.store.pending(NAME), "nothing was accepted"

    assert "resolve" not in ben.gate["events"]["viewer"]["roles"]
    ben.resolve("u0008", one, [two])                           # a reviewer cannot settle it in their own favour
    assert ben.row_state("u0008")["text"]["status"] == "pending"
    owner.resolve("u0008", one, [two])
    row = owner.row_state("u0008")["text"]
    assert row["status"] == "resolved" and row["resolvedBy"] == "local:owner" and row["resultText"] == "So hold on to that hope this week."
    owner.decide(key="c" * 20, confirm_unfinished=True)
    assert driver.advance(NAME)["state"] == "layer1_ready"
    package = json.loads((layer1(tmp_path) / "english-source.json").read_text())
    assert package["units"][-1]["english"] == "So hold on to that hope this week."
    receipt = json.loads((layer1(tmp_path) / "english-approval-receipt.json").read_text())
    assert receipt["reviewScope"]["resolvedUnits"] == 1


def test_approving_while_someone_is_still_reviewing_takes_an_explicit_confirmation(driver):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ann.accept("u0001")                                         # Ann is in the middle of it
    error = refused(lambda: ben.decide(key="b" * 20))
    assert error.code == "state_changed" and error.details["blockers"] == [{"code": "unfinished_not_confirmed", "actors": ["ann@example.com"]}]

    # Ben's page listed Ann as unfinished; Cam starts between that and the click: Ben has not seen it
    stale = ben.decision(key="c" * 20, confirm_unfinished=True)
    page(driver, CAM).flag("u0002", "is it chapter 21 or 22?")
    error = refused(lambda: driver.store.record_decision(stale, BEN, check=review_events.decision_check(driver.store, BEN)))
    assert error.code == "state_changed" and {item["kind"] for item in error.details["differences"]} == {"participants"}
    error = refused(lambda: ben.decide(key="d" * 20, confirm_unfinished=True))
    assert [blocker["code"] for blocker in error.details["blockers"]] == ["pending_text"], "and Cam's flag is open"


def test_a_cut_that_the_table_tool_would_refuse_is_stopped_before_approval(driver, tmp_path):
    """Section 8.5, first hazard. Confirming this reading merges u0004 into u0003. If someone also deletes
    u0003, the table tool exits ("both merged and dropped") after the approval was already accepted, and
    the decision ends as "could not be applied". The shared state knows the tool's rules and says so first."""
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "confirmed")
    cut = ann.remove("u0003")
    error = refused(lambda: ben.decide(key="b" * 20, confirm_unfinished=True))
    assert [blocker["code"] for blocker in error.details["blockers"]] == ["recut_merge_removed"]
    assert error.details["blockers"][0]["rows"] == ["u0003", "u0004"] and not driver.store.pending(NAME)
    manifest = json.loads((layer1(tmp_path) / "candidate" / "anchor-manifest.json").read_text())
    sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
    import l1_anchor
    with pytest.raises(SystemExit, match="both merged and dropped"):
        l1_anchor.revise_manifest(manifest, {"drop": ["u0003"], "mergeWithPrevious": ["u0004"]})

    ann.send("text", ann.row("u0003")["textKey"], "retract", "cut", replaces=[cut])
    ann.propose("u0004", READING[3].replace("the bride", "the Bride"))
    ben.decide(key="c" * 20, confirm_unfinished=True)
    record = driver.advance(NAME)
    assert record["stages"]["wait.review"]["state"] == "waiting"
    ann.load()
    assert "the Bride" in ann.row("u0003")["english"] and ann.gate["revision"] == 2
    assert ann.row("u0003")["lineage"]["kind"] == "merged"
    assert ann.row_state("u0003")["text"]["status"] == "derived"


def test_a_different_opinion_between_the_click_and_the_driver_reopens_the_step(driver, tmp_path):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ann.propose("u0001", "Good morning, dear church.")
    ann.done()
    accepted = ben.decide(key="b" * 20)
    assert driver.store.gate(NAME, GATE)["state"] == "submitted"
    ann.accept("u0002")                                         # agreeing with what is there changes nothing
    ben_view = ben.state()
    late = ann.propose("u0008", "So hold on to this.")          # a new wording the approver never saw
    assert ann.last["gate"]["state"] == "submitted", "the page learns the step was already sent"
    assert ben_view["edits"] != ann.state()["edits"]

    record = driver.advance(NAME)
    outcome = driver.store.outcome(NAME, GATE, accepted["decisionId"])
    assert outcome["outcome"] == "rejected_stale" and "不同的审核意见" in outcome["message"]
    assert "[同行] 按新意见重开 · 英文表" in notices_sent(driver)
    assert not (layer1(tmp_path) / "english-source.json").exists(), "an approval never covers an objection its sender did not see"
    assert record["stages"]["wait.review"]["state"] == "waiting"
    ben.load()
    assert ben.gate["revision"] == 2 and ben.gate["state"] == "open"
    state = ben.state()
    assert state["edits"]["replace"] == {"u0001": "Good morning, dear church.", "u0008": "So hold on to this."}, "every event is still there"
    assert state["scripture"] == {"s01": "as_spoken"}
    assert late in [stance["eventId"] for stance in ben.row_state("u0008")["text"]["stances"]]
    ben.decide(key="c" * 20, confirm_unfinished=True)
    assert driver.advance(NAME)["state"] == "layer1_ready"


def test_an_opinion_after_the_approval_took_effect_is_kept_told_once_and_changes_nothing(driver, tmp_path):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ben.decide(key="b" * 20)
    assert driver.advance(NAME)["state"] == "layer1_ready"
    package = (layer1(tmp_path) / "english-source.json").read_bytes()
    receipt = (layer1(tmp_path) / "english-approval-receipt.json").read_bytes()
    before = len(notices_sent(driver))

    ann.accept("u0001")                                         # agreeing late is not news
    driver.advance(NAME)
    assert len(notices_sent(driver)) == before
    ann.propose("u0008", "So hold on to this.")
    ann.remove("u0002")
    assert ann.last["gate"]["state"] == "applied"
    driver.advance(NAME)
    driver.advance(NAME)
    assert notices_sent(driver)[before:] == ["[同行] 批准之后收到新意见 · 英文表"], "one notice for the batch, not one per run"
    late = review_events.EventStore(driver.store).late(NAME, GATE)
    assert late["changes"] and [record["event"]["act"] for record in late["events"]] == ["accept", "propose", "remove"]
    assert all(record["arrivedAfter"] == {"state": "applied", "revision": 1} for record in late["events"])
    assert (layer1(tmp_path) / "english-source.json").read_bytes() == package
    assert (layer1(tmp_path) / "english-approval-receipt.json").read_bytes() == receipt
    assert driver.store.gate(NAME, GATE)["state"] == "applied"


def test_two_approvals_at_the_same_moment_are_one_approval(driver):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ann.done()
    ben.done()
    decisions = [ann.decision(key="b" * 20), ben.decision(key="c" * 20)]
    results, barrier = [], threading.Barrier(2)

    def send(decision, who):
        barrier.wait()
        try:
            results.append(driver.store.record_decision(decision, who, check=review_events.decision_check(driver.store, who))["decisionId"])
        except review_gates.GateError as error:
            results.append(error.code)

    threads = [threading.Thread(target=send, args=pair) for pair in zip(decisions, (ANN, BEN))]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(result == "not_open" for result in results) == [False, True], results
    assert len(driver.store.pending(NAME)) == 1


def test_a_page_that_does_not_know_about_review_events_cannot_approve_over_them(driver, tmp_path):
    opened(driver)
    ann = page(driver, ANN)
    ann.propose("u0001", "Good morning, dear church.")
    legacy = {"edits": {}, "scripture": {"spans": {"s01": "as_spoken"}}}        # what the page sent before review events
    old_page = ann.decision(key="b" * 20)
    old_page["payload"] = legacy
    error = refused(lambda: driver.store.record_decision(old_page, BEN, check=review_events.decision_check(driver.store, BEN)))
    assert (error.status, error.code) == (409, "page_outdated") and not driver.store.pending(NAME)

    stored = submit(driver, NAME, GATE, legacy, key="c" * 20)   # something stores it without the service's check
    driver.advance(NAME)
    outcome = driver.store.outcome(NAME, GATE, stored["decisionId"])
    assert outcome["outcome"] == "rejected_stale", "the driver checks again, whoever let the decision in"
    assert not (layer1(tmp_path) / "english-source.json").exists()


def test_a_step_nobody_sent_events_to_still_takes_the_single_decision_it_always_took(driver, tmp_path):
    opened(driver)
    stored = submit(driver, NAME, GATE, {"edits": {"replace": {"u0001": "Good morning, dear church."}},
                                         "scripture": {"spans": {"s01": "as_spoken"}}}, key="b" * 20)
    assert driver.advance(NAME)["state"] == "layer1_ready"
    assert driver.store.outcome(NAME, GATE, stored["decisionId"])["outcome"] == "applied"
    receipt = json.loads((layer1(tmp_path) / "english-approval-receipt.json").read_text())
    assert "reviewEvidence" not in receipt and receipt["reviewScope"]["mode"] == "page_checks"
    assert not list(driver.store.gate_dir(NAME, GATE).glob("review-evidence-*.json"))


class StopsAfterRevise(ReadingRun):
    """The table tool writes the revised table and the process dies before the driver records it."""

    def __init__(self):
        super().__init__()
        self.armed = True

    def __call__(self, command, **kwargs):
        result = super().__call__(command, **kwargs)
        # the edits are first tried in a folder of their own (the alignment check); the cut comes when the candidate itself is written
        if self.armed and len(command) > 2 and command[2] == "revise" and Path(command[command.index("--out") + 1]).name == "candidate":
            self.armed = False
            raise KeyboardInterrupt("power cut")
        return result


def test_an_interrupted_rebuild_goes_on_from_the_revised_table(driver, tmp_path):
    """Section 8.5, second hazard: the revised table was on disk but not recorded, so the next run
    found other hashes than the decision's, called it stale, and the reviewer's edits looked lost."""
    opened(driver, StopsAfterRevise())
    ann = page(driver, ANN)
    ann.propose("u0001", "Good morning, dear church.")
    ann.answer("s01", "confirmed")
    decision = ann.decide(key="b" * 20)
    with pytest.raises(KeyboardInterrupt):
        driver.advance(NAME)
    kept = json.loads((layer1(tmp_path) / "candidates" / "r1" / "anchor-manifest.json").read_text())
    assert kept["sourceUnits"][0]["english"] == "Good morning, church.", "the copy of the table the decision was about"

    record = driver.advance(NAME)
    assert driver.store.outcome(NAME, GATE, decision["decisionId"])["outcome"] == "applied"
    assert json.loads((layer1(tmp_path) / "candidates" / "r1" / "anchor-manifest.json").read_text()) == kept
    revised = json.loads((layer1(tmp_path) / "candidate" / "english-edits-applied.json").read_text())
    assert revised["candidateAnchorManifestJsonSha256"] == decision["decision"]["bindings"]["anchorManifestJsonSha256"], \
        "done again from the kept copy, not on top of the half-made table"
    history = (layer1(tmp_path) / "reviewer-edits-history.ndjson").read_text().splitlines()
    assert len(history) == 1 and json.loads(history[0])["decisionId"] == decision["decisionId"]
    ann.load()
    assert ann.gate["revision"] == 2 and ann.row("u0001")["english"] == "Good morning, dear church."
    assert record["stages"]["wait.review"]["state"] == "waiting"


def test_after_the_table_is_aligned_again_only_the_sentence_that_moved_is_asked_again(driver, tmp_path):
    """Aligning the edited table again times every sentence anew, most of them by a few milliseconds.
    What the reviewers said stays on the sentences that did not really move; the one whose edge moved
    half a second comes back, and the table cannot be approved until someone has looked at it."""
    run = Run()
    opened(driver, run)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ann.accept("u0001")
    ben.accept("u0002")
    ann.accept("u0004")
    wording = ann.propose("u0003", "The writer says the city had twelve gates.")
    ben.accept("u0003", target=wording)
    ann.done()
    ben.done()
    keys = {row["id"]: row["textKey"] for row in ann.gate["data"]["rows"]}
    run.shift = {"twelve": 0.5}                                 # the aligner puts the edited sentence half a second later
    decision = ben.decide(key="b" * 20)
    record = driver.advance(NAME)
    assert driver.store.outcome(NAME, GATE, decision["decisionId"])["outcome"] == "applied"
    assert record["stages"]["wait.review"]["state"] == "waiting" and not (layer1(tmp_path) / "english-source.json").exists()

    ann.load()
    assert ann.gate["revision"] == 2 and ann.gate["state"] == "open"
    rows = {row["id"]: row for row in ann.gate["data"]["rows"]}
    assert [row_id for row_id, row in rows.items() if "moved" in row["flags"]] == ["u0003"]
    assert {row_id for row_id, row in rows.items() if row["textKey"] == keys[row_id]} == set(rows) - {"u0003"}, \
        "a sentence timed a few milliseconds differently is the sentence the reviewers saw"
    assert rows["u0003"]["lineage"] == {"kind": "split", "from": ["u0003"]} and "lineage" not in rows["u0001"]
    index = json.loads((driver.store.gate_dir(NAME, GATE) / "revisions" / "r2.json").read_text())
    first = index["rows"][0]
    assert first["timedEndMs"] != first["endMs"], "the key keeps the edge the reviewers saw; where the aligner put it is beside it"
    state = ann.state()
    by_id = {row["id"]: row for row in state["rows"]}
    assert [(by_id[row_id]["text"]["status"], by_id[row_id]["text"]["endorsers"]) for row_id in ("u0001", "u0002", "u0004")] == [
        ("agreed", ["ann@example.com"]), ("agreed", ["ben@example.com"]), ("agreed", ["ann@example.com"])]
    assert by_id["u0003"]["text"]["status"] == "derived" and not state["approvable"]
    assert state["blockers"] == [{"code": "derived_unconfirmed", "rows": ["u0003"], "spans": []}]
    assert state["edits"] == {"replace": {}, "mergeWithPrevious": [], "drop": []}, "the wording is in the table; it is not applied again"
    assert refused(lambda: ann.decide(key="c" * 20, confirm_unfinished=True)).code == "state_changed"

    ben.load()
    ben.accept("u0003")                                         # Ben listened to the sentence's new edges
    final = ben.decide(key="d" * 20, confirm_unfinished=True)
    record = driver.advance(NAME)
    assert record["state"] == "layer1_ready"
    package = json.loads((layer1(tmp_path) / "english-source.json").read_text())
    assert package["units"][2]["english"] == "The writer says the city had twelve gates."
    assert package["units"][0]["end"] * 1000 == first["timedEndMs"], "the package has the aligner's times, not the keys' edges"
    receipt = json.loads((layer1(tmp_path) / "english-approval-receipt.json").read_text())
    assert receipt["humanApproval"] is True and receipt["reviewScope"]["mode"] == "review_events" and receipt["reviewScope"]["reviewers"] == 2
    assert (driver.store.gate_dir(NAME, GATE) / f"review-evidence-{final['decisionId']}.json").is_file()


def test_one_person_on_two_sign_ins_is_one_reviewer_and_an_unknown_sign_in_is_kept_uncounted(driver, tmp_path):
    opened(driver)
    roster = {"schemaVersion": "sermon-reviewers-v1", "reviewers": [
        {"id": "r1", "name": "Reviewer one", "logins": ["ann@example.com", "ann.phone@example.com"], "roles": ["review", "approve", "resolve", "owner"]},
        {"id": "r2", "name": "Reviewer two", "logins": ["ben@example.com"], "roles": ["review"]}]}
    review_gates.write_json(driver.store.root / review_events.ROSTER_NAME, roster)
    laptop, phone, ben, cam = page(driver, ANN), page(driver, viewer("ann.phone")), page(driver, BEN), page(driver, CAM)
    assert laptop.gate["events"]["viewer"]["actor"] == phone.gate["events"]["viewer"]["actor"] == "r1"
    assert cam.gate["events"]["viewer"] is None
    laptop.propose("u0001", "Good morning, dear church.")
    phone.propose("u0001", "Good morning church.")              # the same person, another device, another wording
    assert laptop.row_state("u0001")["text"]["reason"] == "self_conflict", "they choose; nobody else can"
    cam.propose("u0008", "So hold on.")
    state = laptop.state()
    assert state["uncounted"] == 1 and [person["actor"] for person in state["participants"]] == ["r1"]
    assert next(row for row in state["rows"] if row["id"] == "u0008")["text"]["status"] == "untouched"

    error = refused(lambda: ben.decide(key="b" * 20, confirm_unfinished=True))
    assert (error.status, error.code) == (403, "not_a_reviewer"), "on the roster, but may not approve"
    error = refused(lambda: cam.decide(key="c" * 20, confirm_unfinished=True))
    assert error.code == "not_a_reviewer"

    roster["reviewers"].append({"id": "r3", "name": "Reviewer three", "logins": ["cam@example.com"], "roles": ["review"]})
    review_gates.write_json(driver.store.root / review_events.ROSTER_NAME, roster)
    state = laptop.state()
    assert state["uncounted"] == 0, "added to the roster: what they already did now counts"
    assert next(row for row in state["rows"] if row["id"] == "u0008")["text"]["endorsers"] == ["r3"]
