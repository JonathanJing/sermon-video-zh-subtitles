"""Review events through the hosted site: reviewers there see each other at once, the production Mac
takes their events into its own log and writes its records back, and both entries end up with the
same events in the same order.

The site is the real function core (services/review/core.mjs) on a node process with the database in
memory; the Mac's side is the real sync (tools/ops/review_cloud_sync.py) and the real event store.
What is not covered here: Firestore and Cloud Storage themselves, and a deployed function."""
import datetime as dt
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_cloud_sync as sync_module  # noqa: E402
import review_events  # noqa: E402
import review_fold  # noqa: E402
import review_gates  # noqa: E402
from hosted_review_site import HostedPage, HttpCloud, Site, decision_from, node_missing  # noqa: E402
from review_events_helpers import Page, viewer  # noqa: E402
from test_review_events import BINDINGS, GATE, PRODUCTION, table  # noqa: E402

pytestmark = pytest.mark.skipif(node_missing(), reason="node is not installed")
KEY = f"{PRODUCTION}~{GATE}"
LOGINS = {"ann@example.com", "ben@example.com", "cam@example.com", "owner@example.com"}


@pytest.fixture
def site():
    site = Site()
    yield site
    site.close()


@pytest.fixture
def mac(tmp_path, site):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": None, "speaker": None}})
    data, index = table()
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=data,
                    events={"enabled": True, "policy": {}}, index=index)
    return store


def make_sync(store, site, started=None, **options):
    options.setdefault("events", True)
    return sync_module.Sync(store, HttpCloud(site), allow_logins=LOGINS, on_decision=(started.append if started is not None else None),
                            now=lambda: dt.datetime(2026, 12, 6, 5, 0, tzinfo=dt.timezone.utc), **options)


def folded(page: HostedPage) -> dict:
    """The state a hosted page computes from the records it has read."""
    return review_fold.fold(review_events.fold_table("english", page.gate["data"]), page.records(), page.gate["events"]["policy"])


def result(state: dict):
    return state["edits"], state["scripture"], [(row["id"], row["text"]["status"], row["cut"]["status"]) for row in state["rows"]], \
        sorted((p["actor"], p["done"]) for p in state["participants"])


def cloud_events(site) -> dict:
    return site.dump()["events"]


def test_reviewers_on_the_site_see_each_other_while_the_mac_is_away_and_the_mac_catches_up(mac, site):
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann, ben = HostedPage(site, PRODUCTION, GATE, "ann"), HostedPage(site, PRODUCTION, GATE, "ben")
    assert ann.gate["events"]["enabled"] and ann.gate["events"]["viewer"] == {"actor": "ann@example.com", "name": None, "roles": ["review", "approve"]}
    assert "reviewersJson" not in ann.gate and "reviewersJson" not in json.dumps(ann.gate)

    # the Mac is away: nothing below reaches it, and the two still see each other's work at once
    proposal = ann.propose("u0002", "The city had 12 gates.")
    assert ann.last["counted"] and ann.last["foldVersion"] == review_fold.FOLD_VERSION
    [seen] = ben.records()
    assert seen["provisional"] and seen["actor"] == "ann@example.com" and seen["actorName"] == "Ann" and seen["event"]["eventId"] == proposal
    ben.accept("u0002", target=proposal)
    state = folded(ann)
    assert state["edits"]["replace"] == {"u0002": "The city had 12 gates."}
    assert next(row for row in state["rows"] if row["id"] == "u0002")["text"]["endorsers"] == ["ann@example.com", "ben@example.com"]
    assert events.log(PRODUCTION, GATE).lines() == [] and ann.cursor == "0"
    assert all(doc["state"] == "queued" and doc["queue"] == KEY for doc in cloud_events(site).values())

    # the Mac comes back: the events go into its log, and its records go back onto the same documents
    sync.once([PRODUCTION])
    lines = events.log(PRODUCTION, GATE).lines()
    assert [line["entry"] for line in lines] == ["cloud", "cloud"] and [line["actor"] for line in lines] == ["ann@example.com", "ben@example.com"]
    assert lines[0]["viewer"]["source"] == "google" and lines[0]["resultKey"] and lines[0]["cloudId"] in cloud_events(site)
    docs = cloud_events(site)
    assert len(docs) == 2 and sorted(doc["seq"] for doc in docs.values()) == [1, 2]
    assert all(doc["state"] == "recorded" and doc["queue"] is None and doc["eventJson"] for doc in docs.values()), "the stored event text is still there"
    records = ann.records()
    assert not any(record.get("provisional") for record in records) and ann.cursor == "2"
    assert all(record["contentSha256"] for record in records) and records[0]["resultKey"] == lines[0]["resultKey"]
    assert result(folded(ann)) == result(folded(ben)) == result(events.state(PRODUCTION, GATE))
    sync.once([PRODUCTION])
    assert len(events.log(PRODUCTION, GATE).lines()) == 2 and len(cloud_events(site)) == 2, "another pass changes nothing"


def test_a_reviewer_on_each_entry_end_up_with_the_same_events_in_the_same_order(mac, site):
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann = HostedPage(site, PRODUCTION, GATE, "ann")                    # on the hosted site
    ben = Page(mac, PRODUCTION, GATE, viewer("ben"))                   # over Tailscale, straight to the Mac
    first = ben.propose("u0001", "Good morning, dear church.")
    second = ann.propose("u0002", "The city had 12 gates.")
    ben.remove("u0003")
    assert [record["event"]["eventId"] for record in ann.records()] == [second], "what went to the Mac is on the site only after a pass"
    sync.once([PRODUCTION])
    local = events.since(PRODUCTION, GATE, "0", viewer("ben"))
    hosted = ann.records()
    by_order = sorted(cloud_events(site).values(), key=lambda doc: doc["seq"])
    assert [doc["eventId"] for doc in by_order] == [record["event"]["eventId"] for record in local["events"]]
    assert {record["event"]["eventId"] for record in hosted} == {record["event"]["eventId"] for record in local["events"]} and first in ann.known
    assert ann.cursor == local["cursor"] == "3"
    assert sorted(json.dumps(record, sort_keys=True) for record in hosted) == sorted(json.dumps(record, sort_keys=True) for record in local["events"])
    assert result(folded(ann)) == result(ben.state())
    assert result(ben.state())[0] == {"replace": {"u0001": "Good morning, dear church.", "u0002": "The city had 12 gates."}, "mergeWithPrevious": [], "drop": ["u0003"]}


def test_the_same_event_sent_through_both_entries_counts_once(mac, site):
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann = HostedPage(site, PRODUCTION, GATE, "ann")
    event = ann.event("text", ann.row("u0002")["textKey"], "propose", text="The city had 12 gates.")
    # the page's waiting list went out over Tailscale first, then the same list went to the site
    events.accept(PRODUCTION, GATE, [event], {"login": "ann@example.com", "name": "Ann", "source": "tailscale"})
    assert ann.post([event])[0] == 200
    sync.once([PRODUCTION])
    assert len(events.log(PRODUCTION, GATE).lines()) == 1
    docs = cloud_events(site)
    assert sorted(doc["state"] for doc in docs.values()) == ["duplicate", "recorded"]
    assert [doc.get("seq") for doc in docs.values() if doc["state"] == "duplicate"] == [None]
    [record] = ann.records()
    assert not record.get("provisional") and record["event"]["eventId"] == event["eventId"]
    # and the other way round: an event the Mac took from the site, sent again over Tailscale
    other = ann.event("text", ann.row("u0001")["textKey"], "accept", target="base")
    ann.post([other])
    sync.once([PRODUCTION])
    again = events.accept(PRODUCTION, GATE, [other], {"login": "ann@example.com", "name": "Ann", "source": "tailscale"})
    assert again["stored"] == [other["eventId"]] and again["added"] == 0
    sync.once([PRODUCTION])
    assert len(events.log(PRODUCTION, GATE).lines()) == 2 and len(ann.records()) == 2 and len(cloud_events(site)) == 3


def test_an_event_the_mac_refuses_never_counts_anywhere(mac, site):
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann, ben = HostedPage(site, PRODUCTION, GATE, "ann"), HostedPage(site, PRODUCTION, GATE, "ben")
    broken = ann.event("text", ann.row("u0002")["textKey"], "propose")            # a proposal with no text: the envelope is fine
    status, reply = ann.post([broken, {"schemaVersion": "sermon-review-event-v1", "eventId": "x"}])
    assert status == 200 and reply["stored"] == [broken["eventId"]] and reply["refused"][0]["code"] == "invalid_event"
    assert len(ben.records()) == 1, "until the Mac has looked, the site shows it"
    sync.once([PRODUCTION])
    [doc] = cloud_events(site).values()
    assert doc["state"] == "refused" and doc["refusal"]["code"] == "invalid_event" and doc["queue"] is None
    assert events.log(PRODUCTION, GATE).lines() == [] and ben.records() == []


def test_an_approval_on_the_site_is_checked_against_every_event_the_site_holds(mac, site):
    started = []
    sync, events = make_sync(mac, site, started), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann, ben = HostedPage(site, PRODUCTION, GATE, "ann"), HostedPage(site, PRODUCTION, GATE, "ben")
    ann.propose("u0002", "The city had 12 gates.")
    ann.done()
    # Ben approves seconds later: the Mac has seen none of this yet
    status, reply = ben.decide(decision_from(ben.gate, folded(ben), key="hosted-approval-0001"))
    assert status == 202 and reply["outcome"] == "queued"
    assert ann.pull()["gate"]["state"] == "submitted", "Ann's page learns the step was submitted"
    report = sync.once([PRODUCTION])
    assert report["pulled"] == [PRODUCTION] and started == [PRODUCTION]
    assert len(events.log(PRODUCTION, GATE).lines()) == 2, "events first, then the decision"
    [pending] = mac.pending(PRODUCTION)
    assert pending["reviewer"]["login"] == "ben@example.com" and pending["decision"]["payload"]["edits"]["replace"] == {"u0002": "The city had 12 gates."}
    assert mac.gate(PRODUCTION, GATE)["state"] == "submitted"
    [decision] = [doc for doc in site.dump()["decisions"].values() if str(doc.get("decisionId", "")).startswith("c-")]  # receipts live in the same collection
    assert decision["state"] == "recorded" and decision["localDecisionId"] == pending["decisionId"]


def test_an_approval_on_the_site_that_missed_someone_elses_change_is_refused_with_the_reason(mac, site):
    started = []
    sync = make_sync(mac, site, started)
    sync.once([PRODUCTION])
    ben = HostedPage(site, PRODUCTION, GATE, "ben")
    stale = decision_from(ben.gate, folded(ben), key="hosted-approval-0002")       # nothing changed, as far as Ben's page knows
    Page(mac, PRODUCTION, GATE, viewer("cam")).propose("u0001", "Good morning, dear church.")   # Cam, over Tailscale, a moment earlier
    assert ben.decide(stale)[0] == 202
    sync.once([PRODUCTION])
    [decision] = [doc for doc in site.dump()["decisions"].values() if str(doc.get("decisionId", "")).startswith("c-")]  # receipts live in the same collection
    assert decision["state"] == "refused" and decision["refusal"]["code"] == "state_changed"
    assert mac.pending(PRODUCTION) == [] and started == [] and mac.gate(PRODUCTION, GATE)["state"] == "open"
    shown = ben.load()
    assert shown["state"] == "open" and shown["lastDecision"]["outcome"] == "failed" and shown["lastDecision"]["message"] == decision["refusal"]["message"]
    # Ben's page reads Cam's change and the same button now sends a decision the Mac accepts
    status, _ = ben.decide(decision_from(ben.gate, folded(ben), key="hosted-approval-0003", confirm_unfinished=True))
    assert status == 202
    sync.once([PRODUCTION])
    assert len(mac.pending(PRODUCTION)) == 1 and started == [PRODUCTION]


def test_with_events_off_for_the_site_it_takes_one_decision_and_cannot_overrule_events_made_over_tailscale(mac, site):
    sync = make_sync(mac, site, events=False)
    sync.once([PRODUCTION])
    mirror = site.dump()["gates"][KEY]
    assert "events" not in json.loads(mirror["gateJson"]) and "reviewersJson" not in mirror
    ben = HostedPage(site, PRODUCTION, GATE, "ben")
    assert "events" not in ben.gate
    status, reply = ben.post([ben.event("text", ben.row("u0001")["textKey"], "accept", target="base")])
    assert status == 409 and reply["code"] == "events_disabled"
    Page(mac, PRODUCTION, GATE, viewer("ann")).propose("u0002", "The city had 12 gates.")
    legacy = decision_from({**ben.gate, "events": {"foldVersion": 1}}, {"participants": [], "edits": {}, "scripture": [], "counts": {}}, key="hosted-legacy-00001")
    legacy["payload"] = {"edits": {"replace": {}, "mergeWithPrevious": [], "drop": []}}
    assert ben.decide(legacy)[0] == 202
    sync.once([PRODUCTION])
    [decision] = [doc for doc in site.dump()["decisions"].values() if str(doc.get("decisionId", "")).startswith("c-")]  # receipts live in the same collection
    assert decision["state"] == "refused" and decision["refusal"]["code"] == "page_outdated"
    assert mac.pending(PRODUCTION) == [] and site.dump()["events"] == {}, "and nothing about events went to the site"


def test_with_a_roster_the_site_knows_who_is_who_and_whose_work_does_not_count_yet(mac, site):
    roster = {"schemaVersion": "sermon-reviewers-v1", "reviewers": [
        {"id": "r-ann", "name": "Ann A.", "logins": ["ann@example.com", "ann@tailnet.example"], "roles": ["review", "approve"]},
        {"id": "r-owner", "name": "Owner", "logins": ["owner@example.com"], "roles": ["review", "approve", "resolve", "owner"]}]}
    review_gates.write_json(mac.root / review_events.ROSTER_NAME, roster)
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann, ben = HostedPage(site, PRODUCTION, GATE, "ann"), HostedPage(site, PRODUCTION, GATE, "ben")
    assert ann.gate["events"]["viewer"] == {"actor": "r-ann", "name": "Ann A.", "roles": ["review", "approve"]}
    assert ben.gate["events"]["viewer"] is None and ann.gate["events"]["names"] == {"r-ann": "Ann A.", "r-owner": "Owner"}
    ann.propose("u0002", "The city had 12 gates.")
    ben.propose("u0002", "The city has twelve gates.")
    assert ann.last["counted"] is True and ben.last["counted"] is False
    assert sorted(str(record["actor"]) for record in ann.records()) == ["None", "r-ann"]
    assert folded(ann)["edits"]["replace"] == {"u0002": "The city had 12 gates."}, "an unknown sign-in is kept and not counted, on the site as on the Mac"
    sync.once([PRODUCTION])
    assert result(folded(ann)) == result(events.state(PRODUCTION, GATE)) and events.state(PRODUCTION, GATE)["uncounted"] == 1
    # one identity over Tailscale and one on the site are the same reviewer
    Page(mac, PRODUCTION, GATE, {"login": "ann@tailnet.example", "name": "Ann", "source": "tailscale"}).accept("u0001")
    sync.once([PRODUCTION])
    assert {record["actor"] for record in ann.records() if record["actor"]} == {"r-ann"}
    # the owner adds Ben: his earlier work counts from now on, on both sides
    roster["reviewers"].append({"id": "r-ben", "name": "Ben B.", "logins": ["ben@example.com"], "roles": ["review"]})
    review_gates.write_json(mac.root / review_events.ROSTER_NAME, roster)
    sync.once([PRODUCTION])
    fresh = HostedPage(site, PRODUCTION, GATE, "ben")
    assert fresh.gate["events"]["viewer"]["actor"] == "r-ben"
    assert sorted(record["actor"] for record in fresh.records()) == ["r-ann", "r-ann", "r-ben"]
    assert result(folded(fresh)) == result(events.state(PRODUCTION, GATE))
    assert next(row for row in folded(fresh)["rows"] if row["id"] == "u0002")["text"]["status"] == "pending"


def test_an_opinion_sent_to_the_site_after_the_step_was_applied_reaches_the_driver(mac, site):
    started = []
    sync, events = make_sync(mac, site, started), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann = HostedPage(site, PRODUCTION, GATE, "ann")
    mac.set_state(PRODUCTION, GATE, "applied")
    ann.propose("u0002", "The city had 12 gates.")
    report = sync.once([PRODUCTION])
    assert report["pulled"] == [PRODUCTION] and started == [PRODUCTION], "the driver is started so the owner is told"
    [line] = events.log(PRODUCTION, GATE).lines()
    assert line["arrivedAfter"] == {"state": "applied", "revision": 1}
    assert events.late(PRODUCTION, GATE)["changes"] is True
    [record] = ann.records()
    assert record["arrivedAfter"]["state"] == "applied" and ann.last_pull["gate"]["state"] == "applied"


def test_a_push_that_fails_half_way_resumes_without_a_gap_or_a_second_copy(mac, site, monkeypatch):
    monkeypatch.setattr(sync_module, "EVENT_PUSH_BATCH", 2)
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ben = Page(mac, PRODUCTION, GATE, viewer("ben"))
    for row_id in ("u0001", "u0002", "u0003"):
        ben.accept(row_id)
    ben.propose("u0002", "The city had 12 gates.")
    ben.done()
    ann = HostedPage(site, PRODUCTION, GATE, "ann")
    commits = sync.cloud.put_events

    def failing(docs, calls=[]):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("the network went away")
        return commits(docs)
    monkeypatch.setattr(sync.cloud, "put_events", failing)
    with pytest.raises(OSError):
        sync.once([PRODUCTION])
    assert [record["event"]["act"] for record in ann.records()] == ["accept", "accept"] and ann.cursor == "2", "whole commits only"
    restarted = make_sync(mac, site)                                    # the pass never saved how far it got
    restarted.once([PRODUCTION])
    docs = cloud_events(site)
    assert len(docs) == 5 and sorted(doc["seq"] for doc in docs.values()) == [1, 2, 3, 4, 5]
    assert [record["event"]["eventId"] for record in sorted(ann.records(), key=lambda r: r["receivedAt"])] and ann.cursor == "5"
    assert result(folded(ann)) == result(events.state(PRODUCTION, GATE))


def test_a_long_backlog_is_taken_in_and_read_in_pages(mac, site, monkeypatch):
    monkeypatch.setattr(HttpCloud, "EVENT_QUERY_LIMIT", 4)
    sync, events = make_sync(mac, site), review_events.EventStore(mac)
    sync.once([PRODUCTION])
    ann = HostedPage(site, PRODUCTION, GATE, "ann")
    for n in range(11):                                                 # the Mac was away for a while
        ann.send("audio", ann.row("u0001")["audioKey"], "listen", listen={"from": n, "to": n + 1, "rate": 1, "basis": "clip"})
    sync.once([PRODUCTION])
    assert len(events.log(PRODUCTION, GATE).lines()) == 11
    docs = cloud_events(site)
    assert sorted(doc["seq"] for doc in docs.values()) == list(range(1, 12)) and all(doc["queue"] is None for doc in docs.values())
    assert len(ann.records()) == 11 and ann.cursor == "11"


def test_a_track_shared_on_the_site_adds_up_while_the_mac_is_away_and_the_mac_agrees(tmp_path, site):
    """Two reviewers on the hosted site each play a part of one track. Their pages add the two up from
    what the site holds; the Mac, once back, computes the same from its own log and takes the decision."""
    from test_review_web_browser import TRACK_GATE, track_step
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": None, "speaker": None}})
    track_step(store, tmp_path / "run")
    started = []
    sync, events = make_sync(store, site, started), review_events.EventStore(store)
    sync.once([PRODUCTION])
    ann, ben = HostedPage(site, PRODUCTION, TRACK_GATE, "ann"), HostedPage(site, PRODUCTION, TRACK_GATE, "ben")
    assert ann.gate["kind"] == "track" and ann.gate["events"]["policy"]["wholeTrack"] == "combined"
    assert len(ann.gate["data"]["track"]["key"]) == 64 and all(len(row["dubKey"]) == 64 for row in ann.gate["data"]["rows"])
    page_state = lambda page: review_fold.fold(review_events.fold_table("track", page.gate["data"]), page.records(), page.gate["events"]["policy"])

    ann.listen(0, 6.6)
    ben.listen(6, 12)
    mark = ben.issue("s0004", "结尾有杂音", "audio")
    seen = page_state(ann)
    assert all(record["provisional"] for record in ann.records()), "the Mac has taken none of this in yet"
    heard = seen["listening"]
    assert (heard["mode"], heard["scope"], heard["wholeTrackAlone"]) == ("whole_track", "combined", [])
    assert [(entry["actor"], entry["secondsAt1x"]) for entry in heard["reviewers"]] == [("ann@example.com", 7), ("ben@example.com", 6)]
    assert seen["issueIds"] == ["s0004"] and seen["marks"]["s0004"] == {"tags": ["audio"], "note": "结尾有杂音"} and mark

    # Ann sends the track back from the site; the Mac takes the events first and then the decision
    status, reply = ann.decide(decision_from(ann.gate, seen, key="hosted-track-0001", verdict="changes_requested", confirm_unfinished=True))
    assert status == 202 and reply["outcome"] == "queued"
    sync.once([PRODUCTION])
    assert started == [PRODUCTION] and len(events.log(PRODUCTION, TRACK_GATE).lines()) == 3
    mine = events.state(PRODUCTION, TRACK_GATE)
    assert mine["listening"] == page_state(ben)["listening"] and mine["marks"] == seen["marks"], "the page and the Mac computed the same thing"
    assert not any(record.get("provisional") for record in ben.records())
    [pending] = store.pending(PRODUCTION)
    assert pending["reviewer"]["login"] == "ann@example.com" and pending["decision"]["payload"]["issueIds"] == ["s0004"]
    review_events.check_decision(mine, pending["decision"], actor=None, recheck=True)
    assert store.gate(PRODUCTION, TRACK_GATE)["state"] == "submitted"


def test_answers_given_on_the_site_are_shared_while_the_mac_is_away_and_the_mac_agrees(tmp_path, site):
    """The check after publishing through the hosted site: two reviewers each look at a language on
    the site, one reports a problem, a third reads the other way on the same item. Their pages
    compute the answers from what the site holds; the Mac, once back, computes the same and takes
    the report."""
    confirm = "l4.device-confirm"
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": None, "speaker": None}})
    bindings = {"pageId": "page-20261206", "contentSha256": "c" * 64}
    data = {"pageId": "page-20261206", "locales": [{"locale": "zh-Hans"}, {"locale": "ko"}], "items": [{"key": "plays"}, {"key": "captions"}]}
    index = review_events.fields_table(data, [{"id": f"{entry['locale']}:{item['key']}", "default": "default_ok", "about": bindings, "allowed": ["ok", "problem"]}
                                              for entry in data["locales"] for item in data["items"]], [])
    store.open_gate(PRODUCTION, gate_id=confirm, kind="confirm", title="发布后确认", bindings=bindings, data=data,
                    events={"enabled": True, "policy": {}}, index=index)
    started = []
    sync, events = make_sync(store, site, started), review_events.EventStore(store)
    sync.once([PRODUCTION])
    ann, ben, cam = (HostedPage(site, PRODUCTION, confirm, name) for name in ("ann", "ben", "cam"))
    assert ann.gate["kind"] == "confirm" and [field["id"] for field in ann.gate["data"]["fields"]] == ["zh-Hans:plays", "zh-Hans:captions", "ko:plays", "ko:captions"]
    key = {field["id"]: field["key"] for field in ann.gate["data"]["fields"]}
    page_state = lambda page: review_fold.fold(review_events.fold_table("confirm", page.gate["data"]), page.records(), page.gate["events"]["policy"])

    ann.send("field", key["zh-Hans:plays"], "answer", value="ok")
    ben.send("field", key["ko:plays"], "answer", value="ok")
    ben.send("field", key["ko:captions"], "answer", value="problem", note="字幕慢了两句")
    seen = page_state(ann)
    assert all(record["provisional"] for record in ann.records()), "the Mac has taken none of this in yet"
    assert seen["answers"] == {"zh-Hans:plays": "ok", "zh-Hans:captions": "default_ok", "ko:plays": "ok", "ko:captions": "problem"}
    assert [(p["actor"], p["events"]) for p in seen["participants"]] == [("ann@example.com", 1), ("ben@example.com", 2)]
    cam.send("field", key["ko:captions"], "answer", value="ok")              # it was fine on Cam's phone: the two differ
    seen = page_state(ben)
    assert seen["blockers"] == [{"code": "field_pending", "fields": ["ko:captions"]}] and "ko:captions" not in seen["answers"]

    # Ben reports the problem from the site; the Mac takes the events first and then the report
    local = Page(store, PRODUCTION, confirm, viewer("ben", "google"))
    report = local.decision("changes_requested", key="hosted-confirm-0001", confirm_unfinished=True, state=seen)
    report["payload"]["locales"]["ko"]["items"]["captions"] = "disputed"       # as confirm.mjs sends an item two reviewers answered differently
    status, reply = ben.decide(report)
    assert status == 202 and reply["outcome"] == "queued", reply
    sync.once([PRODUCTION])
    assert started == [PRODUCTION] and len(events.log(PRODUCTION, confirm).lines()) == 4
    mine = events.state(PRODUCTION, confirm)
    assert mine["answers"] == seen["answers"] and mine["blockers"] == seen["blockers"], "the page and the Mac computed the same thing"
    assert not any(record.get("provisional") for record in ann.records())
    [pending] = store.pending(PRODUCTION)
    assert pending["reviewer"]["login"] == "ben@example.com" and pending["decision"]["kind"] == "confirm"
    review_events.check_decision(mine, pending["decision"], actor=None, recheck=True)
    assert store.gate(PRODUCTION, confirm)["state"] == "submitted"
