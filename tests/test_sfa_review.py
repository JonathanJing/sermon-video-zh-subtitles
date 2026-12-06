"""tools/ops/sfa_review.py: a podcast production on the review pages, with l1.speakers.

The store, the decision contract and the receipt vocabulary are the same ones weekly_auto.py
uses; this test builds a synthetic two-speaker run and checks the page data, the decision
application into every locale run, the receipt, and the stale and changes-requested paths.
"""
import json
from pathlib import Path
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_gate_server as server_module  # noqa: E402
import review_gates  # noqa: E402
import sfa_review  # noqa: E402

PRODUCTION = "podcast-x"
LOCALES = ["zh-Hans", "ko"]
REVIEWER = {"login": "me@example.com", "name": "Me", "source": "google"}
SEGMENTS = [{"start_time": 0.0, "end_time": 2.0, "speaker_id": "A", "text": "Hello there."},
            {"start_time": 2.0, "end_time": 4.0, "speaker_id": "B", "text": "Yes indeed."},
            {"start_time": 4.0, "end_time": 5.0, "speaker_id": "A", "text": "Wait."},
            {"start_time": 5.0, "end_time": 6.0, "speaker_id": "B", "text": "Right."}]
MAPPING = {"mapping": {"A": {"speakerId": "alice", "displayName": "Alice"},
                       "B": {"speakerId": "bob", "displayName": "Bob"}}, "status": "provisional"}
ROWS = [{"id": "s0001", "english": "Hello there.", "start": 0.0, "end": 2.0, "speakerId": "alice", "speakerShare": 1.0, "speakerBasis": "text"},
        {"id": "s0002", "english": "Yes indeed.", "start": 2.0, "end": 4.0, "speakerId": "bob", "speakerShare": 1.0, "speakerBasis": "text"},
        {"id": "s0003", "english": "Wait.", "start": 4.0, "end": 5.0, "speakerId": "alice", "speakerShare": 0.3, "speakerBasis": "text",
         "speakerReview": "check"},
        {"id": "s0004", "english": "Right.", "start": 5.0, "end": 6.0, "speakerId": "bob", "speakerShare": 0.5, "speakerBasis": "text",
         "speakerReview": "check"}]


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_run(path: Path, rows=None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    with (path / "sentences.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows or ROWS:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    (path / "slices").mkdir(exist_ok=True)
    for row in ROWS:
        (path / "slices" / f"{row['id']}.wav").write_bytes(b"RIFF" + bytes(range(64)))
    write_json(path / "clip.json", {"mediaStart": 0.0, "windowStart": 0.0})
    write_json(path / "speakers.json", {"minShare": 0.8})
    with (path / "translations.jsonl").open("w", encoding="utf-8") as handle:
        for row in ROWS:
            handle.write(json.dumps({"id": row["id"], "locale": "zh-Hans", "target": f"译文 {row['id']}", "reviewNote": "pass"},
                                    ensure_ascii=False) + "\n")
    write_json(path / "review.json", {"locale": "zh-Hans", "revisions": {"s0003": {"target": "译文修改", "note": "revised"}}})
    with wave.open(str(path / "track.wav"), "wb") as handle:
        handle.setnchannels(1); handle.setsampwidth(2); handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 16000 * 6)
    (path / "review.mp3").write_bytes(b"review-track")
    (path / "dub-preview-640.mp4").write_bytes(b"preview-video")
    (path / "tts").mkdir()
    for row in ROWS:
        with wave.open(str(path / "tts" / f"{row['id']}.wav"), "wb") as handle:
            handle.setnchannels(1); handle.setsampwidth(2); handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000)
    return path


@pytest.fixture
def setup(tmp_path):
    runs = {}
    for locale, suffix in (("zh-Hans", "zh"), ("ko", "ko")):
        runs[locale] = write_run(tmp_path / "artifacts" / "sentence-first-agent" / f"{PRODUCTION}-{suffix}")
    write_json(tmp_path / "source" / "segments.json", {"segments": SEGMENTS})
    write_json(tmp_path / "source" / "mapping.json", MAPPING)
    write_json(runs["zh-Hans"] / "setup.json", {
        "locales": LOCALES,
        "inputs": {"segments": str(tmp_path / "source" / "segments.json"),
                   "speakerMap": str(tmp_path / "source" / "mapping.json")},
        "decisions": {"title": "Episode", "sunday": "2026-11-08"}})
    return {"work": tmp_path, "runs": runs, "store": review_gates.Store(tmp_path)}


def decision(store, **changes):
    gate = store.gate(PRODUCTION, sfa_review.SPEAKER_GATE)
    value = {"schemaVersion": "sermon-review-decision-v1", "gateId": sfa_review.SPEAKER_GATE, "kind": "speakers",
             "production": PRODUCTION, "locale": None, "revision": gate["revision"], "bindings": dict(gate["bindings"]),
             "verdict": "approved", "checks": {"speakers": True}, "note": "",
             "payload": {"mapping": {"A": "alice", "B": "bob"}, "sentences": {}, "heardIds": [],
                         "approval": {"mode": "default_approve_unreviewed", "units": 2, "changedUnits": 0, "defaultedUnits": 2}},
             "idempotencyKey": "0123456789abcdef0123", "client": {"submittedAt": "2026-12-01T00:00:00Z", "userAgent": "test"}}
    value.update(changes)
    return value


def open_gate(setup):
    sfa_review.register(setup["work"], PRODUCTION, setup["runs"]["zh-Hans"], locales=LOCALES)
    return sfa_review.open_speakers(setup["work"], PRODUCTION)


def test_open_speakers_builds_the_page_data_the_page_expects(setup):
    result = open_gate(setup)
    assert result["state"] == "open" and result["labels"] == 2 and result["toCheck"] == 2
    descriptor = setup["store"].descriptor(PRODUCTION, sfa_review.SPEAKER_GATE, REVIEWER)
    data = descriptor["data"]
    assert [speaker["id"] for speaker in data["speakers"]] == ["alice", "bob"]
    assert [(label["label"], label["proposed"]) for label in data["labels"]] == [("A", "alice"), ("B", "bob")]
    assert {row["id"] for row in data["toCheck"]} == {"s0003", "s0004"}
    assert all((setup["work"] / result["media"] / row["audio"]).is_file() for row in data["toCheck"])
    assert all((setup["work"] / result["media"] / sample["audio"]).is_file()
               for label in data["labels"] for sample in label["samples"])
    assert descriptor["bindings"] == result["bindings"]
    import jsonschema
    jsonschema.validate(descriptor, json.loads((ROOT / "schemas" / "sermon-review-gate-v1.schema.json").read_text()))
    jsonschema.validate(setup["store"].index(PRODUCTION), json.loads((ROOT / "schemas" / "sermon-review-index-v1.schema.json").read_text()))
    assert "pageId" not in descriptor["episode"]
    # the layer card shows a podcast's own Layer 1 stages, not the weekly prompt/transcribe set
    layers = {layer["id"]: layer["state"] for layer in setup["store"].index(PRODUCTION)["progress"]["layers"]}
    assert layers["l1"] == "running" and layers["l4"] == "pending"


def test_a_decision_rewrites_every_locale_run_and_writes_the_receipt(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store, payload={"mapping": {"A": "bob", "B": "alice"},
                                                   "sentences": {"s0004": "bob"}, "heardIds": ["s0003"],
                                                   "approval": {"mode": "default_approve_unreviewed", "units": 2,
                                                                "changedUnits": 0, "defaultedUnits": 2}}), REVIEWER)
    results = sfa_review.apply_pending(setup["work"], PRODUCTION)
    assert results[0]["outcome"] == "applied" and results[0]["changed"] == 1 and results[0]["defaulted"] == 1

    expected = {"s0001": "bob", "s0002": "alice", "s0003": "bob", "s0004": "bob"}
    for run in setup["runs"].values():
        rows = [json.loads(line) for line in (run / "sentences.jsonl").read_text().splitlines()]
        assert {row["id"]: row["speakerId"] for row in rows} == expected
        assert all("speakerReview" not in row for row in rows if row["id"] in ("s0003", "s0004"))
    assert len({(run / "sentences.jsonl").read_bytes() for run in setup["runs"].values()}) == 1

    gate = store.gate(PRODUCTION, sfa_review.SPEAKER_GATE)
    assert gate["state"] == "applied"
    receipt_path = Path(results[0]["receipt"])
    receipt = json.loads(receipt_path.read_text())
    assert receipt["schemaVersion"] == "sentence-first-speaker-mapping-v1"
    assert receipt["humanApproval"] is True and receipt["rehearsal"] is False
    assert receipt["mapping"] == {"A": "bob", "B": "alice"}
    assert receipt["sentencesChanged"] == 1 and receipt["sentencesDefaulted"] == 1
    assert receipt["bindings"] == gate["bindings"]
    assert receipt["decisionId"] and receipt["reviewer"]["login"] == "me@example.com"
    outcome = store.outcome(PRODUCTION, sfa_review.SPEAKER_GATE, receipt["decisionId"])
    assert outcome["outcome"] == "applied" and outcome["receiptSha256"] == results[0]["receiptSha256"]
    assert setup["store"].index(PRODUCTION)["progress"]["layers"][1]["state"] == "done"
    assert sfa_review.apply_pending(setup["work"], PRODUCTION) == []


def test_a_file_change_after_the_decision_rejects_it_without_writing(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store), REVIEWER)
    run = setup["runs"]["zh-Hans"]
    rows = [json.loads(line) for line in (run / "sentences.jsonl").read_text().splitlines()]
    rows[0]["english"] = "Hello there, again."
    (run / "sentences.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    before = (setup["runs"]["ko"] / "sentences.jsonl").read_bytes()

    results = sfa_review.apply_pending(setup["work"], PRODUCTION)
    assert results[0]["outcome"] == "rejected_stale"
    assert store.gate(PRODUCTION, sfa_review.SPEAKER_GATE)["state"] == "stale"
    assert (setup["runs"]["ko"] / "sentences.jsonl").read_bytes() == before
    assert not (Path(setup["work"]) / "artifacts" / "weekly-auto" / PRODUCTION / "receipts").exists()


def test_a_request_for_changes_keeps_the_runs_untouched(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store, verdict="changes_requested", note="B is not Bob",
                                   payload={"mapping": {"A": "alice", "B": "alice"}, "sentences": {}}), REVIEWER)
    before = (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes()
    results = sfa_review.apply_pending(setup["work"], PRODUCTION)
    assert results[0]["outcome"] == "changes_requested"
    assert store.gate(PRODUCTION, sfa_review.SPEAKER_GATE)["state"] == "changes_requested"
    assert (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes() == before


def test_an_inconsistent_run_is_refused_before_anything_is_written(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store), REVIEWER)
    ko = setup["runs"]["ko"] / "sentences.jsonl"
    ko.write_text(ko.read_text().replace("alice", "carol"))
    zh_before = (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes()
    results = sfa_review.apply_pending(setup["work"], PRODUCTION)
    assert results[0]["outcome"] == "failed"
    assert (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes() == zh_before


def test_the_review_service_starts_the_podcast_driver_for_a_podcast_production(tmp_path):
    review_gates.Store(tmp_path).write_production({"production": "podcast-x", "kind": "podcast", "episode": {}})
    review_gates.Store(tmp_path).write_production({"production": "20261128-sermon", "episode": {}})
    assert server_module.apply_driver(tmp_path, "podcast-x").name == "sfa_review.py"
    assert server_module.apply_driver(tmp_path, "20261128-sermon").name == "weekly_auto.py"


def test_reopening_the_same_gate_keeps_one_revision_and_one_notice(setup):
    first = open_gate(setup)
    second = sfa_review.open_speakers(setup["work"], PRODUCTION)
    assert first["revision"] == second["revision"] == 1
    notices = setup["store"].production(PRODUCTION)["notices"]
    assert len([key for key in notices if key.startswith("gate.opened")]) == 1


def test_a_dry_run_reports_the_change_without_writing(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store, payload={"mapping": {"A": "bob", "B": "alice"}, "sentences": {},
                                                   "approval": {"mode": "default_approve_unreviewed", "units": 2,
                                                                "changedUnits": 0, "defaultedUnits": 2}}), REVIEWER)
    before = (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes()
    results = sfa_review.apply_pending(setup["work"], PRODUCTION, dry_run=True)
    assert results[0]["outcome"] == "applied" and results[0]["changed"] == 2
    assert (setup["runs"]["zh-Hans"] / "sentences.jsonl").read_bytes() == before
    assert store.gate(PRODUCTION, sfa_review.SPEAKER_GATE)["state"] == "submitted"


def test_an_applied_speaker_check_is_not_reopened_by_accident(setup):
    open_gate(setup)
    store = setup["store"]
    store.record_decision(decision(store), REVIEWER)
    sfa_review.apply_pending(setup["work"], PRODUCTION)
    again = sfa_review.open_speakers(setup["work"], PRODUCTION)
    assert again["state"] == "applied" and again["reopened"] is False


def gate_decision(store, gate_id, kind, **changes):
    gate = store.gate(PRODUCTION, gate_id)
    value = {"schemaVersion": "sermon-review-decision-v1", "gateId": gate_id, "kind": kind, "production": PRODUCTION,
             "locale": (gate_id.split("l3.review.", 1)[-1] if gate_id.startswith("l3.review.") else None),
             "revision": gate["revision"], "bindings": dict(gate["bindings"]), "verdict": "approved",
             "checks": {"reviewed": True}, "payload": {}, "note": "",
             "idempotencyKey": f"test-{gate_id}-0123456789", "client": {"submittedAt": "2026-12-02T00:00:00Z", "userAgent": "test"}}
    value.update(changes)
    return value


def test_english_track_and_publish_gates(setup, tmp_path):
    work, store = setup["work"], setup["store"]
    sfa_review.register(work, PRODUCTION, setup["runs"]["zh-Hans"], locales=LOCALES)

    opened = sfa_review.open_english(work, PRODUCTION)
    assert opened["rows"] == 4
    english = store.descriptor(PRODUCTION, sfa_review.ENGLISH_GATE, REVIEWER)
    assert english["data"]["summary"]["window"] == {"start": 0.0, "end": 6.0}
    assert [row["id"] for row in english["data"]["rows"]] == ["s0001", "s0002", "s0003", "s0004"]
    store.record_decision(gate_decision(store, sfa_review.ENGLISH_GATE, "english",
                                        payload={"edits": {"replace": {"s0002": "Yes, indeed, again."}, "mergeWithPrevious": [], "drop": ["s0004"]},
                                                 "heardUnitIds": [], "approval": {"mode": "default_approve_unreviewed"}}), REVIEWER)
    result = sfa_review.apply_pending(work, PRODUCTION)
    assert result[0]["outcome"] == "applied" and result[0]["before"] == 4 and result[0]["after"] == 3
    for run in setup["runs"].values():
        rows = [json.loads(line) for line in (run / "sentences.jsonl").read_text().splitlines()]
        assert [row["id"] for row in rows] == ["s0001", "s0002", "s0003"]
        assert rows[1]["english"] == "Yes, indeed, again."
        assert (run / "review" / "english-rebuild-required.json").is_file()
    receipt = json.loads(Path(result[0]["receipt"]).read_text())
    assert receipt["schemaVersion"] == "sentence-first-english-review-v1" and receipt["sentencesAfter"] == 3

    track = sfa_review.open_track(work, PRODUCTION, "zh-Hans")
    assert track["seconds"] == 6.0 and track["rows"] == 3
    track_gate = store.descriptor(PRODUCTION, "l3.review.zh-Hans", REVIEWER)
    assert track_gate["data"]["track"]["video"] == "dub-preview-640.mp4"
    store.record_decision(gate_decision(store, "l3.review.zh-Hans", "track", verdict="changes_requested",
                                        payload={"locale": "zh-Hans", "issueIds": ["s0001"], "rows": {"s0001": {"verdict": "issue"}},
                                                 "listening": {"mode": "flagged_only"}}), REVIEWER)
    result = sfa_review.apply_pending(work, PRODUCTION)
    assert result[0]["outcome"] == "changes_requested" and Path(result[0]["request"]).is_file()
    assert store.gate(PRODUCTION, "l3.review.zh-Hans")["state"] == "changes_requested"

    intent = {"intent": {"id": "rel-1", "pageId": "page-x", "environment": "production", "origin": "https://example.web.app",
                         "kindLabel": "播客页 · 三语", "preparedAt": "2026-12-02T00:00:00Z"},
              "page": {"date": "2026-11-29", "speaker": "Christine Caine · John Thomas", "titleCheck": {"detail": "标题表"},
                       "reviewLabel": "human_reviewed", "locales": [{"locale": "zh-Hans", "category": "证道播客", "title": "标题",
                       "series": "如果我有更多时间", "scripture": "启 21", "badge": "AI 配音", "note": "说明", "url": "/pages/page-x/zh-Hans/"}]},
              "preconditions": [{"ok": True, "label": "三语审核收据"}],
              "deliverables": [{"n": 1, "label": "页面与资产", "deliver": True, "state": "ready", "evidence": "assets"}],
              "deployments": [{"n": 1, "label": "资产", "changes": ["页面"], "verify": "HTTP", "touchesOtherPages": False}],
              "afterPublish": ["发布后确认"]}
    intent_file = tmp_path / "intent.json"; intent_file.write_text(json.dumps(intent, ensure_ascii=False))
    sfa_review.open_publish(work, PRODUCTION, intent_file)
    store.record_decision(gate_decision(store, sfa_review.PUBLISH_GATE, "publish",
                                        payload={"intentId": "rel-1", "pageId": "page-x", "environment": "production",
                                                 "authorizedDeployments": [1], "acknowledgedOtherPageChanges": []}), REVIEWER)
    result = sfa_review.apply_pending(work, PRODUCTION)
    assert result[0]["outcome"] == "applied"
    receipt = json.loads(Path(result[0]["receipt"]).read_text())
    assert receipt["schemaVersion"] == "sentence-first-publish-authorization-v1" and receipt["authorizedDeployments"] == [1]
    assert store.gate(PRODUCTION, sfa_review.PUBLISH_GATE)["state"] == "applied"
