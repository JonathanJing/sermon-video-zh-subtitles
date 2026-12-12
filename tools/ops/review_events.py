#!/usr/bin/env python3
"""Review events: what each reviewer did on a review step, saved as it happens.

    artifacts/weekly-auto/<production>/gates/<gateId>/events.ndjson       every accepted event, appended, never rewritten
    artifacts/weekly-auto/<production>/gates/<gateId>/revisions/r<N>.json  what revision N showed: ids, content keys, times
    artifacts/weekly-auto/reviewers.json                                   the reviewer roster (private, optional)

A review event is one action of one reviewer on one thing they saw or heard: a proposed wording,
an agreement, a cut, an answer, a stretch of audio played. It names that thing by its content key,
never by a revision or a row number, so it stays valid for as long as the thing itself is
unchanged. Events are only ever added. The current state of a step is a pure function of the
set of events (review_fold.py), so two reviewers working at once, a retry, a late arrival or a
second copy from the hosted site all end in the same state.

An event is not a receipt and the shared state is not an approval: nothing here sets
humanApproval. A decision is still one `sermon-review-decision-v1`; the Mac checks it against the
state it computes itself before the driver acts (check_decision), and the driver checks again.

Content keys are computed here and nowhere else. Pages and the hosted function carry the keys
they were shown back unchanged. Design: docs/design/multi-reviewer-review-events.zh.md.
Standard library only.
"""
from __future__ import annotations

import bisect
import fcntl
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

import review_fold
import review_gates
from review_gates import GateError

EVENT_SCHEMA = "sermon-review-event-v1"
RECORD_SCHEMA = "sermon-review-event-record-v1"
INDEX_SCHEMA = "sermon-review-revision-index-v1"
EVIDENCE_SCHEMA = "sermon-review-evidence-v1"
ROSTER_SCHEMA = "sermon-reviewers-v1"
ROSTER_NAME = "reviewers.json"
GATE_KEY = "gate"                                           # the subject key of an event about the step itself
EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{15,63}")
KEY = re.compile(r"[0-9a-f]{64}")
ACTS = {"text": ("accept", "propose", "flag", "remove", "join", "keep", "issue", "retract", "resolve"),
        "span": ("answer", "retract", "resolve"), "field": ("answer", "retract", "resolve"),
        "audio": ("listen",), "gate": ("declare", "retract")}
DECLARATIONS = ("done", "heard_elsewhere")
LISTEN_BASES = ("timeupdate", "played_ranges", "clip")
DIMENSIONS = ("text", "cut", "answer")
ROLES = ("review", "approve", "resolve", "owner")
MAX_TEXT = 4000
MAX_VALUE_BYTES = 8192
MAX_BATCH = 200
_TIDY = re.compile(r"\s+([,.;:!?])")


def canonical_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_json(value) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


# ---- content keys: the one place they are computed
def canonical_text(text: str) -> str:
    """NFC, the same punctuation tidy as l1_anchor.tidy, runs of whitespace folded to one space.

    This is what `l1_anchor.py revise` writes back for a replacement, so the key of an applied
    edit equals the key computed for its proposal. Not NFKC: that folds full-width punctuation
    into ASCII, and a reviewer who changes one into the other has changed the text."""
    text = unicodedata.normalize("NFC", str(text))
    return re.sub(r"\s+", " ", _TIDY.sub(r"\1", text)).strip()


def milliseconds(seconds: float) -> int:
    return int(round(float(seconds) * 1000))


def text_key(basis: dict, text: str) -> str:
    """The key of a sentence: where it sits (the basis) and what it says. Never its row number."""
    return sha256_json(["text", basis, canonical_text(text)])


def english_basis(media_sha256: str, start: float, end: float) -> dict:
    return {"kind": "en", "media": media_sha256, "startMs": milliseconds(start), "endMs": milliseconds(end)}


def audio_slice_key(media_sha256: str, start: float, end: float) -> str:
    return sha256_json(["audio", "source-slice", media_sha256, milliseconds(start), milliseconds(end)])


def audio_file_key(sha256: str) -> str:
    return sha256_json(["audio", "file", sha256])


def span_key(canonical_ref: str, kind: str) -> str:
    """A scripture reading: which passage and what kind of quote. Not its words, its cut or its span id."""
    return sha256_json(["span", canonical_ref, kind])


def field_key(name: str, default) -> str:
    return sha256_json(["field", name, default])


def word_count(text: str) -> int:
    return len(canonical_text(text).split())


# ---- the table a revision shows, with its keys
def snap_to_earlier(spans: list[tuple[int, int]], earlier_rows: list[dict], tolerance_ms: int) -> list[tuple[int, int]]:
    """Where each sentence sits, for its key: a start within `tolerance_ms` of a start the revision
    before had is that start, and an end likewise.

    Aligning an edited table again times every sentence anew, by a few milliseconds for most of them.
    A sentence whose words are the same and whose edges did not really move is the sentence the
    reviewers already looked at, so it keeps its key and what they said about it; one whose edge
    moved further than the tolerance gets a new key and is asked again.

    `spans` are (startMs, endMs) in the order of the table. Each earlier start is taken by at most
    one sentence, the nearest, and each earlier end likewise. A sentence keeps a length, and no
    sentence starts before the one before it ends: where reading an edge as an earlier one would
    break that, the edge that moved further keeps its own time."""
    if not earlier_rows or tolerance_ms <= 0:
        return list(spans)

    def nearest(values, edge_name: str) -> dict:
        grid, near = sorted({row[edge_name] for row in earlier_rows}), []
        for ms in sorted(set(values)):
            at = bisect.bisect_left(grid, ms)
            found = min(grid[max(0, at - 1):at + 1], key=lambda edge: (abs(edge - ms), edge))
            if abs(found - ms) <= tolerance_ms:
                near.append((abs(found - ms), ms, found))
        moved, taken = {}, set()
        for _, ms, found in sorted(near):
            if found not in taken:
                moved[ms] = found
                taken.add(found)
        return moved

    starts, ends = nearest((start for start, _ in spans), "startMs"), nearest((end for _, end in spans), "endMs")
    placed = [[starts.get(start, start), ends.get(end, end)] for start, end in spans]
    while True:
        clash = next(([(i, 0), (i, 1)] for i in range(len(placed)) if placed[i][0] >= placed[i][1]), None) \
            or next(([(i, 1), (i + 1, 0)] for i in range(len(placed) - 1) if placed[i][1] > placed[i + 1][0]), None)
        snapped = [(i, side) for i, side in clash or [] if placed[i][side] != spans[i][side]]
        if not snapped:
            break                                              # nothing left to give back (or the table itself overlaps)
        i, side = max(snapped, key=lambda at: abs(placed[at[0]][at[1]] - spans[at[0]][at[1]]))
        placed[i][side] = spans[i][side]
    return [(start, end) for start, end in placed]


def english_table(data: dict, manifest: dict, scripture: dict | None, media_sha256: str, *,
                  earlier: dict | None = None, tolerance_ms: int = 0) -> dict:
    """Add the content keys to the English page's data, in place, and return this revision's index.

    Per row: textKey, audioKey, wordCount (the timed words, which a verse cut needs one per token).
    Per scripture span: key, and the units a confirmed reading would cut or merge.

    `earlier` is the index of the revision before. Edges that sit within `tolerance_ms` of one of its
    edges are read as that edge (snap_to_earlier), and the keys are made from those: the index keeps
    them as startMs and endMs, and the times of this revision as timedStartMs and timedEndMs."""
    units = {unit["sourceUnitId"]: unit for unit in manifest["sourceUnits"]}
    timed = [(milliseconds(units[row["id"]]["start"]), milliseconds(units[row["id"]]["end"])) for row in data["rows"]]
    placed = snap_to_earlier(timed, (earlier or {}).get("rows") or [], tolerance_ms)
    rows = []
    for row, (start_ms, end_ms), (timed_start, timed_end) in zip(data["rows"], placed, timed):
        unit = units[row["id"]]
        basis = english_basis(media_sha256, start_ms / 1000, end_ms / 1000)
        row["textKey"] = text_key(basis, row["english"])
        row["audioKey"] = audio_slice_key(media_sha256, start_ms / 1000, end_ms / 1000)
        row["wordCount"] = len(unit.get("words") or [])
        rows.append({"id": row["id"], "textKey": row["textKey"], "audioKey": row["audioKey"], "basis": basis,
                     "startMs": start_ms, "endMs": end_ms, "text": row["english"], "wordCount": row["wordCount"],
                     **({"timedStartMs": timed_start, "timedEndMs": timed_end} if (timed_start, timed_end) != (start_ms, end_ms) else {})})
    spans = []
    marked = {span["spanId"]: span for span in (scripture or {}).get("spans", [])}
    for span in (data.get("scripture") or {}).get("spans", []):
        recut = (marked.get(span["spanId"]) or {}).get("recut") or {}
        span["key"] = span_key(span["canonicalRef"], span["kind"])
        span["recutUnitIds"] = sorted({cut["sourceUnitId"] for cut in recut.get("splitBefore") or []})
        span["recutMergeUnitIds"] = sorted(recut.get("mergeWithPrevious") or [])
        spans.append({"spanId": span["spanId"], "key": span["key"], "canonicalRef": span["canonicalRef"], "kind": span["kind"]})
    return {"schemaVersion": INDEX_SCHEMA, "kind": "english", "rows": rows, "spans": spans}


TRACK_CHANGED_FLAGS = ("fixed", "rerendered", "unclear")    # what the last request for changes did to a sentence


def target_basis(locale: str, sentence_id: str) -> dict:
    return {"kind": "target", "locale": locale, "id": sentence_id}


def dub_key(locale: str, sentence_id: str, wav_sha256: str | None, track_sha256: str) -> str:
    """One sentence's dubbed audio: the hash of the WAV that went into the track. A sentence that is
    not dubbed again keeps its key across versions of the track, so what was heard stays heard.
    The sentence id is part of the key: two sentences with the same bytes are still two sentences.
    Without the file the key follows the track, so it has to be heard again on every version."""
    if wav_sha256:
        return sha256_json(["audio", {"kind": "dub", "locale": locale, "id": sentence_id, "sha256": wav_sha256}])
    return sha256_json(["audio", {"kind": "dub-in-track", "locale": locale, "id": sentence_id, "track": track_sha256}])


def track_table(data: dict, dub_sha256: dict, review_mp3_sha256: str, earlier_indexes: list[dict]) -> dict:
    """Add the content keys to a track page's data, in place, and return this revision's index.

    Per row: textKey (language, sentence, translated text) and dubKey. The track gets its key, and
    `earlier` lists where each sentence's audio sat on the earlier versions of the track, so listening
    recorded there can be read as "these sentences were heard"."""
    locale = data["locale"]
    data["track"]["key"] = audio_file_key(review_mp3_sha256)
    rows = []
    for row in data["rows"]:
        row["textKey"] = text_key(target_basis(locale, row["id"]), row["target"])
        row["dubKey"] = dub_key(locale, row["id"], dub_sha256.get(row["id"]), review_mp3_sha256)
        rows.append({"id": row["id"], "textKey": row["textKey"], "dubKey": row["dubKey"], "start": row["start"], "dur": row["dur"]})
    earlier, seen = [], {data["track"]["key"]}
    for index in earlier_indexes:
        key = (index.get("track") or {}).get("key")
        if index.get("kind") == "track" and key and key not in seen:
            seen.add(key)
            earlier.append({"trackKey": key, "rows": [{"dubKey": row["dubKey"], "start": row["start"], "dur": row["dur"]} for row in index["rows"]]})
    data["earlier"] = earlier
    return {"schemaVersion": INDEX_SCHEMA, "kind": "track", "locale": locale,
            "track": {"key": data["track"]["key"], "seconds": data["track"]["seconds"], "reviewMp3Sha256": review_mp3_sha256}, "rows": rows}


FIELD_KINDS = ("decisions", "confirm")                     # steps made of a few answers


def fields_table(data: dict, offered: list[dict], earlier_indexes: list[dict]) -> dict:
    """The answers a step asks for, each with its content key, written into the page data.

    `offered` is [{id, default, required?, about?, allowed?, multi?}]. `allowed` lists the values the
    page offers for a question that is a choice (`multi`: any non-empty selection of them); an answer
    outside them is kept like any other and stands in the way of an approval (not_offered), because
    the driver would read a value it does not know as "none of these". A field's key holds its id and the value the
    page offers (or `about`, when the question is about something that is not a default: the
    published files of a check after publishing). A changed offer is a new key, so only that field
    is asked again; the keys the field had in earlier versions let the page show what was chosen then.
    Returns the revision index."""
    fields = []
    for entry in offered:
        key = field_key(entry["id"], entry["about"] if "about" in entry else entry["default"])
        before = [next((field["key"] for field in index.get("fields", []) if field["id"] == entry["id"]), None)
                  for index in sorted(earlier_indexes, key=lambda index: index["revision"], reverse=True)]
        before = [found for found in before if found]
        fields.append({"id": entry["id"], "key": key, "default": entry["default"], "required": bool(entry.get("required")),
                       "changed": bool(before) and before[0] != key,
                       "earlierKeys": list(dict.fromkeys(found for found in before if found != key)),
                       **({"allowed": list(entry["allowed"]), "multi": bool(entry.get("multi"))} if "allowed" in entry else {})})
    data["fields"] = fields
    return {"schemaVersion": INDEX_SCHEMA, "kind": "fields", "fields": [{"id": field["id"], "key": field["key"]} for field in fields]}


def not_offered(fields: list[dict], answers: dict) -> list[str]:
    """The questions whose shared answer is not one of the values the page offers."""
    found = []
    for field in fields:
        if "allowed" not in field or field["id"] not in answers:
            continue
        value, allowed = answers[field["id"]], field["allowed"]
        if field.get("multi"):
            ok = isinstance(value, list) and bool(value) and all(item in allowed for item in value)
        else:
            ok = value in allowed
        if not ok and value != field.get("default"):
            found.append(field["id"])
    return sorted(found)


KICKOFF_CHOICES = ("form", "locales", "sync", "publish", "speakerId")


def kickoff_offers(data: dict) -> list[dict]:
    """The answers a kickoff page asks for, from its data. Each language's title is its own answer, so
    a corrected title asks only that language again, and two reviewers can each fix a language."""
    locales = [option["value"] for choice in data["choices"] if choice["key"] == "locales" for option in choice["options"]]
    return ([{"id": choice["key"], "default": choice["value"], "allowed": [option["value"] for option in choice["options"]],
              "multi": bool(choice.get("multi"))} for choice in data["choices"]]
            + [{"id": f"title:{locale}", "default": str(data["title"]["titles"].get(locale) or "")} for locale in locales]
            + [{"id": "titleFormat", "default": data["title"]["format"]},
               {"id": "window", "default": {"start": data["window"]["start"], "end": data["window"]["end"]}},
               {"id": "passages", "default": data["passages"]["value"]},
               {"id": "deliverables", "default": [{"n": item["n"], "deliver": True, "reason": None} for item in data["deliverables"]]}])


def _deliverables(rows) -> list:
    return [{"n": row.get("n"), "deliver": bool(row.get("deliver")), "reason": None if row.get("deliver") else str(row.get("reason") or "").strip()}
            for row in rows or []]


def fields_view(kind: str, payload: dict | None = None, answers: dict | None = None) -> dict:
    """field id -> value, read from a decision payload or from the shared answers, in the one form
    the two are compared in. A field in dispute has no shared answer and is left out, and so is the
    title of a language that is not being made; the comparison then covers the others."""
    if kind == "decisions" and answers is not None:
        view = {name: answers[name] for name in (*KICKOFF_CHOICES, "titleFormat", "passages") if name in answers}
        view.update({f"title:{locale}": str(answers[f"title:{locale}"] or "").strip()
                     for locale in answers.get("locales") or [] if f"title:{locale}" in answers})
        if "window" in answers:
            view["window"] = {"start": answers["window"].get("start"), "end": answers["window"].get("end")}
        if "deliverables" in answers:
            view["deliverables"] = _deliverables(answers["deliverables"])
        return view
    if kind == "decisions":
        chosen, title, window = payload.get("decisions") or {}, payload.get("title") or {}, payload.get("window") or {}
        view = {**{name: chosen.get(name) for name in KICKOFF_CHOICES}, "titleFormat": title.get("format"),
                "window": {"start": window.get("start"), "end": window.get("end")}, "deliverables": _deliverables(payload.get("deliverables"))}
        view.update({f"title:{locale}": str((title.get("titles") or {}).get(locale) or "").strip() for locale in chosen.get("locales") or []})
        if "passages" in payload:
            view["passages"] = payload["passages"]
        return view
    if kind == "confirm":
        if answers is not None:
            return dict(answers)
        return {f"{locale}:{item}": value for locale, entry in (payload.get("locales") or {}).items()
                for item, value in ((entry or {}).get("items") or {}).items()}
    raise ValueError(f"no fields for a {kind} step")


def fold_table(kind: str, data: dict) -> dict:
    """What the state function reads from a page's data. The page builds the same thing from the same data."""
    if kind in FIELD_KINDS:
        return {"kind": "fields", "fields": data["fields"]}
    if kind == "track":
        return {"kind": "track", "track": {"key": data["track"]["key"], "seconds": data["track"]["seconds"]},
                "rows": [{"id": row["id"], "key": row["textKey"], "dubKey": row["dubKey"], "start": row["start"], "dur": row["dur"],
                          "flagged": bool(row.get("flags")), "changed": any(flag in TRACK_CHANGED_FLAGS for flag in row.get("flags") or [])}
                         for row in data["rows"]],
                "earlier": data.get("earlier") or [], "previousMode": (data.get("previous") or {}).get("listeningMode")}
    if kind != "english":
        raise ValueError(f"no shared state for a {kind} step yet")
    return {"kind": "english",
            "rows": [{"id": row["id"], "key": row["textKey"], "text": row["english"], "wordCount": row.get("wordCount"),
                      "lineage": row.get("lineage")} for row in data["rows"]],
            "spans": [{"spanId": span["spanId"], "key": span["key"], "kind": span["kind"], "required": span["status"] == "pending",
                       "recutNeeded": bool(span.get("recutNeeded")), "recutUnitIds": span.get("recutUnitIds") or [],
                       "recutMergeUnitIds": span.get("recutMergeUnitIds") or [], "unitIds": span.get("sourceUnitIds") or []}
                      for span in (data.get("scripture") or {}).get("spans", [])]}


# ---- one event
class EventError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _small_json(value, limit=MAX_VALUE_BYTES) -> bool:
    try:
        return len(canonical_json(value)) <= limit
    except (TypeError, ValueError):
        return False


def validate_event(event, production: str, gate_id: str) -> None:
    """Shape only. Whether the step is open, which revision it is on and whether the thing the
    event is about still exists are not reasons to refuse: the event is a fact and is kept."""
    def bad(message: str):
        raise EventError("invalid_event", message)

    if not isinstance(event, dict):
        bad("an event is a JSON object")
    if event.get("schemaVersion") != EVENT_SCHEMA:
        bad("unknown event version")
    if not isinstance(event.get("eventId"), str) or not EVENT_ID.fullmatch(event["eventId"]):
        bad("eventId must be 16 to 64 letters, digits or hyphens")
    if event.get("production") != production or event.get("gateId") != gate_id:
        bad("the event names another production or step")
    subject = event.get("subject")
    if not isinstance(subject, dict) or subject.get("type") not in ACTS or set(subject) != {"type", "key"}:
        bad("subject needs a type and a key")
    kind, key = subject["type"], subject["key"]
    if (key != GATE_KEY) if kind == "gate" else (not isinstance(key, str) or not KEY.fullmatch(key)):
        bad("subject.key is not a content key")
    act = event.get("act")
    if act not in ACTS[kind]:
        bad(f"{act} is not something done to a {kind}")
    replaces = event.get("replaces", [])
    if not isinstance(replaces, list) or len(replaces) > 16 or any(not isinstance(x, str) or not EVENT_ID.fullmatch(x) for x in replaces):
        bad("replaces must list event ids")
    client = event.get("client")
    if not isinstance(client, dict) or not isinstance(client.get("device"), str) or not 1 <= len(client["device"]) <= 64 \
            or not isinstance(client.get("at"), str) or len(client["at"]) > 40:
        bad("client needs a device and a time")
    if "seen" in event and (not isinstance(event["seen"], dict) or not _small_json(event["seen"], 2048)):
        bad("seen is too large")
    if "note" in event and (not isinstance(event["note"], str) or len(event["note"]) > MAX_TEXT):
        bad("note is too long")
    if act == "propose":
        text = event.get("text")
        if not isinstance(text, str) or len(text) > MAX_TEXT or not canonical_text(text):
            bad("a proposal needs its text")
    elif act == "accept":
        target = event.get("target")
        if target != "base" and not (isinstance(target, str) and EVENT_ID.fullmatch(target)):
            bad("accept names the base text or a proposal")
    elif act in ("answer", "issue"):
        if "value" not in event or event["value"] is None or not _small_json(event["value"]):
            bad(f"{act} needs a value")
    elif act == "listen":
        heard = event.get("listen")
        numbers = isinstance(heard, dict) and all(isinstance(heard.get(name), (int, float)) and not isinstance(heard.get(name), bool)
                                                  for name in ("from", "to", "rate"))
        if not numbers or not 0 <= heard["from"] < heard["to"] <= 86400 or not 0.25 <= heard["rate"] <= 4 \
                or heard.get("basis") not in LISTEN_BASES:
            bad("listen needs from, to, rate and how it was measured")
    elif act == "declare":
        if event.get("declare") not in DECLARATIONS:
            bad("unknown declaration")
    elif act == "retract":
        if not replaces:
            bad("a retraction names what it takes back")
    elif act == "resolve":
        covers, result = event.get("covers"), event.get("result")
        if event.get("dimension") not in DIMENSIONS or not isinstance(result, dict) or not _small_json(result):
            bad("a resolution names its dimension and its result")
        if not isinstance(covers, list) or len(covers) > 64 or any(not isinstance(x, str) or not EVENT_ID.fullmatch(x) for x in covers):
            bad("a resolution lists the events it settles")


def content_sha(event: dict, login: str | None) -> str:
    """What makes two copies of an event the same copy: its content and who sent it."""
    return sha256_json({"event": event, "login": (login or "").lower()})


# ---- who is who
class Roster:
    """Maps the identities a person signs in with to one reviewer. Without a roster file every
    identity is its own reviewer who may review and approve, and the Mac's own user settles
    disagreements: the person at the production machine is the owner."""

    def __init__(self, value: dict | None):
        self.value = value
        self.by_login = {}
        for person in (value or {}).get("reviewers", []):
            for login in person.get("logins", []):
                self.by_login[str(login).lower()] = person

    @classmethod
    def load(cls, store: review_gates.Store) -> "Roster":
        path = store.root / ROSTER_NAME
        if not path.is_file():
            return cls(None)
        value = review_gates.read_json(path)
        ids = [person.get("id") for person in value.get("reviewers", [])]
        if value.get("schemaVersion") != ROSTER_SCHEMA or len(ids) != len(set(ids)) or any(
                not isinstance(person.get("id"), str) or not person["id"] or not set(person.get("roles", [])) <= set(ROLES)
                for person in value.get("reviewers", [])):
            raise GateError(500, "bad_roster", "审核人名单格式不对")
        return cls(value)

    def sha256(self) -> str | None:
        return sha256_json(self.value) if self.value is not None else None

    def actor(self, viewer: dict, gate_id: str | None = None, locale: str | None = None) -> dict | None:
        """{id, name, roles} for a signed-in identity, or None when a roster exists and does not name it."""
        login = str((viewer or {}).get("login") or "").lower()
        if not login:
            return None
        if self.value is None:
            roles = ["review", "approve"] + (["resolve", "owner"] if viewer.get("source") == "local" else [])
            return {"id": login, "name": viewer.get("name") or login, "roles": roles}
        person = self.by_login.get(login)
        if person is None:
            return None
        gates, locales = person.get("gates"), person.get("locales")
        if gates and gate_id and not any(gate_id == g or gate_id.startswith(g) for g in gates):
            return None
        if locales and locale and locale not in locales:
            return None
        return {"id": person["id"], "name": person.get("name") or person["id"], "roles": list(person.get("roles") or ["review", "approve"])}

    def names(self) -> dict:
        return {person["id"]: person.get("name") or person["id"] for person in (self.value or {}).get("reviewers", [])}


# ---- the log
class EventLog:
    """One step's events. Appends take an exclusive lock and write whole lines; nothing is ever
    read, changed and written back, so two writers cannot lose each other's lines."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, records: list[dict]) -> None:
        if not records:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = "".join(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n" for record in records).encode("utf-8")
        with open(self.path, "ab") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                if handle.tell() and not self._ends_with_newline():
                    handle.write(b"\n")                    # a line cut short by a crash stays one bad line
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _ends_with_newline(self) -> bool:
        with open(self.path, "rb") as handle:
            handle.seek(-1, os.SEEK_END)
            return handle.read(1) == b"\n"

    def lines(self) -> list[dict]:
        """Every complete line, in file order. A line that does not parse (a crash mid-write) is skipped."""
        if not self.path.is_file():
            return []
        records = []
        with open(self.path, "rb") as handle:
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break                                   # the unfinished last line
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("event"), dict):
                    records.append(record)
        return records


def effective(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """One record per eventId. A resend has the same content and counts once. Two different
    contents under one id (a defect, or someone using another's id) keep the copy with the smaller
    content hash on every machine; the other is returned as a conflict and never counted."""
    chosen: dict[str, dict] = {}
    conflicts = []
    for record in records:
        event_id = record["event"]["eventId"]
        held = chosen.get(event_id)
        if held is None:
            chosen[event_id] = record
        elif held["contentSha256"] != record["contentSha256"]:
            keep, drop = sorted((held, record), key=lambda item: item["contentSha256"])
            chosen[event_id] = keep
            if drop["contentSha256"] not in {item["contentSha256"] for item in conflicts}:
                conflicts.append(drop)
    return list(chosen.values()), conflicts


class EventStore:
    """Review events on top of the gate store."""

    def __init__(self, store: review_gates.Store):
        self.store = store

    # ---- where things are
    def log(self, production: str, gate_id: str) -> EventLog:
        return EventLog(self.store.gate_dir(production, gate_id) / "events.ndjson")

    def enabled(self, gate: dict) -> bool:
        return bool((gate.get("events") or {}).get("enabled"))

    def indexes(self, production: str, gate_id: str) -> list[dict]:
        folder = self.store.gate_dir(production, gate_id) / "revisions"
        found = [review_gates.read_json(path) for path in folder.glob("r*.json")] if folder.is_dir() else []
        return sorted(found, key=lambda index: index["revision"])

    def write_index(self, production: str, gate_id: str, revision: int, index: dict, bindings: dict) -> Path:
        """What this revision showed. Written once: a later open of the same revision changes nothing."""
        path = self.store.gate_dir(production, gate_id) / "revisions" / f"r{revision}.json"
        review_gates.write_once(path, {**index, "production": production, "gateId": gate_id, "revision": revision,
                                       "bindings": bindings, "writtenAt": review_gates.now_iso()})
        return path

    def bases(self, production: str, gate_id: str) -> dict:
        """text key -> key basis, over every revision: what a proposal's result key is computed from."""
        return {row["textKey"]: row["basis"] for index in self.indexes(production, gate_id) for row in index.get("rows", []) if row.get("basis")}

    # ---- intake
    def accept(self, production: str, gate_id: str, events, viewer: dict, *, entry: str = "local",
               received_at: str | None = None, cloud_id: str | None = None) -> dict:
        """Store what can be stored. Only identity and shape refuse an event; a closed step, an
        old revision or a thing that has since changed do not."""
        self.store.gate(production, gate_id)
        with self.store.locked(production, gate_id):
            return self._accept(production, gate_id, events, viewer, entry, received_at, cloud_id)

    def _accept(self, production, gate_id, events, viewer, entry, received_at, cloud_id) -> dict:
        gate = self.store.gate(production, gate_id)
        if not self.enabled(gate):
            raise GateError(409, "events_disabled", "这一步没有启用逐步保存")
        if not isinstance(events, list) or not 0 < len(events) <= MAX_BATCH:
            raise GateError(400, "invalid_events", "events 必须是 1 到 200 条事件")
        roster = Roster.load(self.store)
        actor = roster.actor(viewer, gate_id, gate.get("locale"))
        bases = self.bases(production, gate_id)
        known = {record["event"]["eventId"]: record["contentSha256"] for record in self.log(production, gate_id).lines()}
        now = received_at or review_gates.now_iso()
        late = gate["state"] in ("submitted", "applied", "changes_requested")
        stored, refused, fresh = [], [], []
        for event in events:
            event_id = event.get("eventId") if isinstance(event, dict) else None
            try:
                validate_event(event, production, gate_id)
            except EventError as error:
                refused.append({"eventId": event_id, "code": error.code, "message": error.message})
                continue
            digest = content_sha(event, viewer.get("login"))
            stored.append(event_id)
            if known.get(event_id) == digest:
                continue                                   # the same event again: already kept
            known[event_id] = digest
            record = {"schemaVersion": RECORD_SCHEMA, "event": event, "contentSha256": digest, "receivedAt": now, "entry": entry,
                      "viewer": {"login": viewer.get("login"), "name": viewer.get("name"), "source": viewer.get("source")},
                      "actor": actor["id"] if actor else None, "actorName": actor["name"] if actor else None,
                      "roles": actor["roles"] if actor else []}
            if event["act"] == "propose":
                basis = bases.get(event["subject"]["key"])
                record["resultKey"] = text_key(basis, event["text"]) if basis else None
            if late:
                record["arrivedAfter"] = {"state": gate["state"], "revision": gate["revision"]}
            if cloud_id:
                record["cloudId"] = cloud_id
            fresh.append(record)
        self.log(production, gate_id).append(fresh)
        return {"stored": stored, "refused": refused, "added": len(fresh), "foldVersion": review_fold.FOLD_VERSION,
                "counted": actor is not None, "gate": {"state": gate["state"], "revision": gate["revision"]}}

    # ---- reading
    def records(self, production: str, gate_id: str) -> tuple[list[dict], list[dict]]:
        """(counted candidates, conflicts). An event stored before its sender was on the roster is
        resolved against the roster as it is now, so adding the person makes their events count."""
        gate = self.store.gate(production, gate_id)
        records, conflicts = effective(self.log(production, gate_id).lines())
        roster, bases = None, None
        for record in records:
            if record.get("actor") is None:
                roster = roster or Roster.load(self.store)
                actor = roster.actor(record.get("viewer") or {}, gate_id, gate.get("locale"))
                if actor:
                    record.update(actor=actor["id"], actorName=actor["name"], roles=actor["roles"])
            if record["event"]["act"] == "propose" and not record.get("resultKey"):
                bases = self.bases(production, gate_id) if bases is None else bases
                basis = bases.get(record["event"]["subject"]["key"])
                record["resultKey"] = text_key(basis, record["event"]["text"]) if basis else None
        return records, conflicts

    def since(self, production: str, gate_id: str, cursor: str | None, viewer: dict) -> dict:
        """Events after a cursor, as a page reads them: everyone's, so every page computes the state the
        Mac computes (who took part, and on a track which seconds were heard by whom)."""
        gate = self.store.gate(production, gate_id)
        if not self.enabled(gate):
            raise GateError(409, "events_disabled", "这一步没有启用逐步保存")
        try:
            start = max(0, int(cursor or 0))
        except ValueError as exc:
            raise GateError(400, "bad_cursor", "cursor 不对") from exc
        total, tail = self.tail(production, gate_id, start)
        return {"events": [public_record(record) for record in tail], "cursor": str(total), "foldVersion": review_fold.FOLD_VERSION,
                "gate": {"state": gate["state"], "revision": gate["revision"]}}

    def tail(self, production: str, gate_id: str, start: int = 0) -> tuple[int, list[dict]]:
        """(lines in the log, the records after the first `start` of them), each with its reviewer and
        result key as the roster and the revisions say now. A record's place in the log is its order
        on every machine: the hosted copy carries the same number."""
        gate = self.store.gate(production, gate_id)
        lines = self.log(production, gate_id).lines()
        roster, bases = Roster.load(self.store), None
        for record in lines[start:]:
            if record.get("actor") is None:
                actor = roster.actor(record.get("viewer") or {}, gate_id, gate.get("locale"))
                if actor:
                    record.update(actor=actor["id"], actorName=actor["name"], roles=actor["roles"])
            if record["event"]["act"] == "propose" and not record.get("resultKey"):
                bases = self.bases(production, gate_id) if bases is None else bases
                basis = bases.get(record["event"]["subject"]["key"])
                record["resultKey"] = text_key(basis, record["event"]["text"]) if basis else None
        return len(lines), lines[start:]

    def hosted_reviewers(self, production: str, gate_id: str) -> dict:
        """Who each sign-in is on this step, for the hosted site: it stores an event before this Mac
        has seen it and has to show whose it is meanwhile. `open` means there is no roster, so every
        whitelisted sign-in is its own reviewer."""
        gate = self.store.gate(production, gate_id)
        roster = Roster.load(self.store)
        people = {}
        for login in sorted(roster.by_login):
            actor = roster.actor({"login": login, "source": "google"}, gate_id, gate.get("locale"))
            if actor:
                people[login] = {"actor": actor["id"], "name": actor["name"], "roles": actor["roles"]}
        return {"open": roster.value is None, "byLogin": people}

    # ---- state
    def state(self, production: str, gate_id: str) -> dict:
        gate = self.store.gate(production, gate_id)
        data = self.store.gate_data(production, gate_id)
        records, conflicts = self.records(production, gate_id)
        folded = review_fold.fold(fold_table(gate["kind"], data), records, (gate.get("events") or {}).get("policy"))
        folded["conflictingCopies"] = len(conflicts)
        if folded.get("kind") == "fields":
            # a check of the Mac's own, outside the shared state function: no page can send such an answer
            unknown = not_offered(data.get("fields") or [], folded["answers"])
            if unknown:
                folded["blockers"] = folded["blockers"] + [{"code": "not_offered", "fields": unknown}]
                folded["approvable"] = False
        return folded

    def late(self, production: str, gate_id: str) -> dict:
        """Opinions that arrived after this revision was approved and applied. They are kept and
        change nothing that was applied; `changes` says whether the result would be different with
        them, which is what the owner and every later human step have to be told."""
        gate = self.store.gate(production, gate_id)
        records, _ = self.records(production, gate_id)
        after = [record for record in records if (record.get("arrivedAfter") or {}).get("state") == "applied"
                 and record["arrivedAfter"].get("revision") == gate["revision"] and record.get("actor")
                 and record["event"]["act"] not in ("listen", "declare")]
        if gate["state"] != "applied" or not after:
            return {"events": [], "changes": False}
        late_ids = {record["event"]["eventId"] for record in after}
        data = self.store.gate_data(production, gate_id)
        table, policy = fold_table(gate["kind"], data), (gate.get("events") or {}).get("policy")
        codes = lambda state: sorted({blocker["code"] for blocker in state["blockers"]})
        result = lambda state: ((state["issueIds"], state["marks"]) if state.get("kind") == "track"     # listening after an approval changes nothing
                                else (state["answers"], codes(state)) if state.get("kind") == "fields"
                                else (state["edits"], state["scripture"], codes(state)))
        with_them = review_fold.fold(table, records, policy)
        without = review_fold.fold(table, [record for record in records if record["event"]["eventId"] not in late_ids], policy)
        return {"events": [public_record(record) for record in after], "changes": result(with_them) != result(without)}

    def describe(self, production: str, gate_id: str, viewer: dict) -> dict | None:
        """What the gate descriptor says about events: whether they are on, the policy, and who the viewer is."""
        gate = self.store.gate(production, gate_id)
        if not self.enabled(gate):
            return None
        roster = Roster.load(self.store)
        me = roster.actor(viewer, gate_id, gate.get("locale"))
        return {"enabled": True, "foldVersion": review_fold.FOLD_VERSION,
                "policy": review_fold.policy_with_defaults((gate.get("events") or {}).get("policy")),
                "viewer": {"actor": me["id"], "name": me["name"], "roles": me["roles"]} if me else None,
                "names": roster.names()}


# ---- what the driver tells people about while a step is open
DISAGREEMENTS = ("disagree", "resolve_conflict")


def disagreements(state: dict) -> list[str]:
    """The places where reviewers hold different positions that somebody has to settle before the
    step can be approved, as stable labels. A question one reviewer left open, or one reviewer's
    own two answers, is not a disagreement between people and is not listed."""
    def differs(position: dict | None) -> bool:
        return bool(position) and position.get("status") == "pending" and position.get("reason") in DISAGREEMENTS

    found = []
    for row in state.get("rows") or []:
        found += [f"{name}:{row['id']}" for name in ("text", "cut") if differs(row.get(name) if isinstance(row.get(name), dict) else None)]
    found += [f"span:{span['spanId']}" for span in state.get("spans") or [] if differs(span.get("answer"))]
    found += [f"field:{field['id']}" for field in state.get("fields") or [] if differs(field.get("answer"))]
    return sorted(found)


def masked_login(login: str) -> str:
    """A sign-in as a notice may show it: enough for the owner to tell which whitelist entry it is."""
    name, at, domain = str(login or "").partition("@")
    return (name[:1] + "***" + at + domain) if name else "***"


def unlisted(records: list[dict]) -> dict:
    """sign-in -> how many of its actions are kept without being counted, because the roster does
    not name that sign-in as a reviewer of this step."""
    found: dict[str, int] = {}
    for record in records:
        login = str((record.get("viewer") or {}).get("login") or "").lower()
        if not record.get("actor") and login:
            found[login] = found.get(login, 0) + 1
    return found


def public_record(record: dict) -> dict:
    """A stored record as a page sees it: the event, who (by reviewer id and name), and the result key."""
    out = {"event": record["event"], "actor": record.get("actor"), "actorName": record.get("actorName"),
           "roles": record.get("roles") or [], "receivedAt": record.get("receivedAt"), "contentSha256": record.get("contentSha256")}
    if record.get("resultKey"):
        out["resultKey"] = record["resultKey"]
    if record.get("arrivedAfter"):
        out["arrivedAfter"] = record["arrivedAfter"]
    return out


# ---- what a new revision's rows came from
def lineage(previous_index: dict | None, previous_state: dict | None, rows: list[dict], records: list[dict]) -> dict:
    """row id -> {kind, from}. Keys that already existed need nothing. For a new key the Mac says
    what it came from, by time overlap with the revision before:

      applied  the text is a proposal's result at the same place: its endorsers follow it (the state function does that)
      merged   several earlier sentences, joined in order, with the texts that were settled on them
      split    one earlier sentence cut into pieces whose words, in order, are its settled text
      machine  the place had a reviewer's position and now reads something nobody settled on
      new      anything else"""
    if not previous_index:
        return {}
    before = previous_index.get("rows", [])
    known = {row["textKey"] for row in before}
    settled = {row["id"]: row for row in (previous_state or {}).get("rows", [])}
    proposed = {record.get("resultKey") for record in records if record["event"]["act"] == "propose" and record.get("actor")}
    touched_keys = {record["event"]["subject"]["key"] for record in records if record.get("actor") and record["event"]["subject"]["type"] == "text"}

    def decided(row: dict) -> str:
        state = settled.get(row["id"])
        text = state["text"].get("resultText") if state and state["text"]["status"] in ("agreed", "resolved") else None
        return canonical_text(text if text is not None else row["text"])

    def had_position(row: dict) -> bool:
        return row["textKey"] in touched_keys or row["textKey"] in proposed

    out = {}
    for row in rows:
        if row["textKey"] in known:
            continue
        over = [old for old in before if old["startMs"] < row["endMs"] and old["endMs"] > row["startMs"]]
        origin = {"from": [old["id"] for old in over]}
        text = canonical_text(row["text"])
        if len(over) == 1 and (over[0]["startMs"], over[0]["endMs"]) == (row["startMs"], row["endMs"]):
            kind = "applied" if row["textKey"] in proposed else ("machine" if had_position(over[0]) else "new")
        elif len(over) > 1 and over[0]["startMs"] == row["startMs"] and over[-1]["endMs"] == row["endMs"]:
            joined = canonical_text(" ".join(decided(old) for old in over))
            kind = "merged" if joined == text else ("machine" if any(had_position(old) for old in over) else "new")
        elif len(over) == 1 and over[0]["startMs"] <= row["startMs"] and over[0]["endMs"] >= row["endMs"]:
            pieces = [piece for piece in rows if piece["startMs"] >= over[0]["startMs"] and piece["endMs"] <= over[0]["endMs"]]
            whole = canonical_text(" ".join(piece["text"] for piece in pieces))
            kind = "split" if whole == decided(over[0]) else ("machine" if had_position(over[0]) else "new")
        else:
            kind = "machine" if any(had_position(old) for old in over) else "new"
        out[row["id"]] = {"kind": kind, **origin}
    return out


def prepare_revision(store: review_gates.Store, production: str, gate_id: str, kind: str, data: dict, index: dict) -> dict:
    """Before a step opens a revision: say what each sentence with a new key came from.

    Reads the revision before (its index, and the state the events gave it) while its data is
    still on disk, and writes `lineage` into the rows of `data` and of `index`. Returns the lineage."""
    events = EventStore(store)
    try:
        gate = store.gate(production, gate_id)
    except GateError:
        return {}
    earlier = events.indexes(production, gate_id)
    if not earlier or not events.enabled(gate):
        return {}
    records, _ = events.records(production, gate_id)
    came_from = lineage(earlier[-1], events.state(production, gate_id), index["rows"], records)
    for rows in (data["rows"], index["rows"]):
        for row in rows:
            if row["id"] in came_from:
                row["lineage"] = came_from[row["id"]]
    return came_from


OWNER_ONLY_KINDS = ("publish", "poster")


def decision_check(store: review_gates.Store, viewer: dict):
    """The check the server hands to Store.record_decision: who may decide, and whether the decision
    is what the shared state says."""
    def check(gate: dict, decision: dict) -> None:
        roster = Roster.load(store)
        actor = roster.actor(viewer, gate["gateId"], gate.get("locale"))
        if roster.value is not None:
            needed = "owner" if gate["kind"] in OWNER_ONLY_KINDS else "approve"
            if actor is None or needed not in actor["roles"]:
                raise GateError(403, "not_a_reviewer", "这个身份不能对这一步提交决定")
        events = EventStore(store)
        if events.enabled(gate):
            check_decision(events.state(gate["production"], gate["gateId"]), decision, actor=actor["id"] if actor else None)
        if gate["kind"] == "publish" and decision.get("verdict") == "approved":
            # opinions that reached an approved step after its approval: publishing is authorized by someone who saw each of them
            data = store.gate_data(gate["production"], gate["gateId"])
            listed = sorted(item["key"] for item in data.get("lateOpinions") or [])
            if sorted((decision.get("payload") or {}).get("acknowledgedLateOpinions") or []) != listed:
                raise GateError(409, "late_opinions_unacknowledged", "已批准的步骤在批准之后收到了新的审核意见，请先在页面上逐项确认已知悉",
                                {"lateOpinions": listed})
    return check


# ---- a decision against the state the Mac computes
def check_decision(state: dict, decision: dict, *, actor: str | None, recheck: bool = False) -> None:
    """Refuse a decision whose content is not what the shared state says, naming only what differs.

    Called when the decision arrives and again by the driver before it acts (`recheck`). A decision
    that does not come from the events page (no payload.approval.mode == "events") is checked only
    when events exist for this step: then the page that sent it is out of date.

    The second check is about the result only: someone who joined or finished between the two does
    not undo an approval, a different opinion on a sentence does."""
    payload = decision.get("payload") or {}
    approval = payload.get("approval") or {}
    if approval.get("mode") != "events":
        if state["eventCount"]:
            raise GateError(409, "page_outdated", "这一步已有逐步保存的审核记录，请刷新页面后再提交")
        return
    if approval.get("foldVersion") != review_fold.FOLD_VERSION:
        raise GateError(409, "page_outdated", "页面版本旧，请刷新页面后再提交")
    differences = []
    if state.get("kind") == "track":
        _track_differences(state, payload, differences, recheck)
    elif state.get("kind") == "fields":
        _fields_differences(state, decision.get("kind"), payload, differences)
    else:
        _english_differences(state, payload, differences)
    unfinished = [] if recheck else sorted(p["actor"] for p in state["participants"] if not p["done"] and p["actor"] != actor)
    if not recheck and sorted(approval.get("unfinished") or []) != unfinished:
        differences.append({"kind": "participants", "id": "unfinished", "expected": unfinished, "got": sorted(approval.get("unfinished") or [])})
    if differences:
        raise GateError(409, "state_changed", "审核内容在提交前变了，请看标出的几处", {"differences": differences})
    if decision.get("verdict") != "approved":
        return
    blockers = list(state["blockers"])
    policy = state["policy"]
    if unfinished and policy["approveWhileOthersUnfinished"] == "block":
        blockers.append({"code": "others_unfinished", "actors": unfinished})
    elif unfinished and approval.get("approvedWithUnfinished") is not True:
        blockers.append({"code": "unfinished_not_confirmed", "actors": unfinished})
    if state.get("kind") == "fields" and decision.get("kind") == "confirm":
        problems = sorted(field["id"] for field in state["fields"] if field["value"] == "problem")
        if problems:                                       # something marked as a problem is reported, not confirmed as good
            blockers.append({"code": "problem_marked", "fields": problems})
    if blockers:
        raise GateError(409, "state_changed", "还有没定下来的内容，不能批准", {"blockers": blockers})


def _fields_differences(state: dict, kind: str, payload: dict, differences: list) -> None:
    """A decision on a step of answers says the same as the shared answers, field for field. A field
    in dispute has no shared answer: it stops an approval as a blocker, not as a difference."""
    mine, theirs = fields_view(kind, answers=state["answers"]), fields_view(kind, payload=payload)
    for field in state["fields"]:
        name = field["id"]
        if name in mine and mine[name] != theirs.get(name):
            differences.append({"kind": "field", "id": name, "expected": mine[name], "got": theirs.get(name)})
    for name in sorted(set(theirs) - {field["id"] for field in state["fields"]}):
        differences.append({"kind": "field", "id": name, "expected": None, "got": theirs[name]})


def _track_differences(state: dict, payload: dict, differences: list, recheck: bool) -> None:
    """A track decision carries the marked sentences and how the track was heard. More listening after
    the decision was accepted changes nothing; a new or changed problem mark does."""
    got_ids = sorted(str(unit) for unit in payload.get("issueIds") or [])
    if got_ids != sorted(state["issueIds"]):
        differences.append({"kind": "issues", "id": "issueIds", "expected": sorted(state["issueIds"]), "got": got_ids})
    rows = payload.get("rows") or {}
    for unit in state["issueIds"]:
        got = rows.get(unit) or {}
        seen = {"tags": sorted(str(tag) for tag in got.get("tags") or []), "note": str(got.get("note") or "")}
        if unit in got_ids and seen != state["marks"][unit]:
            differences.append({"kind": "issue", "id": unit, "expected": state["marks"][unit], "got": seen})
    listening = payload.get("listening") or {}
    mine = state["listening"]
    if not recheck and (listening.get("mode"), listening.get("basis")) != (mine["mode"], mine["basis"]):
        differences.append({"kind": "listening", "id": "mode", "expected": {"mode": mine["mode"], "basis": mine["basis"]},
                            "got": {"mode": listening.get("mode"), "basis": listening.get("basis")}})


def _english_differences(state: dict, payload: dict, differences: list) -> None:
    edits = payload.get("edits") or {}
    replace = edits.get("replace") or {}
    # A replacement is a sentence: anything else (an empty string, a null) is never applied.
    blank = sorted(unit for unit, value in replace.items() if not isinstance(value, str) or not value.strip())
    for unit in blank:
        differences.append({"kind": "text", "id": unit, "expected": state["edits"]["replace"].get(unit), "got": replace[unit]})
    replace = {unit: value for unit, value in replace.items() if unit not in blank}
    mine, theirs = state["edits"], {"replace": {key: canonical_text(value) for key, value in replace.items()},
                                    "mergeWithPrevious": list(edits.get("mergeWithPrevious") or []), "drop": list(edits.get("drop") or [])}
    expected = {key: canonical_text(value) for key, value in mine["replace"].items() if key not in blank}
    for unit in sorted(set(expected) | set(theirs["replace"])):
        if expected.get(unit) != theirs["replace"].get(unit):
            differences.append({"kind": "text", "id": unit, "expected": mine["replace"].get(unit), "got": (edits.get("replace") or {}).get(unit)})
    for name, kind in (("mergeWithPrevious", "join"), ("drop", "remove")):
        for unit in sorted(set(mine[name]) ^ set(theirs[name])):
            differences.append({"kind": kind, "id": unit, "expected": unit in mine[name], "got": unit in theirs[name]})
    answers = (payload.get("scripture") or {}).get("spans") or {}
    for span in sorted(set(state["scripture"]) | set(answers)):
        if state["scripture"].get(span) != answers.get(span):
            differences.append({"kind": "answer", "id": span, "expected": state["scripture"].get(span), "got": answers.get(span)})


def evidence(state: dict, records: list[dict], *, gate: dict, decision_record: dict, roster_sha: str | None) -> dict:
    """What an approval rested on, per object: the result, who stands behind it, which events.

    This is evidence for a receipt, not a receipt: it has no humanApproval. Reviewers appear by
    their roster id only; sign-in addresses stay in the private event log."""
    decision = decision_record["decision"]
    sources = {}
    for record in records:
        if record.get("actor"):
            sources.setdefault(record["actor"], set()).add((record.get("viewer") or {}).get("source") or "unknown")
    if state.get("kind") == "track":
        listening = state["listening"]
        note = ("sentences nobody marked passed by default and are counted as such, not as reviewed; "
                + ("the whole track at 1x is the listening of %d reviewers put together: no single reviewer heard the whole track"
                   % len(listening["reviewers"]) if listening["scope"] == "combined"
                   else "the whole track was heard at 1x by one reviewer" if listening["scope"] == "single"
                   else "the whole track is a reviewer's own statement, not something a page measured" if listening["basis"] == "declared"
                   else "the track was not heard in full"))
        return {"schemaVersion": EVIDENCE_SCHEMA, "production": gate["production"], "gateId": gate["gateId"], "kind": gate["kind"],
                "locale": gate.get("locale"), "revision": decision["revision"], "bindings": decision["bindings"],
                "decisionId": decision_record["decisionId"], "verdict": decision["verdict"], "foldVersion": review_fold.FOLD_VERSION,
                "policy": state["policy"], "eventSetSha256": sha256_json(sorted(record["contentSha256"] for record in records)),
                "eventCount": len(records), "rosterSha256": roster_sha, "counts": state["counts"], "note": note,
                "reviewers": [{"actor": actor, "identitySources": sorted(found)} for actor, found in sorted(sources.items())],
                "participants": state["participants"], "listening": listening,
                "rows": [{"id": row["id"], "key": row["key"], "dubKey": row["dubKey"], "heardBy": row["heardBy"], "heardAt1x": row["heardAt1x"],
                          "issue": row["issue"], "issues": row["issues"]}
                         for row in state["rows"] if row["issues"] or row["required"]],
                "issueIds": state["issueIds"], "marks": state["marks"]}
    if state.get("kind") == "fields":
        by_id = {record["event"]["eventId"]: record for record in records}
        said = lambda stance: {"actor": stance["actor"], "value": json.loads(stance["result"]), "eventId": stance["eventId"],
                               **{name: found for name, found in (("note", by_id[stance["eventId"]]["event"].get("note")),
                                                                  ("device", (by_id[stance["eventId"]]["event"].get("seen") or {}).get("device"))) if found}}
        return {"schemaVersion": EVIDENCE_SCHEMA, "production": gate["production"], "gateId": gate["gateId"], "kind": gate["kind"],
                "revision": decision["revision"], "bindings": decision["bindings"], "decisionId": decision_record["decisionId"],
                "verdict": decision["verdict"], "foldVersion": review_fold.FOLD_VERSION, "policy": state["policy"],
                "eventSetSha256": sha256_json(sorted(record["contentSha256"] for record in records)), "eventCount": len(records),
                "rosterSha256": roster_sha, "counts": state["counts"],
                "note": "a field nobody answered took the value the page offered and is counted as such, not as answered by a reviewer",
                "reviewers": [{"actor": actor, "identitySources": sorted(found)} for actor, found in sorted(sources.items())],
                "participants": state["participants"],
                "fields": [{"id": field["id"], "key": field["key"], "status": field["answer"]["status"], "value": field["value"],
                            "by": field["answer"]["by"], "resolvedBy": field["answer"]["resolvedBy"], "changed": field["changed"],
                            "answers": [said(stance) for stance in field["answer"]["stances"]]} for field in state["fields"]],
                "answers": state["answers"]}
    return {"schemaVersion": EVIDENCE_SCHEMA, "production": gate["production"], "gateId": gate["gateId"], "kind": gate["kind"],
            "revision": decision["revision"], "bindings": decision["bindings"], "decisionId": decision_record["decisionId"],
            "verdict": decision["verdict"], "foldVersion": review_fold.FOLD_VERSION, "policy": state["policy"],
            "eventSetSha256": sha256_json(sorted(record["contentSha256"] for record in records)), "eventCount": len(records),
            "rosterSha256": roster_sha, "counts": state["counts"],
            "note": ("endorsement counts are a process constraint reported by the reviewers themselves; "
                     "sentences nobody acted on passed by default and are counted as such, not as reviewed"),
            "reviewers": [{"actor": actor, "identitySources": sorted(found)} for actor, found in sorted(sources.items())],
            "participants": state["participants"],
            "rows": [{"id": row["id"], "key": row["key"], "text": {name: row["text"].get(name) for name in ("status", "result", "endorsers", "resolvedBy")},
                      "textEvents": sorted(stance["eventId"] for stance in row["text"]["stances"]),
                      "cut": {name: row["cut"].get(name) for name in ("status", "result", "by")},
                      **({"lineage": row["lineage"]} if row.get("lineage") else {})}
                     for row in state["rows"] if row["text"]["status"] != "untouched" or row["cut"]["status"] != "untouched" or row.get("lineage")],
            "spans": [{"spanId": span["spanId"], "key": span["key"], **{name: span["answer"].get(name) for name in ("status", "value", "by")}}
                      for span in state["spans"]],
            "edits": state["edits"], "scripture": state["scripture"]}
