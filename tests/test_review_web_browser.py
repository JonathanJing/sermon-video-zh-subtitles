"""Two reviewers on the English table at once, in a real browser: once against the real local
service, and once on the hosted site's stand-in with the Mac's real sync running beside it. Then two
reviewers on one track review, each playing a part of a real (short) audio file; and two reviewers
on the steps made of a few answers (kickoff, the check after publishing), with the publish
authorization between them.

The browser part is tests/browser/english_two_reviewers.mjs (Playwright). It is skipped where node or
Playwright is not installed; everything it checks about the Mac's side is also covered without a
browser in test_review_events.py and test_weekly_auto_review_events.py."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_cloud_sync as sync_module  # noqa: E402
import review_events  # noqa: E402
import review_gate_server as server_module  # noqa: E402
import review_gates  # noqa: E402
from hosted_review_site import HttpCloud, Site  # noqa: E402
from test_review_events import BINDINGS, GATE, PRODUCTION, table  # noqa: E402


def playwright_missing() -> bool:
    if shutil.which("node") is None:
        return True
    probe = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, text=True, check=False, cwd=ROOT)
    return probe.returncode != 0


@pytest.mark.skipif(playwright_missing(), reason="node with Playwright is not installed")
def test_two_reviewers_work_on_one_table_and_one_of_them_approves(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": "Sample", "speaker": None}})
    data, index = table()
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=data,
                    events={"enabled": True, "policy": {}}, index=index)
    server = server_module.make_server(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        done = subprocess.run(["node", str(ROOT / "tests" / "browser" / "english_two_reviewers.mjs"),
                               f"http://127.0.0.1:{server.server_address[1]}", PRODUCTION, GATE],
                              capture_output=True, text=True, timeout=240, check=False, cwd=ROOT)
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stderr[-4000:] + done.stdout[-2000:]
    seen = json.loads(done.stdout.strip().splitlines()[-1])["seen"]
    assert all(seen.values()) and len(seen) == 7

    # what the Mac holds afterwards: every action as its own event, and one decision that matches its own state
    events = review_events.EventStore(store)
    records, conflicts = events.records(PRODUCTION, GATE)
    assert not conflicts and {record["actor"] for record in records} == {"ann@example.com", "ben@example.com"}
    acts = sorted(record["event"]["act"] for record in records)
    assert acts.count("propose") == 3 and acts.count("remove") == 1 and acts.count("declare") == 1 and acts.count("accept") == 1
    pending = store.pending(PRODUCTION)
    assert len(pending) == 1 and pending[0]["reviewer"]["login"] == "ben@example.com"
    review_events.check_decision(events.state(PRODUCTION, GATE), pending[0]["decision"], actor=None, recheck=True)
    assert store.gate(PRODUCTION, GATE)["state"] == "submitted"


@pytest.mark.skipif(playwright_missing(), reason="node with Playwright is not installed")
def test_the_same_two_reviewers_on_the_hosted_site_with_the_mac_syncing_beside_it(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": "Sample", "speaker": None}})
    data, index = table()
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=data,
                    events={"enabled": True, "policy": {}}, index=index)
    site = Site()
    sync = sync_module.Sync(store, HttpCloud(site), allow_logins={"ann@example.com", "ben@example.com"}, events=True)
    sync.once([PRODUCTION])
    stop, failures = threading.Event(), []

    def passes():                                           # the Mac's sync, every second instead of every fifteen
        while not stop.is_set():
            try:
                sync.once([PRODUCTION])
            except Exception as error:                      # noqa: BLE001 - reported by the assertion below
                failures.append(repr(error))
            time.sleep(1)
    thread = threading.Thread(target=passes, daemon=True)
    thread.start()
    try:
        done = subprocess.run(["node", str(ROOT / "tests" / "browser" / "english_two_reviewers.mjs"), site.base, PRODUCTION, GATE, "hosted"],
                              capture_output=True, text=True, timeout=240, check=False, cwd=ROOT)
        stop.set()
        thread.join(timeout=10)
        sync.once([PRODUCTION])
        cloud = site.dump()
    finally:
        stop.set()
        site.close()
    assert done.returncode == 0, done.stderr[-4000:] + done.stdout[-2000:]
    assert not failures
    seen = json.loads(done.stdout.strip().splitlines()[-1])["seen"]
    assert all(seen.values()) and len(seen) == 7

    # the Mac holds every action, all of them through the site, and the site holds the Mac's record of each
    events = review_events.EventStore(store)
    lines = events.log(PRODUCTION, GATE).lines()
    records, conflicts = events.records(PRODUCTION, GATE)
    assert not conflicts and {line["entry"] for line in lines} == {"cloud"}
    assert {record["actor"] for record in records} == {"ann@example.com", "ben@example.com"}
    assert sorted(doc["seq"] for doc in cloud["events"].values() if doc["state"] == "recorded") == list(range(1, len(lines) + 1))
    assert not [doc for doc in cloud["events"].values() if doc["state"] == "queued"]
    pending = store.pending(PRODUCTION)
    assert len(pending) == 1 and pending[0]["reviewer"] == {"login": "ben@example.com", "name": "Ben", "source": "google"}
    review_events.check_decision(events.state(PRODUCTION, GATE), pending[0]["decision"], actor=None, recheck=True)
    assert store.gate(PRODUCTION, GATE)["state"] == "submitted"
    [decision] = [doc for doc in cloud["decisions"].values() if str(doc.get("decisionId", "")).startswith("c-")]  # receipts live in the same collection
    assert decision["state"] == "recorded"


def tone(path: Path, seconds: float, hz: int = 330) -> None:
    import math
    import struct
    import wave
    rate = 8000
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * hz * n / rate))) for n in range(int(seconds * rate))))


TRACK_GATE = "l3.review.zh-Hans"


def track_step(store: review_gates.Store, folder: Path) -> None:
    """A twelve-second track of four sentences, the second one flagged, with its audio on disk."""
    (folder / "tts").mkdir(parents=True)
    (folder / "slices").mkdir()
    tone(folder / "review.wav", 12.0)
    rows, sha = [], {}
    for number, (start, dur, flags) in enumerate([(0.5, 2.4, []), (3.2, 2.4, ["revised"]), (6.0, 2.6, []), (9.0, 2.6, [])], start=1):
        unit = f"s{number:04d}"
        tone(folder / "tts" / f"{unit}.wav", 0.4, 300 + 40 * number)
        tone(folder / "slices" / f"{unit}.wav", 0.4, 500)
        sha[unit] = hashlib.sha256((folder / "tts" / f"{unit}.wav").read_bytes()).hexdigest()
        rows.append({"id": unit, "speaker": "Sample", "start": start, "dur": dur, "src": dur, "lag": 0.1, "english": f"Sentence {number}.",
                     "target": f"第 {number} 句。", "spoken": None, "flags": flags, "note": "", "dub": f"tts/{unit}.wav", "source": f"slices/{unit}.wav"})
    mp3 = hashlib.sha256((folder / "review.wav").read_bytes()).hexdigest()
    data = {"locale": "zh-Hans", "track": {"audio": "review.wav", "seconds": 12.0, "trackWavSha256": "ab" * 32, "reviewMp3Sha256": mp3, "video": None, "voice": "sample"},
            "sync": {"mode": "independent", "maxLagSeconds": 0.1, "over8s": 0}, "previous": None, "rows": rows}
    index = review_events.track_table(data, sha, mp3, [])
    store.open_gate(PRODUCTION, gate_id=TRACK_GATE, kind="track", locale="zh-Hans", title="整轨听审", data=data, assets_root=folder, index=index,
                    bindings={"trackWavSha256": "ab" * 32, "reviewMp3Sha256": mp3, "sentencesJsonlSha256": "cd" * 32, "translationsJsonlSha256": "ef" * 32},
                    events={"enabled": True, "policy": {}})


@pytest.mark.skipif(playwright_missing(), reason="node with Playwright is not installed")
def test_two_reviewers_each_play_a_part_of_one_track_and_one_of_them_approves(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": "Sample", "speaker": None}})
    track_step(store, tmp_path / "run")
    server = server_module.make_server(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        done = subprocess.run(["node", str(ROOT / "tests" / "browser" / "track_two_reviewers.mjs"),
                               f"http://127.0.0.1:{server.server_address[1]}", PRODUCTION, TRACK_GATE],
                              capture_output=True, text=True, timeout=240, check=False, cwd=ROOT)
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stderr[-4000:] + done.stdout[-2000:]
    seen = json.loads(done.stdout.strip().splitlines()[-1])["seen"]
    assert all(seen.values()) and len(seen) == 5

    # what the Mac holds afterwards: the stretches each of them played, and a decision that matches its own state
    events = review_events.EventStore(store)
    records, conflicts = events.records(PRODUCTION, TRACK_GATE)
    assert not conflicts and {record["actor"] for record in records} == {"ann@example.com", "ben@example.com"}
    listens = [record for record in records if record["event"]["act"] == "listen"]
    assert {record["actor"] for record in listens} == {"ann@example.com", "ben@example.com"}
    assert all(record["event"]["listen"]["rate"] == 1 and record["event"]["listen"]["basis"] in ("timeupdate", "played_ranges") for record in listens)
    state = events.state(PRODUCTION, TRACK_GATE)
    heard = state["listening"]
    assert (heard["mode"], heard["basis"], heard["scope"], heard["wholeTrackAlone"]) == ("whole_track", "measured", "combined", [])
    assert state["issueIds"] == [] and [person["done"] for person in state["participants"]] == [True, False]
    pending = store.pending(PRODUCTION)
    assert len(pending) == 1 and pending[0]["reviewer"]["login"] == "ben@example.com"
    payload = pending[0]["decision"]["payload"]
    assert payload["approval"]["mode"] == "events" and payload["listening"]["scope"] == "combined"
    review_events.check_decision(state, pending[0]["decision"], actor=None, recheck=True)
    assert store.gate(PRODUCTION, TRACK_GATE)["state"] == "submitted"


def answer_steps(store: review_gates.Store) -> dict:
    """The kickoff (its title default changed after Cam chose a wording), a publish authorization with
    one late opinion, and the check after publishing: the pages' own synthetic demo data, opened the
    way the driver opens these steps."""
    demo = lambda name: json.loads((ROOT / "apps" / "review-web" / "demo" / f"{name}.json").read_text(encoding="utf-8"))["data"]
    events = review_events.EventStore(store)

    def kickoff(zh_title: str, bindings: dict) -> dict:
        data = demo("decisions")
        data["title"]["titles"]["zh-Hans"] = zh_title
        offered = review_events.kickoff_offers(data)
        index = review_events.fields_table(data, offered, events.indexes(PRODUCTION, "l0.decisions"))
        store.open_gate(PRODUCTION, gate_id="l0.decisions", kind="decisions", title="开工确认", bindings=bindings, data=data,
                        events={"enabled": True, "policy": {}}, index=index)
        return data

    first = kickoff("演示讲题", {"sourceMediaSha256": "aa" * 32, "defaultsConfigSha256": "b1" * 32})
    title = next(field for field in first["fields"] if field["id"] == "title:zh-Hans")
    chosen = "主必再来"
    cam = {"login": "cam@example.com", "name": "Cam", "source": "tailscale"}
    events.accept(PRODUCTION, "l0.decisions", [{
        "schemaVersion": review_events.EVENT_SCHEMA, "eventId": "ev-cam-title-00000001", "production": PRODUCTION, "gateId": "l0.decisions",
        "subject": {"type": "field", "key": title["key"]}, "act": "answer", "value": chosen, "replaces": [],
        "client": {"device": "d-cam", "at": "2026-12-06T04:00:00Z"}, "seen": {"revision": 1}}], cam)
    second = kickoff("演示讲题（修订）", {"sourceMediaSha256": "aa" * 32, "defaultsConfigSha256": "b2" * 32})   # the title table was corrected

    publish = demo("publish")
    store.open_gate(PRODUCTION, gate_id="l4.publish.authorization", kind="publish", title="发布授权", data=publish,
                    bindings={"publishIntentId": publish["intent"]["id"], "stage1SealSha256": "cc" * 32, "upstreamLateOpinionsSha256": "dd" * 32})

    confirm = demo("confirm")
    bindings = {"publishIntentId": publish["intent"]["id"], "publishGateJsonSha256": "ee" * 32}
    offered = [{"id": f"{entry['locale']}:{item['key']}", "default": "default_ok", "about": bindings} for entry in confirm["locales"] for item in confirm["items"]]
    store.open_gate(PRODUCTION, gate_id="l4.device-confirm", kind="confirm", title="发布后确认", bindings=bindings, data=confirm,
                    events={"enabled": True, "policy": {}}, index=review_events.fields_table(confirm, offered, []))
    return {"chosen": chosen, "kickoff": second, "late": publish["lateOpinions"]}


@pytest.mark.skipif(playwright_missing(), reason="node with Playwright is not installed")
def test_two_reviewers_fill_in_the_kickoff_and_the_check_after_publishing_with_the_authorization_between(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": "Sample", "speaker": None}})
    made = answer_steps(store)
    server = server_module.make_server(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        done = subprocess.run(["node", str(ROOT / "tests" / "browser" / "answers_several_reviewers.mjs"),
                               f"http://127.0.0.1:{server.server_address[1]}", PRODUCTION],
                              capture_output=True, text=True, timeout=300, check=False, cwd=ROOT)
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stderr[-4000:] + done.stdout[-2000:]
    seen = json.loads(done.stdout.strip().splitlines()[-1])["seen"]
    assert all(seen.values()) and len(seen) == 9

    # what the Mac holds afterwards: one decision per step, each saying what its own state says
    events = review_events.EventStore(store)
    decisions = {item["decision"]["gateId"]: item for item in store.pending(PRODUCTION)}
    assert sorted(decisions) == ["l0.decisions", "l4.device-confirm", "l4.publish.authorization"]
    kickoff, state = decisions["l0.decisions"], events.state(PRODUCTION, "l0.decisions")
    review_events.check_decision(state, kickoff["decision"], actor=None, recheck=True)
    payload = kickoff["decision"]["payload"]
    assert kickoff["reviewer"]["login"] == "ben@example.com" and payload["approval"]["mode"] == "events"
    assert payload["approval"]["unfinished"] == ["cam@example.com"] and payload["approval"]["approvedWithUnfinished"] is True
    assert payload["decisions"]["locales"] == ["zh-Hans", "ko"] and payload["decisions"]["sync"] == "synced"
    assert payload["title"]["titles"] == {"zh-Hans": "主必再来", "ko": "주께서 다시 오신다"} and payload["title"]["basis"] == "approved_exception"
    by = {field["id"]: (field["answer"]["status"], field["answer"]["by"]) for field in state["fields"]}
    assert by["locales"] == ("agreed", ["ann@example.com"]) and by["sync"] == ("agreed", ["ann@example.com", "ben@example.com"])
    assert by["title:zh-Hans"] == ("agreed", ["ann@example.com"]) and by["title:ko"] == ("agreed", ["ben@example.com"]), "each fixed a language; that is not a dispute"
    assert by["title:es"] == ("untouched", [])
    assert by["form"] == ("untouched", [])

    publish = decisions["l4.publish.authorization"]["decision"]
    assert publish["payload"]["acknowledgedLateOpinions"] == [made["late"][0]["key"]] and publish["verdict"] == "approved"

    confirm, state = decisions["l4.device-confirm"], events.state(PRODUCTION, "l4.device-confirm")
    review_events.check_decision(state, confirm["decision"], actor=None, recheck=True)
    assert confirm["reviewer"]["login"] == "ann@example.com" and confirm["decision"]["payload"]["approval"]["approvedWithUnfinished"] is True
    items = confirm["decision"]["payload"]["locales"]
    assert items["ko"]["items"] == {"plays": "ok", "captions": "ok", "english": "default_ok", "app": "default_ok"} and items["es"]["items"]["plays"] == "default_ok"
    records, _ = events.records(PRODUCTION, "l4.device-confirm")
    answers = [record for record in records if record["event"]["act"] == "answer"]
    assert all(record["event"]["seen"]["device"]["viewport"] == "420x900" for record in answers), "each mark carries the device it was made on"
    assert any(record["event"].get("note") == "字幕慢了两句" for record in answers)
