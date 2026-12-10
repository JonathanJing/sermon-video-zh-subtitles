"""The Saturday flow with several reviewers on the steps made of a few answers, offline.

The kickoff decisions and the check after publishing are answers, not sentences: each answer is kept
under a key that holds what the page offered, so a changed offer asks only that answer again. The
publish authorization stays one decision of the owner, and lists what reached an approved step
after its approval (docs/design/multi-reviewer-review-events.zh.md, sections 3.8 and 7).

The real driver runs; pages are simulated the way `apps/review-web` sends events.
"""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from review_events_helpers import Page, viewer  # noqa: E402
from test_weekly_auto import driver, kickoff_payload, start, submit  # noqa: E402,F401  (driver is a fixture)
from test_weekly_auto_publish import NAME as PUBLISHED, PAGE, authorize, decide, make, publish_calls, to_authorization  # noqa: E402,F401
import review_events  # noqa: E402
import review_gates  # noqa: E402

NAME = "20261121-sermon"
KICKOFF, PUBLISH, CONFIRM, ZH = "l0.decisions", "l4.publish.authorization", "l4.device-confirm", "l3.review.zh-Hans"
ANN, BEN, CAM = viewer("ann"), viewer("ben"), viewer("cam")
OWNER = viewer("owner", "local")
PHONE = {"userAgent": "Mozilla/5.0 (iPhone)", "viewport": "390x844", "standalone": False}


def refused(call):
    with pytest.raises(review_gates.GateError) as caught:
        call()
    return caught.value


def kickoff(tmp_path):
    return json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "kickoff.json").read_text())


def titles(driver):
    return driver._notifier.titles() if hasattr(driver, "_notifier") else driver.notifier().titles()


# ---------------------------------------------------------------- kickoff
def test_the_kickoff_opens_with_one_key_per_answer_and_everything_at_what_the_page_offers(driver, tmp_path):
    start(driver)
    ann = Page(driver.store, NAME, KICKOFF, ANN)
    fields = ann.gate["data"]["fields"]
    assert [field["id"] for field in fields] == ["form", "locales", "sync", "publish", "speakerId", "title:zh-Hans", "title:ko", "title:es",
                                                 "titleFormat", "window", "passages", "deliverables"]
    assert all(field["key"] == review_events.field_key(field["id"], field["default"]) and not field["changed"] and field["earlierKeys"] == [] for field in fields)
    offered = {choice["key"]: choice["value"] for choice in ann.gate["data"]["choices"]}
    assert {field["id"]: field["default"] for field in fields if field["id"] in offered} == offered
    index = json.loads((driver.store.gate_dir(NAME, KICKOFF) / "revisions" / "r1.json").read_text())
    assert index["kind"] == "fields" and [(f["id"], f["key"]) for f in index["fields"]] == [(f["id"], f["key"]) for f in fields]
    schema = json.loads((ROOT / "schemas" / "sermon-review-gate-v1.schema.json").read_text(encoding="utf-8"))
    __import__("jsonschema").validate(ann.gate, schema)
    state = ann.state()
    assert state["kind"] == "fields" and state["approvable"] and state["answers"] == {field["id"]: field["default"] for field in fields}


def test_two_reviewers_fill_in_different_answers_and_one_approval_carries_both(driver, tmp_path):
    start(driver)
    ann, ben, owner = (Page(driver.store, NAME, KICKOFF, who) for who in (ANN, BEN, OWNER))
    ann.choose("locales", ["zh-Hans", "ko"])
    ben.choose("title:zh-Hans", "耶稣必定再来")
    assert owner.state()["counts"]["reviewers"] == 2 and owner.state()["approvable"]
    ann.done(), ben.done()
    owner.decide(key="k" * 20)
    record = driver.advance(NAME)
    assert record["stages"]["gate.decisions"]["state"] == "done" and driver.store.gate(NAME, KICKOFF)["state"] == "applied"
    kept = kickoff(tmp_path)
    assert kept["decisions"]["locales"] == ["zh-Hans", "ko"] and kept["title"]["titles"] == {"zh-Hans": "耶稣必定再来", "ko": ann.field("title:ko")["default"]}
    assert kept["title"]["basis"] == "approved_exception" and sorted(kept["changedFromDefaults"]) == ["locales", "title"]
    assert kept["humanApproval"] is True and kept["decidedBy"]["login"] == OWNER["login"], "the approval is the one decision; the events say who chose what"
    assert kept["reviewEvents"]["answeredBy"] == {"locales": ["ann@example.com"], "title:zh-Hans": ["ben@example.com"]}
    evidence = json.loads((driver.store.gate_dir(NAME, KICKOFF) / kept["reviewEvents"]["evidence"]["file"]).read_text())
    assert "humanApproval" not in evidence and evidence["answers"]["locales"] == ["zh-Hans", "ko"]
    assert [field["status"] for field in evidence["fields"]].count("untouched") == 10


def test_a_disagreement_on_one_answer_stops_the_kickoff_until_it_is_settled(driver, tmp_path):
    start(driver)
    ann, ben, owner = (Page(driver.store, NAME, KICKOFF, who) for who in (ANN, BEN, OWNER))
    mine = ann.choose("sync", "independent")
    ben.choose("sync", "synced")
    state = owner.state()
    assert not state["approvable"] and state["blockers"] == [{"code": "field_pending", "fields": ["sync"]}] and "sync" not in state["answers"]
    error = refused(lambda: owner.decide(key="k" * 20, confirm_unfinished=True))
    assert error.code == "state_changed" and error.details["blockers"][0]["code"] == "field_pending"
    owner.settle("sync", "synced", [mine])
    assert owner.field_state("sync")["answer"]["status"] == "resolved"
    owner.decide(key="k" * 20, confirm_unfinished=True)
    driver.advance(NAME)
    assert kickoff(tmp_path)["decisions"]["sync"] == "synced"


def test_a_decision_that_says_something_else_than_the_shared_answers_comes_back_with_the_difference(driver, tmp_path):
    start(driver)
    ann, ben = Page(driver.store, NAME, KICKOFF, ANN), Page(driver.store, NAME, KICKOFF, BEN)
    before = ann.state()
    ben.choose("locales", ["zh-Hans"])                       # arrives after Ann's page computed its decision
    error = refused(lambda: ann.decide(key="k" * 20, state=before))
    assert error.code == "state_changed"
    assert [d for d in error.details["differences"] if d["kind"] == "field"] == [
        {"kind": "field", "id": "locales", "expected": ["zh-Hans"], "got": ["zh-Hans", "ko", "es"]}], "only what differs is named"
    # a page from before the events cannot decide over them either
    gate = driver.store.descriptor(NAME, KICKOFF, ANN)
    old = {"schemaVersion": "sermon-review-decision-v1", "gateId": KICKOFF, "kind": "decisions", "production": NAME, "locale": None,
           "revision": gate["revision"], "bindings": gate["bindings"], "verdict": "approved", "checks": {"speaker": True, "workload": True, "frozen": True},
           "payload": kickoff_payload(driver, NAME), "note": "", "idempotencyKey": "o" * 20, "client": {"submittedAt": "2026-11-22T04:00:00Z", "userAgent": "t"}}
    assert refused(lambda: driver.store.record_decision(old, ANN, check=review_events.decision_check(driver.store, ANN))).code == "page_outdated"


def test_a_changed_title_table_asks_only_the_title_again_and_fills_in_the_last_choice(driver, tmp_path, monkeypatch):
    start(driver)
    ann, ben, owner = (Page(driver.store, NAME, KICKOFF, who) for who in (ANN, BEN, OWNER))
    first, mine = ann.field("title:zh-Hans"), "主必再来"
    ann.choose("title:zh-Hans", mine)
    ben.choose("locales", ["zh-Hans"])
    ben.choose("title:ko", "주께서 다시 오신다")
    row = driver.title_row("2026-11-22")
    changed = {**row, "titles": {**row["titles"], "zh-Hans": "耶稣必要再来"}}
    monkeypatch.setattr(driver, "title_row", lambda sunday: changed)       # someone corrected the title table meanwhile
    owner.decide(key="k" * 20, confirm_unfinished=True)                    # sent from a page that still shows the old title
    record = driver.advance(NAME)
    assert driver.store.gate(NAME, KICKOFF)["revision"] == 2 and driver.store.gate(NAME, KICKOFF)["state"] == "open"
    assert "kickoff.json" not in [path.name for path in (tmp_path / "artifacts" / "weekly-auto" / NAME).iterdir()]
    assert record["stages"]["wait.review"]["state"] == "waiting"

    ann, ben, owner = (Page(driver.store, NAME, KICKOFF, who) for who in (ANN, BEN, OWNER))
    title = ann.field("title:zh-Hans")
    assert title["changed"] and title["earlierKeys"] == [first["key"]] and title["default"] == "耶稣必要再来"
    assert [f["id"] for f in ann.gate["data"]["fields"] if f["changed"]] == ["title:zh-Hans"], "the other answers kept their keys"
    state = ann.state()
    assert state["answers"]["locales"] == ["zh-Hans"] and state["answers"]["title:ko"] == "주께서 다시 오신다", "Ben's answers were about things that did not change"
    asked = ann.field_state("title:zh-Hans")
    assert asked["answer"]["status"] == "untouched" and asked["earlier"]["value"] == mine and asked["earlier"]["by"] == ["ann@example.com"]
    assert state["blockers"] == [{"code": "field_changed", "fields": ["title:zh-Hans"]}]
    assert refused(lambda: owner.decide(key="m" * 20, confirm_unfinished=True)).details["blockers"][0]["code"] == "field_changed"
    ann.choose("title:zh-Hans", mine)                                      # looked at the new offer and kept the wording chosen before
    owner.decide(key="m" * 20, confirm_unfinished=True)
    driver.advance(NAME)
    kept = kickoff(tmp_path)
    assert kept["title"]["titles"] == {"zh-Hans": "主必再来"} and kept["decisions"]["locales"] == ["zh-Hans"]
    assert kept["reviewEvents"]["answeredBy"] == {"locales": ["ben@example.com"], "title:ko": ["ben@example.com"], "title:zh-Hans": ["ann@example.com"]}


def test_an_answer_after_the_kickoff_took_effect_is_kept_and_the_owner_is_told_once(driver, tmp_path):
    start(driver)
    owner, ann = Page(driver.store, NAME, KICKOFF, OWNER), Page(driver.store, NAME, KICKOFF, ANN)
    owner.decide(key="k" * 20)
    driver.advance(NAME)
    before = kickoff(tmp_path)
    ann.choose("publish", "dev_review")
    assert ann.last["gate"]["state"] == "applied"
    driver.advance(NAME), driver.advance(NAME)
    assert kickoff(tmp_path) == before
    assert [title for title in titles(driver) if "批准之后收到新意见" in title] == ["[同行] 批准之后收到新意见 · 开工决定"]


def test_an_answer_the_page_never_offered_is_kept_and_cannot_be_approved(driver, tmp_path):
    """Found by the whole-Saturday simulation: a publish value the driver does not know was approved
    and read as "no page", without a word. The Mac now refuses to approve on such an answer."""
    start(driver)
    ann, owner = Page(driver.store, NAME, KICKOFF, ANN), Page(driver.store, NAME, KICKOFF, OWNER)
    field = ann.field("publish")
    assert field["allowed"] == ["production_page", "dev_review", "none"] and field["multi"] is False
    assert ann.field("locales")["multi"] is True and "allowed" not in ann.field("title:ko")
    ann.choose("publish", "somewhere_else")
    ann.choose("locales", [])
    state = owner.state()
    assert not state["approvable"] and state["blockers"] == [{"code": "not_offered", "fields": ["locales", "publish"]}]
    error = refused(lambda: owner.decide(key="k" * 20, confirm_unfinished=True))
    assert error.code == "state_changed" and error.details["blockers"][0] == {"code": "not_offered", "fields": ["locales", "publish"]}
    ann.choose("publish", "dev_review"), ann.take_back("locales")
    assert owner.state()["approvable"]
    owner.decide(key="l" * 20, confirm_unfinished=True)
    driver.advance(NAME)
    assert kickoff(tmp_path)["decisions"]["publish"] == "dev_review"


# ---------------------------------------------------------------- publish authorization
def mark_late(driver, note="这一句的声音断了"):
    page = Page(driver.store, PUBLISHED, ZH, ANN)
    assert page.gate["state"] == "applied"
    page.issue("s0003", note, "voice")
    return page


def test_an_opinion_that_arrives_while_the_authorization_waits_is_put_on_its_page_and_has_to_be_acknowledged(make, tmp_path):
    driver = make()
    to_authorization(driver)
    first = driver.store.descriptor(PUBLISHED, PUBLISH, OWNER)
    assert first["data"]["lateOpinions"] == [] and "upstreamLateOpinionsSha256" in first["bindings"]
    mark_late(driver)
    record = driver.advance(PUBLISHED)
    gate = driver.store.descriptor(PUBLISHED, PUBLISH, OWNER)
    assert gate["revision"] == first["revision"] + 1 and gate["state"] == "open" and record["stages"]["wait.publish"]["state"] == "waiting"
    late = gate["data"]["lateOpinions"]
    assert [(item["gateId"], item["kind"], item["locale"], item["count"], item["by"]) for item in late] == [(ZH, "track", "zh-Hans", 1, ["Ann"])]
    assert "中文" in late[0]["label"] and late[0]["labelEn"]
    check = review_events.decision_check(driver.store, OWNER)
    payload = {"intentId": gate["data"]["intent"]["id"], "pageId": PAGE, "environment": "production", "authorizedDeployments": [1, 2]}
    decision = lambda body, key: {
        "schemaVersion": "sermon-review-decision-v1", "gateId": PUBLISH, "kind": "publish", "production": PUBLISHED, "locale": None,
        "revision": gate["revision"], "bindings": gate["bindings"], "verdict": "approved",
        "checks": {name: True for name in ("metadata", "reviewed", "deployments", "otherPages")}, "payload": body, "note": "",
        "idempotencyKey": key, "client": {"submittedAt": "2026-11-22T07:00:00Z", "userAgent": "t"}}
    error = refused(lambda: driver.store.record_decision(decision(payload, "u" * 20), OWNER, check=check))
    assert error.code == "late_opinions_unacknowledged" and error.details["lateOpinions"] == [late[0]["key"]] and publish_calls(driver) == []
    # the page of the earlier version cannot authorize either: it never showed the opinion
    stale = {**decision(payload, "v" * 20), "revision": first["revision"], "bindings": first["bindings"]}
    assert refused(lambda: driver.store.record_decision(stale, OWNER, check=check)).code == "stale"
    driver.store.record_decision(decision({**payload, "acknowledgedLateOpinions": [late[0]["key"]]}, "w" * 20), OWNER, check=check)
    record = driver.advance(PUBLISHED)
    assert publish_calls(driver) == ["publish", "publish"] and record["stages"]["wait.confirm"]["state"] == "waiting"
    granted = json.loads((tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "publish-authorization.json").read_text())
    assert granted["acknowledgedLateOpinions"] == [{name: late[0][name] for name in ("gateId", "kind", "locale", "revision", "count", "by", "key")}]
    assert "upstreamLateOpinionsSha256" not in granted["bindings"], "a deployment is checked against the files"
    # one more opinion after the page is live changes nothing that was deployed
    Page(driver.store, PUBLISHED, ZH, BEN).issue("s0005", "太快", "voice")
    record = driver.advance(PUBLISHED)
    assert record["state"] != "failed" and record["stages"]["wait.confirm"]["state"] == "waiting" and publish_calls(driver) == ["publish", "publish"]


def test_an_opinion_between_the_authorization_and_the_driver_reopens_it_and_deploys_nothing(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver)                                        # accepted: nothing was late when it was sent
    mark_late(driver)
    record = driver.advance(PUBLISHED)
    assert publish_calls(driver) == [] and record["stages"]["wait.publish"]["state"] == "waiting"
    assert not (tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "publish-authorization.json").exists()
    gate = driver.store.descriptor(PUBLISHED, PUBLISH, OWNER)
    assert gate["revision"] == 2 and gate["state"] == "open" and len(gate["data"]["lateOpinions"]) == 1
    assert "[同行] 按新意见重开 · 发布" in titles(driver)


def test_without_late_opinions_an_authorization_from_an_older_page_still_works(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver)                                        # no acknowledgedLateOpinions in the payload
    driver.advance(PUBLISHED)
    granted = json.loads((tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "publish-authorization.json").read_text())
    assert granted["acknowledgedLateOpinions"] == [] and publish_calls(driver) == ["publish", "publish"]


# ---------------------------------------------------------------- the check after publishing
def to_confirm(make):
    driver = make()
    to_authorization(driver)
    authorize(driver)
    driver.advance(PUBLISHED)
    return driver


def test_three_reviewers_each_look_at_a_language_and_the_record_says_who_looked_at_what(make, tmp_path):
    driver = to_confirm(make)
    ann, ben, cam, owner = (Page(driver.store, PUBLISHED, CONFIRM, who) for who in (ANN, BEN, CAM, OWNER))
    fields = ann.gate["data"]["fields"]
    assert len(fields) == 12 and fields[0]["id"] == "zh-Hans:plays" and all(field["default"] == "default_ok" for field in fields)
    assert len({field["key"] for field in fields}) == 12
    for page, locale in ((ann, "zh-Hans"), (ben, "ko"), (cam, "es")):
        page.choose(f"{locale}:plays", "ok", device=PHONE)
        page.choose(f"{locale}:captions", "ok", device=PHONE)
    broken = cam.choose("es:plays", "problem", note="点了没有声音", device=PHONE)
    state = owner.state()
    assert state["approvable"] and state["answers"]["es:plays"] == "problem" and state["counts"]["reviewers"] == 3
    error = refused(lambda: owner.decide(key="c" * 20, confirm_unfinished=True))
    assert error.code == "state_changed" and error.details["blockers"] == [{"code": "problem_marked", "fields": ["es:plays"]}]
    # Ben opens the Spanish page too and it plays for him: two reviewers disagree, and that is not "all good" either
    ben.choose("es:plays", "ok", device=PHONE)
    assert owner.state()["blockers"] == [{"code": "field_pending", "fields": ["es:plays"]}]
    cam.choose("es:plays", "ok", device=PHONE)                # it was Cam's own connection
    assert broken not in [stance["eventId"] for stance in owner.field_state("es:plays")["answer"]["stances"]]
    for page in (ann, ben, cam):
        page.done()
    owner.decide(key="c" * 20)
    record = driver.advance(PUBLISHED)
    assert record["state"] == "published"
    receipt = json.loads((tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "device-confirmation.json").read_text())
    assert receipt["humanApproval"] is True and receipt["confirmedBy"]["login"] == OWNER["login"]
    assert receipt["items"]["locales"]["es"]["items"] == {"plays": "ok", "captions": "ok", "english": "default_ok", "app": "default_ok"}
    looked = receipt["reviewEvents"]["lookedAt"]
    assert sorted(looked) == ["es", "ko", "zh-Hans"] and sorted(looked["zh-Hans"]) == ["captions", "plays"]
    assert [(a["actor"], a["value"], a["device"]) for a in looked["zh-Hans"]["plays"]["answers"]] == [("ann@example.com", "ok", PHONE)]
    assert [a["actor"] for a in looked["es"]["plays"]["answers"]] == ["ben@example.com", "cam@example.com"]
    assert receipt["reviewEvents"]["reviewers"] == ["ann@example.com", "ben@example.com", "cam@example.com"]
    assert "各自的设备" in receipt["scope"] and "不是现场验收" in receipt["scope"]


def test_a_problem_is_reported_with_its_note_and_the_page_is_not_recorded_as_confirmed(make, tmp_path):
    driver = to_confirm(make)
    cam, owner = Page(driver.store, PUBLISHED, CONFIRM, CAM), Page(driver.store, PUBLISHED, CONFIRM, OWNER)
    cam.choose("ko:captions", "problem", note="字幕慢了两句", device=PHONE)
    cam.done()
    owner.decide("changes_requested", key="c" * 20)
    record = driver.advance(PUBLISHED)
    assert record["state"] != "published" and not (tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "device-confirmation.json").exists()
    evidence = next(driver.store.gate_dir(PUBLISHED, CONFIRM).glob("review-evidence-*.json"))
    field = next(f for f in json.loads(evidence.read_text())["fields"] if f["id"] == "ko:captions")
    assert field["value"] == "problem" and field["answers"][0]["note"] == "字幕慢了两句"
    assert titles(driver)[-1] == "[同行] 已收到修改要求 · 发布后确认"


def test_a_check_nobody_sent_events_to_still_takes_the_single_decision_it_always_took(make, tmp_path):
    driver = to_confirm(make)
    decide(driver, CONFIRM, {"pageId": PAGE, "locales": {}}, key="q" * 20, checks=("thisDevice",))
    record = driver.advance(PUBLISHED)
    receipt = json.loads((tmp_path / "artifacts" / "weekly-auto" / PUBLISHED / "device-confirmation.json").read_text())
    assert record["state"] == "published" and "reviewEvents" not in receipt and "这位审核人" in receipt["scope"]
