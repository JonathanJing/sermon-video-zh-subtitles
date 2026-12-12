"""tools/ops/review_cloud_sync.py: mirror review steps to the hosted site, and bring its decisions back."""
import datetime as dt
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_cloud_sync as sync_module  # noqa: E402
import review_gates  # noqa: E402

PRODUCTION = "20261128-sermon"
GATE = "l1.english-review"
BINDINGS = {"anchorManifestJsonSha256": "ab" * 32, "sourceMediaSha256": "cd" * 32}
ROWS = {"summary": {"fileName": "x.mp4"},
        "rows": [{"id": "u0001", "english": "Hello.", "audio": "slices/u0001.wav"},
                 {"id": "u0002", "english": "Again.", "audio": "slices/u0002.wav|slices/u0001.wav"},
                 {"id": "u0003", "english": "Gone.", "audio": "slices/missing.wav", "note": "../outside.wav"}]}
REVIEWER = {"login": "me@example.com", "name": "Me", "source": "google"}


class FakeCloud:
    def __init__(self):
        self.productions, self.gates, self.objects, self.decisions = {}, {}, {}, {}
        self.puts = 0
        self.receipts = {}

    def put_production(self, production, fields):
        self.productions[production] = fields

    def put_gate(self, key, fields):
        self.puts += 1
        self.gates[key] = fields

    def put_receipt(self, key, fields):
        self.receipts[key] = fields

    def put_object(self, name, source, content_type):
        data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
        assert self.objects.get(name, (data,))[0] == data, "objects are never overwritten with other bytes"
        self.objects[name] = (bytes(data), content_type)

    def queued_decisions(self):
        return [(cid, json.loads(json.dumps(rec))) for cid, rec in sorted(self.decisions.items()) if rec["state"] == "queued"]

    def mark_decision(self, cloud_id, state, *, at, local_decision_id=None, refusal=None):
        self.decisions[cloud_id].update(state=state, handledAt=at, localDecisionId=local_decision_id, refusal=refusal)


def decision(**changes):
    value = {"schemaVersion": "sermon-review-decision-v1", "gateId": GATE, "kind": "english", "production": PRODUCTION,
             "locale": None, "revision": 1, "bindings": dict(BINDINGS), "verdict": "approved",
             "checks": {"sourceIdentity": True}, "payload": {"edits": {}}, "note": "",
             "idempotencyKey": "0123456789abcdef0123", "client": {"submittedAt": "2026-11-29T04:00:00Z", "userAgent": "test"}}
    value.update(changes)
    return value


@pytest.fixture
def setup(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-11-29"},
                            "worker": {"lastSeenAt": "2026-11-29T03:00:00+00:00", "state": "等待", "stage": "等待审核", "detail": "英文表"}})
    assets = tmp_path / "assets"
    (assets / "slices").mkdir(parents=True)
    (assets / "slices" / "u0001.wav").write_bytes(b"one")
    (assets / "slices" / "u0002.wav").write_bytes(b"two")
    (tmp_path / "outside.wav").write_bytes(b"outside")
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=ROWS,
                    assets_root=assets, summary="3 句")
    cloud, started = FakeCloud(), []
    clock = {"now": dt.datetime(2026, 11, 29, 4, 0, tzinfo=dt.timezone.utc)}
    sync = sync_module.Sync(store, cloud, allow_logins={"Me@Example.com"}, on_decision=started.append, now=lambda: clock["now"])
    return store, cloud, sync, started


def test_referenced_media_only_relative_media_paths():
    assert sync_module.referenced_media({"a": "x/y.wav|z.mp3", "b": [{"c": "img.PNG"}], "d": "/abs.wav", "e": "https://h/x.mp3",
                                         "f": "notes.txt", "g": 3}) == ["img.PNG", "x/y.wav", "z.mp3"]


def test_push_mirrors_progress_gate_and_listed_media(setup):
    store, cloud, sync, _ = setup
    report = sync.once([PRODUCTION])
    assert report["pushed"][0]["gatesPushed"] == [GATE]
    index = json.loads(cloud.productions[PRODUCTION]["indexJson"])
    assert index == store.index(PRODUCTION) and index["worker"]["stage"] == "等待审核"
    mirror = cloud.gates[f"{PRODUCTION}~{GATE}"]
    gate = json.loads(mirror["gateJson"])
    assert gate["state"] == "open" and gate["bindings"] == BINDINGS and gate["labels"]["humanApproval"] is False
    assert "viewer" not in gate and "data" not in gate and "assetsBase" not in gate
    assert sorted(mirror["assets"]) == ["slices/u0001.wav", "slices/u0002.wav"]      # missing and outside files are not uploaded
    one = mirror["assets"]["slices/u0001.wav"]
    assert one["contentType"] == "audio/wav" and cloud.objects[one["object"]][0] == b"one"
    assert json.loads(cloud.objects[f"objects/{mirror['dataSha256']}.json"][0]) == ROWS
    assert not any(data == b"outside" for data, _ in cloud.objects.values())
    assert mirror["expiresAt"] > dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


def test_push_skips_unchanged_and_sends_new_revision(setup):
    store, cloud, sync, _ = setup
    sync.once([PRODUCTION])
    sync.once([PRODUCTION])
    assert cloud.puts == 1
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings={**BINDINGS, "sourceMediaSha256": "ef" * 32},
                    data=ROWS, assets_root=store.work_root / "assets")
    sync2 = sync_module.Sync(store, cloud, now=sync.now)                               # state survives a restart
    sync2.once([PRODUCTION])
    assert cloud.puts == 2 and json.loads(cloud.gates[f"{PRODUCTION}~{GATE}"]["gateJson"])["revision"] == 2


def test_pull_records_cloud_decision_through_local_store(setup):
    store, cloud, sync, started = setup
    sync.once([PRODUCTION])
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": REVIEWER, "decision": decision()}
    report = sync.once([PRODUCTION])
    assert report["pulled"] == [PRODUCTION] and started == [PRODUCTION]
    assert cloud.decisions["c-1"]["state"] == "recorded"
    [pending] = store.pending(PRODUCTION)
    assert pending["decisionId"] == cloud.decisions["c-1"]["localDecisionId"]
    assert pending["reviewer"] == {"login": "me@example.com", "name": "Me", "source": "google"}
    assert store.gate(PRODUCTION, GATE)["state"] == "submitted"
    assert json.loads(cloud.gates[f"{PRODUCTION}~{GATE}"]["gateJson"])["state"] == "submitted"      # pushed in the same pass
    cloud.decisions["c-1"]["state"] = "queued"                                                       # a mark that was lost
    sync.once([PRODUCTION])
    assert cloud.decisions["c-1"]["state"] == "recorded" and len(store.pending(PRODUCTION)) == 1    # same idempotency key, one decision


@pytest.mark.parametrize("reviewer,body,code", [
    ({**REVIEWER, "login": "other@example.com"}, decision(), "not_a_reviewer"),
    ({**REVIEWER, "source": "tailscale"}, decision(), "not_a_reviewer"),
    (REVIEWER, decision(revision=2), "stale"),
    (REVIEWER, decision(bindings={**BINDINGS, "sourceMediaSha256": "00" * 32}), "stale"),
    (REVIEWER, decision(checks={"sourceIdentity": False}), "invalid_decision"),
    (REVIEWER, "not a dict", "invalid_decision"),
])
def test_pull_refuses_what_the_local_store_refuses(setup, reviewer, body, code):
    store, cloud, sync, started = setup
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": reviewer, "decision": body}
    sync.once([PRODUCTION])
    assert cloud.decisions["c-1"]["state"] == "refused" and cloud.decisions["c-1"]["refusal"]["code"] == code
    assert store.pending(PRODUCTION) == [] and started == []
    assert store.gate(PRODUCTION, GATE)["state"] == "open"


def test_second_decision_for_same_revision_is_refused(setup):
    store, cloud, sync, _ = setup
    store.record_decision(decision(idempotencyKey="local-0000000000000001"), {"login": "me@example.com", "name": "Me", "source": "tailscale"})
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": REVIEWER, "decision": decision()}
    sync.once([PRODUCTION])
    assert cloud.decisions["c-1"]["refusal"]["code"] == "not_open" and len(store.pending(PRODUCTION)) == 1


def test_firestore_value_encoding_round_trip():
    value = {"a": "x", "b": 3, "c": True, "d": None, "e": {"f": [1, "g"]}, "h": 1.5}
    encoded = sync_module.FirebaseCloud.encode(value)
    assert sync_module.FirebaseCloud.decode(encoded) == value
    stamp = sync_module.FirebaseCloud.encode(dt.datetime(2026, 11, 29, tzinfo=dt.timezone.utc))
    assert stamp == {"timestampValue": "2026-11-29T00:00:00Z"}


def test_agent_plist_runs_watch(tmp_path):
    args = type("A", (), {"work_root": tmp_path, "config": tmp_path / "c.json"})()
    plist = sync_module.agent_plist(args, "/usr/bin/python3")
    assert plist["KeepAlive"] is True and plist["ProgramArguments"][-3:] == ["watch", "--interval", "15"]


def test_notices_link_to_the_hosted_site_once_the_sync_is_installed():
    from types import SimpleNamespace
    import weekly_auto

    both = SimpleNamespace(local={"cloudReviewBaseUrl": "https://review.example.web.app/", "reviewBaseUrl": "https://mac.ts.net:8444"}, config={})
    assert weekly_auto.Driver.review_base(both) == "https://review.example.web.app"
    tailnet = SimpleNamespace(local={"reviewBaseUrl": "https://mac.ts.net:8444"}, config={})
    assert weekly_auto.Driver.review_base(tailnet) == "https://mac.ts.net:8444"


def test_the_source_video_is_uploaded_once_and_both_pages_share_the_object(tmp_path):
    """One file, named source/episode.mp4 by two gates: one object, one upload."""
    source_run = tmp_path / "artifacts" / "sentence-first-agent" / f"{PRODUCTION}-source"
    (source_run / "source").mkdir(parents=True)
    video = source_run / "source" / "episode.mp4"
    video.write_bytes(b"the original episode")
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {},
                            "sourceRun": f"artifacts/sentence-first-agent/{PRODUCTION}-source"})
    assets = tmp_path / "assets"
    assets.mkdir()
    for gate, kind in (("l0.decisions", "decisions"), ("l1.english-review", "english")):
        store.open_gate(PRODUCTION, gate_id=gate, kind=kind, title="审核", bindings={"sourceMediaSha256": "ab" * 32},
                        data={"source": {"video": "source/episode.mp4"}}, assets_root=assets)
    cloud = FakeCloud()
    sync = sync_module.Sync(store, cloud, now=lambda: dt.datetime(2026, 11, 29, 4, 0, tzinfo=dt.timezone.utc))
    sync.once([PRODUCTION])
    video_objects = [name for name, (data, _) in cloud.objects.items() if data == b"the original episode"]
    assert len(video_objects) == 1 and video_objects[0].endswith(".mp4")
    for gate in ("l0.decisions", "l1.english-review"):
        assets_map = cloud.gates[f"{PRODUCTION}~{gate}"]["assets"]
        assert assets_map["source/episode.mp4"]["object"] == video_objects[0]


def test_another_reviewers_decision_notifies_the_owner_once_and_is_logged(setup, tmp_path, monkeypatch):
    store, cloud, sync, _ = setup
    monkeypatch.setattr(sync_module, "SUPPORT", tmp_path / "support")
    calls = []

    def announce(payload):
        calls.append(payload)
        return {"bark-iphone": True, "bark-mac": True, "email": True}

    other = sync_module.Sync(store, cloud, owner_emails={"owner@example.com"}, notify_other=announce, now=sync.now)
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": {"login": "other@example.com", "name": "Other", "source": "google"},
                              "decision": decision()}
    other.once([PRODUCTION])
    assert len(calls) == 1
    payload = calls[0]
    assert (payload["production"], payload["gateId"], payload["kind"], payload["verdict"]) == (PRODUCTION, GATE, "english", "approved")
    assert payload["reviewer"] == {"login": "other@example.com", "name": "Other", "source": "google"}
    assert payload["rehearsal"] is False
    line = json.loads((tmp_path / "artifacts" / "weekly-auto" / PRODUCTION / "reviewer-activity.ndjson").read_text().strip())
    assert line["event"] == "reviewer.other" and line["delivered"] is True
    assert line["channels"] == {"bark-iphone": True, "bark-mac": True, "email": True}
    assert line["decisionId"] == payload["decisionId"] and line["reviewer"]["login"] == "other@example.com"
    central = json.loads((tmp_path / "support" / "other-reviewers.ndjson").read_text().strip())
    assert central["decisionId"] == payload["decisionId"]
    other.once([PRODUCTION])
    assert len(calls) == 1, "a decision already announced is not announced again"


def test_the_owners_own_decision_is_not_announced(setup):
    store, cloud, sync, _ = setup
    calls = []
    owner = sync_module.Sync(store, cloud, owner_emails={"me@example.com"},
                             notify_other=lambda payload: calls.append(payload) or {"email": True}, now=sync.now)
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": REVIEWER, "decision": decision()}
    owner.once([PRODUCTION])
    assert calls == []
    assert not (store.production_dir(PRODUCTION) / "reviewer-activity.ndjson").exists()


def test_a_failed_other_notice_is_logged_and_not_retried(setup, tmp_path, monkeypatch):
    store, cloud, sync, _ = setup
    monkeypatch.setattr(sync_module, "SUPPORT", tmp_path / "support")
    calls = []

    def broken(payload):
        calls.append(payload)
        raise RuntimeError("smtp down")

    other = sync_module.Sync(store, cloud, owner_emails={"owner@example.com"}, notify_other=broken, now=sync.now)
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": {"login": "other@example.com", "name": "Other", "source": "google"},
                              "decision": decision()}
    other.once([PRODUCTION])
    line = json.loads((tmp_path / "artifacts" / "weekly-auto" / PRODUCTION / "reviewer-activity.ndjson").read_text().strip())
    assert line["delivered"] is False and line["error"] == "RuntimeError" and line["channels"] == {}
    other.once([PRODUCTION])
    assert len(calls) == 1


def test_the_owner_notice_is_one_email_to_every_owner(monkeypatch):
    sent = []
    monkeypatch.setattr(sync_module.notify, "email_credentials", lambda: ("sender@example.com", "pw", "ignored@example.com"))
    monkeypatch.setattr(sync_module.notify, "keychain_keys", lambda *args, **kwargs: {})
    monkeypatch.setattr(sync_module.notify, "send_email", lambda message, *, credentials: sent.append(credentials) or True)
    monkeypatch.setattr(sync_module.notify, "local_notify", lambda message, **kwargs: False)
    announce = sync_module.other_reviewer_notifier({"origin": "https://r.example.com"}, ["a@example.com", "b@example.com"])
    results = announce({"production": PRODUCTION, "gateId": GATE, "kind": "english", "verdict": "approved", "rehearsal": False,
                        "reviewer": {"login": "other@example.com", "name": "Other"}, "receivedAt": "2026-12-12T10:00:00Z",
                        "decisionId": "d-1"})
    assert results["email"] is True
    assert sent == [("sender@example.com", "pw", "a@example.com, b@example.com")], "one message, every owner on it"


def test_owner_addresses_come_from_the_config():
    assert sync_module.configured_owners({"ownerEmails": ["Me@Example.com", " me@example.com ", "bad"]}) == ["Me@Example.com"]
    assert sync_module.configured_owners({"ownerEmail": "owner@example.com"}) == ["owner@example.com"]
    assert sync_module.configured_owners({}) == []


# ---- review events: the requests this Mac makes to the review database
class FakeHttp:
    def __init__(self, replies=()):
        self.calls, self.replies = [], list(replies)

    def _reply(self, value):
        class Reply:
            def raise_for_status(self):
                return None

            def json(self):
                return value
        return Reply()

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url, json))
        return self._reply(self.replies.pop(0) if self.replies else {})

    def patch(self, url, params=None, json=None, timeout=None):
        self.calls.append(("PATCH", url, params, json))
        return self._reply({})


def firebase(replies=()):
    cloud = object.__new__(sync_module.FirebaseCloud)       # no credentials here: only the requests are looked at
    cloud.http = FakeHttp(replies)
    cloud.base = "https://firestore.googleapis.com/v1/projects/p1/databases/sermon-review/documents"
    return cloud


def test_event_records_go_to_the_database_in_one_commit_that_touches_only_the_named_fields():
    cloud = firebase()
    cloud.put_events([])
    assert cloud.http.calls == []
    cloud.put_events([("a~l1.x~ev-1~m0123", {"seq": 1, "order": "a~l1.x#000000001", "queue": None, "state": "recorded", "recordJson": "{}"}),
                      ("a~l1.x~ev-2~c4567", {"seq": 2, "order": "a~l1.x#000000002", "queue": None, "state": "recorded", "recordJson": "{}"})])
    [(method, url, body)] = cloud.http.calls
    assert method == "POST" and url == "https://firestore.googleapis.com/v1/projects/p1/databases/sermon-review/documents:commit"
    first, second = body["writes"]
    assert first["update"]["name"] == "projects/p1/databases/sermon-review/documents/reviewEvents/a~l1.x~ev-1~m0123"
    assert first["updateMask"] == {"fieldPaths": ["order", "queue", "recordJson", "seq", "state"]}, "eventJson and reviewer are left as the site stored them"
    assert first["update"]["fields"]["seq"] == {"integerValue": "1"} and first["update"]["fields"]["queue"] == {"nullValue": None}
    assert second["update"]["fields"]["order"] == {"stringValue": "a~l1.x#000000002"}


def test_waiting_events_are_read_oldest_first_and_a_handled_one_leaves_the_queue():
    doc = lambda name, created: {"document": {"name": f"projects/p1/databases/sermon-review/documents/reviewEvents/{name}", "createTime": created,
                                              "fields": {"state": {"stringValue": "queued"}, "eventJson": {"stringValue": "{}"}}}}
    cloud = firebase([[doc("second", "2026-12-06T05:00:02Z"), {"readTime": "x"}, doc("first", "2026-12-06T05:00:01Z")]])
    assert [name for name, _ in cloud.queued_events()] == ["first", "second"]
    query = cloud.http.calls[0][2]["structuredQuery"]
    assert query["from"] == [{"collectionId": "reviewEvents"}] and query["limit"] == cloud.EVENT_QUERY_LIMIT
    cloud.mark_event("first", "refused", at="2026-12-06T05:00:03+00:00", refusal={"code": "invalid_event", "message": "m"})
    method, url, params, body = cloud.http.calls[1]
    assert method == "PATCH" and url.endswith("/reviewEvents/first") and ("currentDocument.exists", "true") in params
    assert body["fields"]["queue"] == {"nullValue": None} and body["fields"]["state"] == {"stringValue": "refused"}


def test_the_site_is_told_nothing_about_events_until_the_config_turns_them_on(setup, tmp_path):
    store, cloud, sync, _ = setup
    assert sync.hosted_events is False
    sync.once([PRODUCTION])
    assert "reviewersJson" not in cloud.gates[f"{PRODUCTION}~{GATE}"] and not hasattr(cloud, "events")


def test_upgrade_backfills_the_local_receipt_even_after_a_new_revision(setup):
    store, cloud, sync, _ = setup
    cloud.decisions["c-1"] = {"state": "queued", "reviewer": REVIEWER, "decision": decision()}
    sync.once([PRODUCTION])
    local_id = cloud.decisions["c-1"]["localDecisionId"]
    receipt_key = f"{PRODUCTION}~{GATE}~{local_id}"
    store.record_outcome(PRODUCTION, GATE, local_id, "applied", receipt_sha256="ab" * 32)
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="下一版", bindings={"new": "source"}, data=ROWS)
    sync.once([PRODUCTION])
    settled = cloud.receipts[receipt_key]
    assert settled["receipt"]["revision"] == 1 and settled["receipt"]["outcome"] == "applied"
    assert settled["receipt"]["receiptSha256"] == "ab" * 32 and "gateKey" not in settled and "state" not in settled
    assert json.loads(cloud.gates[f"{PRODUCTION}~{GATE}"]["gateJson"])["revision"] == 2

    # An earlier sync already wrote the gate and c-to-local ID mapping.
    # The replacement sync still has to mirror historical receipts.
    del sync.state["pushed"][receipt_key]
    sync.save()
    cloud.receipts.clear()
    restarted = sync_module.Sync(store, cloud, now=sync.now)
    report = restarted.once([PRODUCTION])
    assert report["pushed"][0]["gatesPushed"] == []
    assert cloud.receipts[receipt_key] == settled
