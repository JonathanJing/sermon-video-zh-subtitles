"""tools/ops/review_events.py: content keys, the event log, the roster, and the two service routes.

The shared state itself is tested in test_review_fold.py; the Saturday flow with several reviewers
in test_weekly_auto_review_events.py."""
import http.client
import json
import multiprocessing
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import l1_anchor  # noqa: E402
import review_events  # noqa: E402
import review_fold  # noqa: E402
import review_gate_server as server_module  # noqa: E402
import review_gates  # noqa: E402

PRODUCTION, GATE = "20261205-sermon", "l1.english-review"
MEDIA = "cd" * 32
BINDINGS = {"anchorManifestJsonSha256": "ab" * 32, "sourceMediaSha256": MEDIA}
TEXTS = ["Good morning, church.", "The city had twelve gates.", "So hold on to that this week."]
SCHEMA = json.loads((ROOT / "schemas" / "sermon-review-event-v1.schema.json").read_text(encoding="utf-8"))


def table(texts=TEXTS):
    units, rows, t = [], [], 1.0
    for number, text in enumerate(texts, start=1):
        words = [{"text": token, "start": round(t + n * 0.4, 2), "end": round(t + n * 0.4 + 0.3, 2)} for n, token in enumerate(text.split())]
        unit = {"sourceUnitId": f"u{number:04d}", "english": text, "start": words[0]["start"], "end": words[-1]["end"], "words": words}
        units.append(unit)
        rows.append({"id": unit["sourceUnitId"], "start": unit["start"], "end": unit["end"], "seconds": unit["end"] - unit["start"],
                     "english": text, "flags": [], "before": None, "secondPass": None, "audio": f"slices/{unit['sourceUnitId']}.wav"})
        t = unit["end"] + 0.6
    data = {"summary": {"fileName": "x.mp4", "durationSeconds": 60.0, "window": {"start": 0.0, "end": 60.0}, "transcription": "t"}, "rows": rows}
    index = review_events.english_table(data, {"sourceUnits": units}, None, MEDIA)
    return data, index


@pytest.fixture
def store(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {"sunday": "2026-12-06", "title": None, "speaker": None}})
    data, index = table()
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=data,
                    events={"enabled": True, "policy": {}}, index=index)
    return store


def event(n, act="accept", key=None, kind="text", **fields):
    value = {"schemaVersion": "sermon-review-event-v1", "eventId": f"ev-test-{n:012d}", "production": PRODUCTION, "gateId": GATE,
             "subject": {"type": kind, "key": key or "11" * 32}, "act": act, "client": {"device": "d1", "at": "2026-12-06T05:00:00Z"}}
    if act == "accept":
        value["target"] = "base"
    value.update(fields)
    return value


ANN = {"login": "ann@example.com", "name": "Ann", "source": "tailscale"}
BEN = {"login": "ben@example.com", "name": "Ben", "source": "tailscale"}


# ---- content keys
def test_a_key_is_the_place_and_the_words_never_the_row_number():
    basis = review_events.english_basis(MEDIA, 8.0, 16.7)
    key = review_events.text_key(basis, "The city had twelve gates.")
    assert key == review_events.text_key(review_events.english_basis(MEDIA, 8.0004, 16.6996), "The city had twelve gates."), "milliseconds"
    assert key != review_events.text_key(review_events.english_basis(MEDIA, 8.0, 16.8), "The city had twelve gates.")
    assert key != review_events.text_key(basis, "The city had 12 gates.")
    assert key != review_events.text_key(review_events.english_basis("ef" * 32, 8.0, 16.7), "The city had twelve gates.")
    data, index = table()
    renumbered, again = table(TEXTS[1:])
    assert data["rows"][1]["id"] == "u0002" and renumbered["rows"][0]["id"] == "u0001"
    assert review_events.text_key(index["rows"][1]["basis"], TEXTS[1]) == data["rows"][1]["textKey"]
    assert review_events.span_key("REV 21:9-11", "direct_quote") != review_events.span_key("REV 21:9-11", "allusion")
    assert review_events.audio_file_key("aa" * 32) != review_events.audio_slice_key("aa" * 32, 0, 1)


@pytest.mark.parametrize("typed", ["The city had  12 gates .", " The city had 12 gates.\n", "The city had 12 gates ."])
def test_a_proposal_gets_the_key_its_text_will_have_once_the_table_tool_applied_it(typed):
    """Positions follow their result: the key computed for a proposal when it arrives must be the key
    the Mac computes for the sentence after `l1_anchor.py revise` wrote the proposal into the table."""
    data, index = table()
    manifest = {"counts": {"sourceUnits": 3}, "sourceUnits": [
        {"sourceUnitId": row["id"], "english": row["english"], "start": row["start"], "end": row["end"], "words": [],
         "boundary": {"pauseAfterSeconds": 0.6, "clauseComplete": True}} for row in data["rows"]]}
    revised, _ = l1_anchor.revise_manifest(manifest, {"replace": {"u0002": typed}})
    applied = revised["sourceUnits"][1]
    # the tool keeps a doubled space inside the sentence; the key does not depend on it
    assert review_events.canonical_text(applied["english"]) == review_events.canonical_text(typed) == "The city had 12 gates."
    proposal = review_events.text_key(index["rows"][1]["basis"], typed)
    assert proposal == review_events.text_key(review_events.english_basis(MEDIA, applied["start"], applied["end"]), applied["english"])


def test_full_width_punctuation_is_a_different_text():
    basis = review_events.english_basis(MEDIA, 1, 2)
    assert review_events.text_key(basis, "Amen!") != review_events.text_key(basis, "Amen！"), "NFC, not NFKC"
    assert review_events.text_key(basis, "café") == review_events.text_key(basis, "café")


# ---- one event
GOOD = [event(1), event(2, "propose", text="The city had 12 gates."), event(3, "flag", note="?"), event(4, "remove"), event(5, "join"),
        event(6, "keep"), event(7, "answer", kind="span", value="confirmed"), event(8, "retract", replaces=["ev-test-000000000001"]),
        event(9, "listen", kind="audio", listen={"from": 0, "to": 12.5, "rate": 1, "basis": "timeupdate"}),
        event(10, "declare", key="gate", kind="gate", declare="done"), event(11, "issue", value={"type": "mispronounced"}),
        event(12, "resolve", dimension="text", result={"target": "base"}, covers=["ev-test-000000000002"]),
        event(13, "accept", target="ev-test-000000000002", replaces=["ev-test-000000000001"], seen={"revision": 1, "rowId": "u0002"})]
BAD = [("no id", {**event(1), "eventId": "short"}), ("another step", {**event(1), "gateId": "l3.review.es"}),
       ("another production", {**event(1), "production": "other"}), ("a key that is not a key", event(1, key="u0002")),
       ("an act for another kind of thing", event(1, "listen")), ("a proposal without text", event(1, "propose")),
       ("an empty proposal", event(1, "propose", text="   ")), ("accept without a target", {k: v for k, v in event(1).items() if k != "target"}),
       ("a retraction of nothing", event(1, "retract")), ("listening backwards", event(1, "listen", kind="audio", listen={"from": 9, "to": 3, "rate": 1, "basis": "timeupdate"})),
       ("listening measured by nothing", event(1, "listen", kind="audio", listen={"from": 0, "to": 3, "rate": 1, "basis": "trust me"})),
       ("an unknown declaration", event(1, "declare", key="gate", kind="gate", declare="approved")),
       ("a resolution of nothing", event(1, "resolve", dimension="text", result={"target": "base"})),
       ("an old version", {**event(1), "schemaVersion": "sermon-review-event-v0"})]


@pytest.mark.parametrize("value", GOOD, ids=[item["act"] + "-" + item["eventId"][-2:] for item in GOOD])
def test_events_a_page_sends_are_accepted_and_match_the_published_schema(value):
    review_events.validate_event(value, PRODUCTION, GATE)
    pytest.importorskip("jsonschema").validate(value, SCHEMA)


@pytest.mark.parametrize("name,value", BAD, ids=[name for name, _ in BAD])
def test_a_malformed_event_is_refused(name, value):
    with pytest.raises(review_events.EventError):
        review_events.validate_event(value, PRODUCTION, GATE)


def test_an_event_has_no_field_that_could_approve_anything():
    assert "approve" not in sum(review_events.ACTS.values(), ()) and "humanApproval" not in json.dumps(SCHEMA)
    state = review_fold.fold({"kind": "english", "rows": [], "spans": []}, [])
    assert "humanApproval" not in json.dumps(state)


# ---- the log
def _append(path, worker, count):
    log = review_events.EventLog(Path(path))
    for n in range(count):
        log.append([{"event": {"eventId": f"w{worker}-{n:05d}", "pad": "x" * 3000}, "contentSha256": f"{worker}-{n}"}])


def test_writers_in_other_threads_and_processes_lose_no_line(tmp_path):
    path = tmp_path / "events.ndjson"
    workers = [multiprocessing.get_context("fork").Process(target=_append, args=(str(path), n, 60)) for n in range(4)]
    threads = [threading.Thread(target=_append, args=(str(path), n, 60)) for n in range(4, 8)]
    [job.start() for job in workers + threads]
    [job.join() for job in workers + threads]
    lines = review_events.EventLog(path).lines()
    assert len(lines) == 480 and len({line["event"]["eventId"] for line in lines}) == 480
    assert all(len(line["event"]["pad"]) == 3000 for line in lines), "no line was written through another"


def test_a_line_cut_short_by_a_crash_costs_only_itself(tmp_path):
    log = review_events.EventLog(tmp_path / "events.ndjson")
    log.append([{"event": {"eventId": "one"}}])
    with open(log.path, "ab") as handle:
        handle.write(b'{"event": {"eventId": "half')          # the process died here
    assert [line["event"]["eventId"] for line in log.lines()] == ["one"]
    log.append([{"event": {"eventId": "two"}}])
    assert [line["event"]["eventId"] for line in log.lines()] == ["one", "two"]


def test_two_writers_of_one_json_file_do_not_trip_over_a_shared_temporary_file(tmp_path):
    """review_gates.write_json used one temporary name per process; the service is threaded."""
    path, errors = tmp_path / "gate.json", []

    def write(n):
        try:
            for _ in range(200):
                review_gates.write_json(path, {"writer": n, "pad": "x" * 2000})
        except OSError as error:
            errors.append(error)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert not errors and json.loads(path.read_text())["pad"] == "x" * 2000
    assert not list(tmp_path.glob(".*.tmp"))


# ---- intake
def test_only_shape_and_identity_refuse_an_event_and_a_resend_counts_once(store):
    events = review_events.EventStore(store)
    key = store.descriptor(PRODUCTION, GATE, ANN)["data"]["rows"][1]["textKey"]
    proposal = event(1, "propose", key=key, text="The city had 12 gates.")
    result = events.accept(PRODUCTION, GATE, [proposal, {"eventId": "nonsense"}, event(2, key=key)], ANN)
    assert result["stored"] == [proposal["eventId"], "ev-test-000000000002"] and result["added"] == 2
    assert [item["code"] for item in result["refused"]] == ["invalid_event"]
    assert events.accept(PRODUCTION, GATE, [proposal], ANN)["added"] == 0, "the same event again"
    records, conflicts = events.records(PRODUCTION, GATE)
    assert len(records) == 2 and not conflicts
    stored = records[0]
    assert stored["actor"] == "ann@example.com" and stored["entry"] == "local" and len(stored["resultKey"]) == 64
    assert stored["resultKey"] != key

    forged = {**proposal, "text": "Something else."}             # the same id with other content, from someone else
    events.accept(PRODUCTION, GATE, [forged], BEN)
    records, conflicts = events.records(PRODUCTION, GATE)
    assert len(records) == 2 and len(conflicts) == 1, "one copy counts on every machine; the other is reported"
    kept = next(record for record in records if record["event"]["eventId"] == proposal["eventId"])
    assert kept["contentSha256"] == min(kept["contentSha256"], conflicts[0]["contentSha256"])


def test_a_step_that_closed_or_moved_on_still_keeps_what_a_reviewer_did(store):
    events = review_events.EventStore(store)
    key = store.descriptor(PRODUCTION, GATE, ANN)["data"]["rows"][0]["textKey"]
    store.set_state(PRODUCTION, GATE, "submitted")
    assert events.accept(PRODUCTION, GATE, [event(1, key=key)], ANN)["gate"] == {"state": "submitted", "revision": 1}
    data, index = table(["Good morning, dear church.", *TEXTS[1:]])
    store.set_state(PRODUCTION, GATE, "changes_requested")
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings={**BINDINGS, "anchorManifestJsonSha256": "ef" * 32},
                    data=data, events={"enabled": True, "policy": {}}, index=index)
    old_page = event(2, "flag", key=key, seen={"revision": 1})    # a page still showing revision 1, about a sentence that is gone
    assert events.accept(PRODUCTION, GATE, [old_page], BEN)["added"] == 1
    records, _ = events.records(PRODUCTION, GATE)
    assert [record.get("arrivedAfter", {}).get("state") for record in records] == ["submitted", None]
    state = events.state(PRODUCTION, GATE)
    assert state["eventCount"] == 2 and state["approvable"], "kept, and about nothing the table shows now"
    assert json.loads((store.gate_dir(PRODUCTION, GATE) / "revisions" / "r1.json").read_text())["rows"][0]["text"] == TEXTS[0]
    assert json.loads((store.gate_dir(PRODUCTION, GATE) / "revisions" / "r2.json").read_text())["rows"][0]["text"] == "Good morning, dear church."


def test_a_step_without_review_events_refuses_them_and_says_nothing_about_them(tmp_path):
    store = review_gates.Store(tmp_path)
    store.write_production({"production": PRODUCTION, "episode": {}})
    store.open_gate(PRODUCTION, gate_id=GATE, kind="english", title="英文表批准", bindings=dict(BINDINGS), data=table()[0])
    events = review_events.EventStore(store)
    assert events.describe(PRODUCTION, GATE, ANN) is None and "events" not in store.descriptor(PRODUCTION, GATE, ANN)
    with pytest.raises(review_gates.GateError) as caught:
        events.accept(PRODUCTION, GATE, [event(1)], ANN)
    assert caught.value.code == "events_disabled"


# ---- what a new revision's sentences came from
def test_lineage_tells_applied_merged_split_and_machine_changed_apart(store):
    events = review_events.EventStore(store)
    rows = store.descriptor(PRODUCTION, GATE, ANN)["data"]["rows"]
    events.accept(PRODUCTION, GATE, [event(1, "propose", key=rows[0]["textKey"], text="Good morning, dear church."),
                                     event(2, "flag", key=rows[2]["textKey"])], ANN)
    records, _ = events.records(PRODUCTION, GATE)
    previous, state = events.indexes(PRODUCTION, GATE)[-1], events.state(PRODUCTION, GATE)
    first, second, third = previous["rows"]

    def row(row_id, start, end, text):
        basis = {"kind": "en", "media": MEDIA, "startMs": start, "endMs": end}
        return {"id": row_id, "textKey": review_events.text_key(basis, text), "basis": basis, "startMs": start, "endMs": end, "text": text}

    words = TEXTS[1].split()
    middle = second["startMs"] + 1000
    after = [row("u0001", first["startMs"], first["endMs"], "Good morning, dear church."),          # the proposal, applied
             row("u0002", second["startMs"], middle, " ".join(words[:3])),                           # cut in two
             row("u0003", middle, second["endMs"], " ".join(words[3:])),
             row("u0004", third["startMs"], third["endMs"], "So hold on to this.")]                  # nobody proposed this
    found = review_events.lineage(previous, state, after, records)
    assert found == {"u0001": {"kind": "applied", "from": ["u0001"]}, "u0002": {"kind": "split", "from": ["u0002"]},
                     "u0003": {"kind": "split", "from": ["u0002"]}, "u0004": {"kind": "machine", "from": ["u0003"]}}
    joined = [row("u0001", first["startMs"], second["endMs"], "Good morning, dear church. " + TEXTS[1]), row("u0002", third["startMs"], third["endMs"], TEXTS[2])]
    assert review_events.lineage(previous, state, joined, records) == {"u0001": {"kind": "merged", "from": ["u0001", "u0002"]}}
    untouched = [row("u0001", first["startMs"], first["endMs"], TEXTS[0]), row("u0002", second["startMs"], second["endMs"], "The town had twelve gates."),
                 row("u0003", third["startMs"], third["endMs"], TEXTS[2])]
    assert review_events.lineage(previous, state, untouched, records) == {"u0002": {"kind": "new", "from": ["u0002"]}}, \
        "a machine change where no reviewer had a position is just a new sentence"


# ---- a table that was aligned again: every sentence is timed anew, most of them by a few milliseconds
EARLIER = [{"startMs": 1000, "endMs": 2900}, {"startMs": 3500, "endMs": 6600}, {"startMs": 6600, "endMs": 9000}]


def test_an_edge_a_few_milliseconds_off_is_the_edge_the_reviewers_saw_and_one_that_moved_is_not():
    snapped = review_events.snap_to_earlier([(1004, 2890), (3500, 6590), (7100, 8990)], EARLIER, 300)
    assert snapped == [(1000, 2900), (3500, 6600), (7100, 9000)], "the third sentence starts half a second later: its own time"
    assert review_events.snap_to_earlier([(1004, 2890)], EARLIER, 0) == [(1004, 2890)], "no tolerance, nothing is read as another edge"
    assert review_events.snap_to_earlier([(1004, 2890)], [], 300) == [(1004, 2890)], "a first table has nothing before it"


def test_a_start_is_read_as_an_earlier_start_and_an_end_as_an_earlier_end():
    assert review_events.snap_to_earlier([(3510, 6590), (6610, 8995)], EARLIER, 300) == [(3500, 6600), (6600, 9000)]
    # an end that lands near an earlier start (and nowhere near an earlier end) is a new edge
    assert review_events.snap_to_earlier([(2950, 3400), (3520, 6600)], EARLIER, 300) == [(2950, 3400), (3500, 6600)]


def test_two_sentences_near_one_earlier_edge_do_not_both_become_it():
    """A sentence cut in two with a very short first part: both parts start near the old start. The
    nearer one is the old edge; the other keeps its own time and so gets a key of its own."""
    snapped = review_events.snap_to_earlier([(3490, 3600), (3640, 6600)], EARLIER, 300)
    assert snapped == [(3500, 3600), (3640, 6600)]


def test_reading_an_edge_as_an_earlier_one_never_empties_or_overlaps_a_sentence():
    close = [{"startMs": 1000, "endMs": 1100}, {"startMs": 1150, "endMs": 1300}]   # two short sentences, closer together than the tolerance
    assert review_events.snap_to_earlier([(1120, 1130)], close, 300) == [(1120, 1130)], "start 1150 and end 1100 would leave it no length"
    assert review_events.snap_to_earlier([(1000, 1290), (1291, 1400)], close, 300) == [(1000, 1290), (1291, 1400)], \
        "end 1300 and the next start 1150 would overlap: both keep their own time"
    assert review_events.snap_to_earlier([(1090, 1120), (1125, 1290)], close, 300) == [(1090, 1100), (1150, 1300)]


def test_a_sentence_whose_edges_did_not_really_move_keeps_its_key_through_a_new_alignment():
    data, first = table()
    units = [{"sourceUnitId": row["id"], "english": row["english"], "start": row["start"] + 0.004, "end": row["end"] - 0.01} for row in data["rows"]]
    units[1]["start"] += 0.5                                   # the aligner put the second sentence half a second later

    def again(tolerance_ms):
        rows = [{"id": unit["sourceUnitId"], "start": unit["start"], "end": unit["end"], "seconds": unit["end"] - unit["start"],
                 "english": unit["english"], "flags": [], "before": None, "secondPass": None, "audio": f"slices/{unit['sourceUnitId']}.wav"} for unit in units]
        page = {"summary": data["summary"], "rows": rows}
        return page, review_events.english_table(page, {"sourceUnits": units}, None, MEDIA, earlier=first, tolerance_ms=tolerance_ms)

    page, second = again(300)
    before, after = [row["textKey"] for row in first["rows"]], [row["textKey"] for row in second["rows"]]
    assert (after[0], after[2]) == (before[0], before[2]) and after[1] != before[1]
    assert [row["audioKey"] for row in page["rows"]][0] == data["rows"][0]["audioKey"]
    kept = second["rows"][0]
    assert (kept["startMs"], kept["endMs"]) == (first["rows"][0]["startMs"], first["rows"][0]["endMs"])
    assert (kept["timedStartMs"], kept["timedEndMs"]) == (kept["startMs"] + 4, kept["endMs"] - 10), "where the aligner put it is kept beside the key's edges"
    _, exact = again(0)
    assert all(a != b for a, b in zip([row["textKey"] for row in exact["rows"]], before)), "without the tolerance every sentence would be a new one"


# ---- the service
@pytest.fixture
def service(store, tmp_path):
    called = []
    server = server_module.make_server(tmp_path, port=0, on_decision=called.append)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, who=None):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        headers = {"Host": "127.0.0.1"}
        if who:
            headers.update({"Tailscale-User-Login": who["login"], "Tailscale-User-Name": who["name"]})
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        return response.status, payload

    yield request, called
    server.shutdown()
    server.server_close()


def decision(gate, payload, verdict="approved", key="0123456789abcdef0123"):
    return {"schemaVersion": "sermon-review-decision-v1", "gateId": GATE, "kind": "english", "production": PRODUCTION, "locale": None,
            "revision": gate["revision"], "bindings": gate["bindings"], "verdict": verdict,
            "checks": {"sourceIdentity": verdict == "approved"}, "payload": payload, "note": "", "idempotencyKey": key,
            "client": {"submittedAt": "2026-12-06T05:30:00Z", "userAgent": "test"}}


def test_two_reviewers_see_each_others_work_through_the_service_as_it_happens(service, store):
    request, called = service
    status, gate = request("GET", f"/api/gate?production={PRODUCTION}&gate={GATE}", who=ANN)
    assert status == 200 and gate["events"]["viewer"] == {"actor": "ann@example.com", "name": "Ann", "roles": ["review", "approve"]}
    pytest.importorskip("jsonschema").validate(gate, json.loads((ROOT / "schemas" / "sermon-review-gate-v1.schema.json").read_text(encoding="utf-8")))
    rows = gate["data"]["rows"]
    proposal = event(1, "propose", key=rows[1]["textKey"], text="The city had 12 gates.")
    listened = event(2, "listen", key=rows[1]["audioKey"], kind="audio", listen={"from": 0, "to": 2.4, "rate": 1, "basis": "clip"})
    status, saved = request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": [proposal, listened]}, who=ANN)
    assert status == 200 and saved["stored"] == [proposal["eventId"], listened["eventId"]] and saved["counted"] is True

    status, seen = request("GET", f"/api/events?production={PRODUCTION}&gate={GATE}&cursor=0", who=BEN)
    assert status == 200 and [item["event"]["eventId"] for item in seen["events"]] == [proposal["eventId"], listened["eventId"]], \
        "everyone's events: each page computes the state the Mac computes"
    assert seen["events"][0]["actor"] == "ann@example.com" and seen["events"][0]["resultKey"] and "viewer" not in seen["events"][0]
    assert seen["cursor"] == "2" and seen["gate"] == {"state": "open", "revision": 1} and seen["foldVersion"] == review_fold.FOLD_VERSION
    status, mine = request("GET", f"/api/events?production={PRODUCTION}&gate={GATE}", who=ANN)
    assert len(mine["events"]) == 2
    status, nothing = request("GET", f"/api/events?production={PRODUCTION}&gate={GATE}&cursor=2", who=BEN)
    assert nothing["events"] == [] and nothing["cursor"] == "2"

    agree = event(3, key=rows[1]["textKey"], target=proposal["eventId"])
    assert request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": [agree]}, who=BEN)[0] == 200
    table_ = review_events.fold_table("english", gate["data"])
    records = request("GET", f"/api/events?production={PRODUCTION}&gate={GATE}", who=BEN)[1]["events"]
    page_state = review_fold.fold(table_, records, gate["events"]["policy"])        # what Ben's page computes from what it was sent
    mac_state = review_events.EventStore(store).state(PRODUCTION, GATE)
    assert page_state["edits"] == mac_state["edits"] == {"replace": {"u0002": "The city had 12 gates."}, "mergeWithPrevious": [], "drop": []}
    assert page_state["rows"][1]["text"]["endorsers"] == ["ann@example.com", "ben@example.com"]
    assert not called, "saving an event starts nothing"


def test_the_service_compares_a_decision_with_the_state_it_computes_and_names_what_differs(service, store):
    request, called = service
    gate = request("GET", f"/api/gate?production={PRODUCTION}&gate={GATE}", who=ANN)[1]
    rows = gate["data"]["rows"]
    request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": [
        event(1, "propose", key=rows[1]["textKey"], text="The city had 12 gates."), event(2, "declare", key="gate", kind="gate", declare="done")]}, who=ANN)
    approval = {"mode": "events", "foldVersion": review_fold.FOLD_VERSION, "unfinished": []}
    status, reply = request("POST", "/api/decisions", decision(gate, {"edits": {"replace": {}}, "approval": approval}), who=BEN)
    assert status == 409 and reply["code"] == "state_changed"
    assert reply["details"]["differences"] == [{"kind": "text", "id": "u0002", "expected": "The city had 12 gates.", "got": None}]
    status, reply = request("POST", "/api/decisions", decision(gate, {"edits": {"replace": {}}}), who=BEN)
    assert status == 409 and reply["code"] == "page_outdated"
    status, reply = request("POST", "/api/decisions", decision(gate, {"edits": {"replace": {"u0002": "The city had 12 gates."}},
                                                                    "approval": {**approval, "foldVersion": 0}}), who=BEN)
    assert status == 409 and reply["code"] == "page_outdated"
    assert store.gate(PRODUCTION, GATE)["state"] == "open" and not called

    good = decision(gate, {"edits": {"replace": {"u0002": "The city had  12 gates ."}}, "approval": approval})   # spacing is not a difference
    status, reply = request("POST", "/api/decisions", good, who=BEN)
    assert status == 202 and called == [PRODUCTION] and store.gate(PRODUCTION, GATE)["state"] == "submitted"

    late = event(3, "flag", key=rows[0]["textKey"])
    status, saved = request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": [late]}, who=ANN)
    assert status == 200 and saved["gate"]["state"] == "submitted" and called == [PRODUCTION]
    store.set_state(PRODUCTION, GATE, "applied")
    status, saved = request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": [event(4, "remove", key=rows[2]["textKey"])]}, who=ANN)
    assert saved["gate"]["state"] == "applied" and called == [PRODUCTION, PRODUCTION], "an opinion after the approval wakes the driver"


def test_an_empty_or_missing_replacement_is_never_the_same_as_the_mac_state():
    """A replacement is a sentence. A page (or a broken state) that offers null or blank text for a
    sentence must be refused, never applied as the word "None"."""
    for value in (None, "", "   "):
        differences = []
        review_events._english_differences({"scripture": {}, "edits": {"replace": {"u0002": value}, "mergeWithPrevious": [], "drop": []}},
                                           {"edits": {"replace": {"u0002": value}}}, differences)
        assert differences == [{"kind": "text", "id": "u0002", "expected": value, "got": value}], value
    differences = []
    review_events._english_differences({"scripture": {}, "edits": {"replace": {"u0002": "The city had 12 gates."}, "mergeWithPrevious": [], "drop": []}},
                                       {"edits": {"replace": {"u0002": "The city had 12 gates."}}}, differences)
    assert differences == []


def test_events_from_another_site_or_for_an_unknown_step_are_refused(service):
    request, _ = service
    assert request("POST", "/api/events", {"production": PRODUCTION, "gate": "l9.nothing", "events": [event(1)]}, who=ANN)[0] == 404
    assert request("POST", "/api/events", {"production": PRODUCTION, "gate": GATE, "events": []}, who=ANN)[1]["code"] == "invalid_events"
    assert request("GET", f"/api/events?production={PRODUCTION}&gate={GATE}&cursor=x", who=ANN)[1]["code"] == "bad_cursor"
