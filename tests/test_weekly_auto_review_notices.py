"""What the driver tells the people who are not on the page when several reviewers work on one step.

Three notices (docs/design/multi-reviewer-review-events.zh.md, rollout step 5):

- two reviewers disagree on an open step and somebody has to settle it: once per new place;
- a step is reopened by a new opinion, or opinions arrive after an approval: one notice per step
  for a burst, the rest goes out with the driver's next pass after a few minutes;
- somebody who may sign in but is not listed as a reviewer of the step saved actions: they are
  kept, not counted, and the owner is told once per sign-in, without the sign-in in any log.

The real driver runs; pages are simulated the way `apps/review-web` sends events.
"""
import datetime as dt
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from review_events_helpers import Page, viewer  # noqa: E402
from test_weekly_auto import driver, start  # noqa: E402,F401  (driver is a fixture)
from test_weekly_auto_review_events import GATE, NAME, opened, page  # noqa: E402
import review_events  # noqa: E402
import review_gates  # noqa: E402
import weekly_auto  # noqa: E402

KICKOFF = "l0.decisions"
ANN, BEN, CAM = viewer("ann"), viewer("ben"), viewer("cam")
OWNER = viewer("owner", "local")
DISAGREE, REOPENED, LATE, UNLISTED = "审核意见不一致", "按新意见重开", "批准之后收到新意见", "有审核操作没有计入"


def sent(driver, word):
    return [message for message in driver._notifier.messages if word in message.title]


def minutes_pass(driver, minutes=weekly_auto.NOTICE_GAP_MINUTES + 1):
    """Move every 'told at' of the multi-reviewer notices into the past, as if the driver's next pass came that much later."""
    record = driver.store.production(NAME)
    for slots in record.get("reviewNotices", {}).values():
        for slot in slots.values():
            if slot.get("at"):
                slot["at"] = (dt.datetime.fromisoformat(slot["at"]) - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")
    driver.store.write_production(record)


def log_text(driver):
    return (driver.store.production_dir(NAME) / "events.ndjson").read_text(encoding="utf-8")


# ---------------------------------------------------------------- a disagreement on an open step
def test_a_disagreement_is_told_once_a_new_place_waits_a_few_minutes_and_a_settled_one_is_quiet(driver, tmp_path):
    opened(driver)
    ann, ben, owner = page(driver, ANN), page(driver, BEN), page(driver, OWNER)
    ann.flag("u0003", "听不清")                                  # one reviewer's open question is not a disagreement
    first = ann.propose("u0001", "Good morning, dear church.")
    driver.advance(NAME)
    assert sent(driver, DISAGREE) == []

    second = ben.propose("u0001", "Good morning church.")
    assert review_events.disagreements(owner.state()) == ["text:u0001"]
    driver.advance(NAME)
    told = sent(driver, DISAGREE)
    assert [message.title for message in told] == ["[同行] 审核意见不一致 · 英文表"]
    assert "有 1 处" in told[0].body and "定下来" in told[0].body and "example.com" not in told[0].body
    driver.advance(NAME), driver.advance(NAME)
    assert len(sent(driver, DISAGREE)) == 1, "the same place is not news on the next pass"

    ann.remove("u0008"), ben.send("text", ben.row("u0008")["textKey"], "keep", "cut")
    assert review_events.disagreements(owner.state()) == ["cut:u0008", "text:u0001"]
    driver.advance(NAME)
    assert len(sent(driver, DISAGREE)) == 1, "a second place within minutes waits"
    minutes_pass(driver)
    driver.advance(NAME)
    told = sent(driver, DISAGREE)
    assert len(told) == 2 and "有 2 处" in told[1].body, "one notice for what is open by then"

    owner.resolve("u0001", first, [first, second])
    minutes_pass(driver)
    driver.advance(NAME)
    assert review_events.disagreements(owner.state()) == ["cut:u0008"] and len(sent(driver, DISAGREE)) == 2, "one settled, the other was told"
    assert '"review.disagreement"' in log_text(driver)


def test_two_different_answers_on_the_kickoff_are_told_and_the_same_question_again_after_it_was_settled(driver, tmp_path):
    start(driver)
    ann, ben, owner = (Page(driver.store, NAME, KICKOFF, who) for who in (ANN, BEN, OWNER))
    first = ann.choose("publish", "dev_review")
    driver.advance(NAME)
    assert sent(driver, DISAGREE) == []
    second = ben.choose("publish", "production_page")
    driver.advance(NAME)
    assert [message.title for message in sent(driver, DISAGREE)] == ["[同行] 审核意见不一致 · 开工决定"]

    owner.settle("publish", "dev_review", [first, second])
    driver.advance(NAME)
    assert review_events.disagreements(owner.state()) == []
    ben.choose("publish", "production_page")               # after the owner settled it: a new position, a new disagreement
    assert review_events.disagreements(owner.state()) == ["field:publish"]
    driver.advance(NAME)
    assert len(sent(driver, DISAGREE)) == 1, "within minutes of the first notice"
    minutes_pass(driver)
    driver.advance(NAME)
    assert len(sent(driver, DISAGREE)) == 2


# ---------------------------------------------------------------- reopened more than once, opinions after an approval
def test_a_step_reopened_twice_within_minutes_is_told_once_and_once_more_after_them(driver, tmp_path):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ann.done()
    ben.decide(key="b" * 20)
    ann.propose("u0008", "So hold on to this.")                 # a wording the approver never saw
    driver.advance(NAME)
    assert len(sent(driver, REOPENED)) == 1

    ben.load()
    ben.decide(key="c" * 20, confirm_unfinished=True)
    ann.propose("u0006", "And keep going.")
    driver.advance(NAME)
    assert driver.store.gate(NAME, GATE)["state"] == "open"
    assert len(sent(driver, REOPENED)) == 1, "the second reopening within minutes is held back"
    assert '"notice.held"' in log_text(driver)
    driver.advance(NAME)
    assert len(sent(driver, REOPENED)) == 1
    minutes_pass(driver)
    driver.advance(NAME)
    assert len(sent(driver, REOPENED)) == 2, "the step still waits: say so once"
    minutes_pass(driver)
    driver.advance(NAME)
    assert len(sent(driver, REOPENED)) == 2


def test_a_held_back_reopening_is_dropped_when_the_step_went_through_meanwhile(driver, tmp_path):
    opened(driver)
    ann, ben = page(driver, ANN), page(driver, BEN)
    ben.answer("s01", "as_spoken")
    ann.done()
    ben.decide(key="b" * 20)
    ann.propose("u0008", "So hold on to this.")
    driver.advance(NAME)
    ben.load()
    ben.decide(key="c" * 20, confirm_unfinished=True)
    ann.propose("u0006", "And keep going.")
    driver.advance(NAME)
    assert driver.store.production(NAME)["reviewNotices"][GATE]["reopened"]["held"] == 1
    ben.load(), ann.done()
    ben.decide(key="d" * 20)
    driver.advance(NAME)
    assert driver.store.gate(NAME, GATE)["state"] == "applied"
    minutes_pass(driver)
    driver.advance(NAME)
    assert len(sent(driver, REOPENED)) == 1, "nothing is left to say about a step that was approved"


def test_opinions_after_an_approval_within_minutes_are_one_notice_and_the_rest_follows(driver, tmp_path):
    start(driver)
    owner, ann, ben = (Page(driver.store, NAME, KICKOFF, who) for who in (OWNER, ANN, BEN))
    owner.decide(key="k" * 20)
    driver.advance(NAME)
    ann.choose("publish", "dev_review")
    driver.advance(NAME)
    told = sent(driver, LATE)
    assert len(told) == 1 and "有 1 条" in told[0].body
    ben.choose("sync", "tail_gap"), ben.choose("form", "single_dub")
    driver.advance(NAME), driver.advance(NAME)
    assert len(sent(driver, LATE)) == 1, "more within minutes of the notice waits"
    shown = driver.store.production(NAME)["lateOpinionsShown"]
    assert shown[f"{KICKOFF}#r{driver.store.gate(NAME, KICKOFF)['revision']}"] == 3, "what a later step lists does not wait; counted for this version"
    minutes_pass(driver)
    driver.advance(NAME)
    told = sent(driver, LATE)
    assert len(told) == 2 and "有 3 条" in told[1].body
    minutes_pass(driver)
    driver.advance(NAME)
    assert len(sent(driver, LATE)) == 2


# ---------------------------------------------------------------- somebody who is not listed as a reviewer
def test_a_sign_in_the_roster_does_not_list_is_told_to_the_owner_once_without_the_address_in_the_log(driver, tmp_path):
    opened(driver)
    roster = {"schemaVersion": "sermon-reviewers-v1", "reviewers": [
        {"id": "r1", "name": "Reviewer one", "logins": ["ann@example.com"], "roles": ["review", "approve", "resolve", "owner"]}]}
    review_gates.write_json(driver.store.root / review_events.ROSTER_NAME, roster)
    ann, cam = page(driver, ANN), page(driver, CAM)
    ann.propose("u0001", "Good morning, dear church.")
    driver.advance(NAME)
    assert sent(driver, UNLISTED) == []
    cam.propose("u0008", "So hold on."), cam.flag("u0003", "听不清")
    assert ann.state()["uncounted"] == 2
    driver.advance(NAME), driver.advance(NAME)
    told = sent(driver, UNLISTED)
    assert [message.title for message in told] == ["[同行] 有审核操作没有计入 · 英文表"]
    assert "c***@example.com" in told[0].body and "cam@example.com" not in told[0].body and "2 条" in told[0].body
    assert "没有计入" in told[0].body and "加进名单" in told[0].body
    assert '"review.unlisted_reviewer"' in log_text(driver) and "cam@" not in log_text(driver) and "c***" not in log_text(driver)
    assert sent(driver, DISAGREE) == [], "what is not counted is no position"

    roster["reviewers"].append({"id": "r3", "name": "Reviewer three", "logins": ["cam@example.com"], "roles": ["review"]})
    review_gates.write_json(driver.store.root / review_events.ROSTER_NAME, roster)
    cam.propose("u0006", "And keep going.")
    driver.advance(NAME)
    assert ann.state()["uncounted"] == 0 and len(sent(driver, UNLISTED)) == 1


def test_without_a_roster_every_sign_in_is_a_reviewer_and_nobody_is_reported(driver, tmp_path):
    opened(driver)
    page(driver, CAM).propose("u0008", "So hold on.")
    driver.advance(NAME)
    assert sent(driver, UNLISTED) == [] and page(driver, ANN).state()["uncounted"] == 0
