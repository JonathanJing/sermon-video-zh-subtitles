"""Two reviewers on the English table at once, in a real browser: once against the real local
service, and once on the hosted site's stand-in with the Mac's real sync running beside it. Then two
reviewers on one track review, each playing a part of a real (short) audio file.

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
    [decision] = cloud["decisions"].values()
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
