"""One whole Saturday with three reviewers and an owner, offline, from the new file to the confirmed page.

Every step that takes review events is done through them, in the order the production reaches the
steps, with the things the design's walk-through says will happen on a real evening
(docs/design/multi-reviewer-review-events.zh.md, section 8): two people change the same sentence,
somebody approves while another is still working, a track is heard in two halves, a mark sends one
language back, an opinion arrives after its step was approved, and the three languages are checked
on three phones.

The real driver runs (the transcription, the Claude CLI, the renderer, the merge and the deployment
are replaced as in the other weekly-auto tests); pages are simulated the way `apps/review-web`
sends events. What is checked at the end is what the records say happened: who approved, who heard
what, what was taken by default, and that no receipt claims more than that.
"""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from review_events_helpers import Page, viewer  # noqa: E402
from test_weekly_auto import start  # noqa: E402
from test_weekly_auto_publish import NAME, PAGE, make, publish_calls  # noqa: E402,F401  (make is a fixture)
import review_events  # noqa: E402
import review_gates  # noqa: E402

KICKOFF, ENGLISH, PUBLISH, CONFIRM = "l0.decisions", "l1.english-review", "l4.publish.authorization", "l4.device-confirm"
ANN, BEN, CAM = viewer("ann"), viewer("ben"), viewer("cam")
OWNER = viewer("owner", "local")
PHONE = {"userAgent": "Mozilla/5.0 (iPhone)", "viewport": "390x844", "standalone": False}
END = 20.3                                                     # the fake merge's track, six sentences


def refused(call):
    with pytest.raises(review_gates.GateError) as caught:
        call()
    return caught.value


def titles(driver, word=""):
    return [message.title for message in driver._notifier.messages if word in message.title]


def weekly(tmp_path, name):
    return json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / name).read_text())


def evidence_of(driver, gate_id):
    return [json.loads(path.read_text()) for path in sorted(driver.store.gate_dir(NAME, gate_id).glob("review-evidence-*.json"))]


def test_one_saturday_with_three_reviewers_from_the_new_file_to_the_confirmed_page(make, tmp_path):
    driver = make()
    start(driver)
    people = lambda gate_id: [Page(driver.store, NAME, gate_id, who) for who in (ANN, BEN, CAM, OWNER)]

    # ---- 18:10 the kickoff: two reviewers each fix one language's title, and disagree about where it is published
    ann, ben, cam, owner = people(KICKOFF)
    ann.choose("title:zh-Hans", "耶稣必定再来")
    ben.choose("title:ko", "예수님은 반드시 다시 오십니다")
    first = ann.choose("publish", "dev_review")
    second = ben.choose("publish", "production_page")
    assert refused(lambda: owner.decide(key="a" * 20, confirm_unfinished=True)).details["blockers"] == [{"code": "field_pending", "fields": ["publish"]}]
    driver.advance(NAME)
    assert titles(driver, "审核意见不一致") == ["[同行] 审核意见不一致 · 开工决定"]
    owner.settle("publish", "production_page", [first, second])
    ann.done(), ben.done()
    owner.decide(key="a" * 20)
    driver.advance(NAME)
    kickoff = weekly(tmp_path, "kickoff.json")
    assert kickoff["title"]["titles"]["zh-Hans"] == "耶稣必定再来" and kickoff["title"]["titles"]["ko"] == "예수님은 반드시 다시 오십니다"
    assert kickoff["decisions"]["publish"] == "production_page" and kickoff["decidedBy"]["login"] == OWNER["login"]
    assert sorted(kickoff["reviewEvents"]["answeredBy"]) == ["publish", "title:ko", "title:zh-Hans"]

    # ---- 18:40 the English table: the same sentence changed two ways, one settles it; an approval while Cam is still at it
    ann, ben, cam, owner = people(ENGLISH)
    mine = ann.propose("u0001", "Good evening, dear church.")
    theirs = ben.propose("u0001", "Good evening church.")
    cam.propose("u0006", "It means your everyday work is not wasted.")
    cam.remove("u0007")                                         # the closing prayer is not part of the sermon
    driver.advance(NAME)
    assert titles(driver, "审核意见不一致")[-1] == "[同行] 审核意见不一致 · 英文表"
    assert refused(lambda: ben.decide(key="b" * 20, confirm_unfinished=True)).details["blockers"][0]["code"] == "pending_text"
    owner.resolve("u0001", mine, [mine, theirs])
    ann.done(), ben.done()
    error = refused(lambda: ben.decide(key="b" * 20))
    assert error.code == "state_changed" and error.details["blockers"] == [{"code": "unfinished_not_confirmed", "actors": ["cam@example.com", "local:owner"]}], \
        "Cam and the owner did not say they were done: the approver has to say they approve all the same"
    approved = ben.decide(key="b" * 20, confirm_unfinished=True)
    record = driver.advance(NAME)
    assert driver.store.gate(NAME, ENGLISH)["state"] == "applied" and record["stages"]["wait.tracks"]["state"] == "waiting"
    english = evidence_of(driver, ENGLISH)
    assert len(english) == 1 and english[0]["decisionId"] == approved["decisionId"]
    assert [person["actor"] for person in english[0]["reviewers"]] == ["ann@example.com", "ben@example.com", "cam@example.com", "local:owner"]
    rows = {row["id"]: row for row in english[0]["rows"]}
    assert rows["u0001"]["text"]["status"] == "resolved" and rows["u0001"]["text"]["resolvedBy"] == "local:owner"
    assert rows["u0006"]["text"]["endorsers"] == ["cam@example.com"] and sorted(rows) == ["u0001", "u0006", "u0007"]
    assert "passed by default" in english[0]["note"], "the four sentences nobody touched are recorded as that, not as reviewed"

    # ---- 21:00 three tracks: one heard in two halves, one sent back for a sentence, one heard by one person
    ann, ben, cam, owner = people("l3.review.zh-Hans")
    ann.listen(0, 10.5), ben.listen(10, END)
    ann.done(), ben.done()
    cam.decide(key="d" * 20)                                    # the approver did not listen; the record must not say they did

    ann, ben, cam, owner = people("l3.review.ko")
    ben.listen(0, END)
    ben.issue("s0006", "结尾被切掉了", "audio")
    ben.done()
    ben.decide("changes_requested", key="e" * 20)
    driver.advance(NAME)
    ben.load()
    again = ben.state()["listening"]["missing"]
    assert ben.gate["revision"] == 2 and "s0006" in again and len(again) < 6, "only the audio that was made again has to be heard"
    for unit in again:
        ben.listen_clip(unit)
    ben.done()
    ben.decide(key="f" * 20)

    ann, ben, cam, owner = people("l3.review.es")
    cam.listen(0, END)
    cam.done()
    cam.decide(key="g" * 20)
    record = driver.advance(NAME)
    assert record["stages"]["wait.publish"]["state"] == "waiting" and publish_calls(driver) == []
    zh, ko, es = (weekly(tmp_path, f"reviews/{locale}.json") for locale in ("zh-Hans", "ko", "es"))
    assert all(kept["humanApproval"] is True and kept["reviewMode"] == "whole_track" for kept in (zh, ko, es))
    assert zh["reviewScope"]["listeningScope"] == "combined" and zh["reviewScope"]["listeners"] == ["ann@example.com", "ben@example.com"]
    assert zh["reviewer"]["login"] == CAM["login"] and "cam@example.com" not in json.dumps(zh["listening"])
    assert es["reviewScope"]["listeningScope"] == "single" and es["reviewScope"]["listeners"] == ["cam@example.com"]
    assert ko["listening"]["mode"] == "changed_only" and ko["earlierRounds"][0]["round"] == "r1"

    # ---- 22:30 before the authorization: Ann hears something on the approved Chinese track after all
    late = Page(driver.store, NAME, "l3.review.zh-Hans", ANN)
    assert late.gate["state"] == "applied"
    late.issue("s0003", "这一句的声音断了", "voice")
    driver.advance(NAME)
    assert titles(driver, "批准之后收到新意见") == ["[同行] 批准之后收到新意见 · 中文音轨"]
    gate = driver.store.descriptor(NAME, PUBLISH, OWNER)
    listed = gate["data"]["lateOpinions"]
    assert [(item["gateId"], item["count"], item["by"]) for item in listed] == [("l3.review.zh-Hans", 1, ["Ann"])]
    check = review_events.decision_check(driver.store, OWNER)
    payload = {"intentId": gate["data"]["intent"]["id"], "pageId": PAGE, "environment": gate["data"]["intent"]["environment"],
               "authorizedDeployments": [d["n"] for d in gate["data"]["deployments"]]}
    authorization = lambda body, key: {
        "schemaVersion": "sermon-review-decision-v1", "gateId": PUBLISH, "kind": "publish", "production": NAME, "locale": None,
        "revision": gate["revision"], "bindings": gate["bindings"], "verdict": "approved",
        "checks": {name: True for name in ("metadata", "reviewed", "deployments", "otherPages")}, "payload": body, "note": "",
        "idempotencyKey": key, "client": {"submittedAt": "2026-11-22T07:00:00Z", "userAgent": "t"}}
    assert refused(lambda: driver.store.record_decision(authorization(payload, "h" * 20), OWNER, check=check)).code == "late_opinions_unacknowledged"
    driver.store.record_decision(authorization({**payload, "acknowledgedLateOpinions": [listed[0]["key"]]}, "i" * 20), OWNER, check=check)
    record = driver.advance(NAME)
    assert len(publish_calls(driver)) == len(gate["data"]["deployments"]) and record["stages"]["wait.confirm"]["state"] == "waiting"
    granted = weekly(tmp_path, "publish-authorization.json")
    assert granted["humanApproval"] is True and [item["gateId"] for item in granted["acknowledgedLateOpinions"]] == ["l3.review.zh-Hans"]
    assert weekly(tmp_path, "reviews/zh-Hans.json") == zh, "the opinion was kept and changed nothing that was approved"

    # ---- 22:50 the page is live: each language on somebody's own phone
    ann, ben, cam, owner = people(CONFIRM)
    for page, locale in ((ann, "zh-Hans"), (ben, "ko"), (cam, "es")):
        page.choose(f"{locale}:plays", "ok", device=PHONE)
        page.choose(f"{locale}:captions", "ok", device=PHONE)
        page.done()
    owner.decide(key="j" * 20)
    record = driver.advance(NAME)
    assert record["state"] == "published"
    confirmed = weekly(tmp_path, "device-confirmation.json")
    assert confirmed["humanApproval"] is True and confirmed["reviewEvents"]["reviewers"] == ["ann@example.com", "ben@example.com", "cam@example.com"]
    assert confirmed["items"]["locales"]["ko"]["items"] == {"plays": "ok", "captions": "ok", "english": "default_ok", "app": "default_ok"}
    assert "不是现场验收" in confirmed["scope"]

    # ---- what the evening left behind
    for gate_id in (KICKOFF, ENGLISH, "l3.review.zh-Hans", "l3.review.ko", "l3.review.es", CONFIRM):
        assert driver.store.gate(NAME, gate_id)["state"] == "applied" and evidence_of(driver, gate_id), gate_id
    assert evidence_of(driver, PUBLISH) == [], "the authorization is one decision of the owner, not review events"
    sent = titles(driver)
    assert len([title for title in sent if "审核意见不一致" in title]) == 2 and len([title for title in sent if "批准之后收到新意见" in title]) == 1
    assert not [title for title in sent if "失败" in title or "决定没有生效" in title or "有审核操作没有计入" in title]
    assert sent[-1].startswith("[同行] 完成 · ")
    log = (driver.store.production_dir(NAME) / "events.ndjson").read_text(encoding="utf-8")
    assert '"stage.failed"' not in log and log.count('"decision.late_opinions"') == 1
