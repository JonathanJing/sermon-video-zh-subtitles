"""What a reviewer's page does, for tests that walk the Saturday flow with several reviewers.

A `Page` sends review events through the same function the local service calls
(`review_events.EventStore.accept`), reads the shared state the Mac computes, and builds its decision
from that state the way `apps/review-web/english.mjs` does. No names here are real reviewers.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_events  # noqa: E402
import review_fold  # noqa: E402

TRACK_CHECKS = ("translation", "voice", "sync")
KICKOFF_CHECKS = ("speaker", "workload", "frozen")
CONFIRM_CHECKS = ("thisDevice",)
ENGLISH_CHECKS = ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries", "window")
_counter = itertools.count(1)


def viewer(name: str, source: str = "tailscale") -> dict:
    return {"login": f"{name}@example.com" if source != "local" else f"local:{name}", "name": name.title(), "source": source}


class Page:
    def __init__(self, store, production: str, gate_id: str, who: dict, device: str | None = None):
        self.store, self.production, self.gate_id, self.viewer = store, production, gate_id, who
        self.events = review_events.EventStore(store)
        self.device = device or "device-" + "".join(c if c.isalnum() else "-" for c in who["login"].split("@")[0])
        self.mine: dict[tuple, list[str]] = {}                 # (subject key, dimension) -> my live event ids
        self.declared: str | None = None
        self.load()

    # ---- what the page loaded
    def load(self) -> dict:
        self.gate = self.store.descriptor(self.production, self.gate_id, self.viewer,
                                          events=self.events.describe(self.production, self.gate_id, self.viewer))
        return self.gate

    def row(self, row_id: str) -> dict:
        return next(row for row in self.gate["data"]["rows"] if row["id"] == row_id)

    def span(self, span_id: str) -> dict:
        return next(span for span in self.gate["data"]["scripture"]["spans"] if span["spanId"] == span_id)

    def state(self) -> dict:
        return self.events.state(self.production, self.gate_id)

    def row_state(self, row_id: str) -> dict:
        return next(row for row in self.state()["rows"] if row["id"] == row_id)

    # ---- one action
    def send(self, kind: str, key: str, act: str, slot_name: str | None = None, *, replace: bool = True, **fields) -> str:
        if act != "declare" and kind != "gate" and self.declared:      # acting again takes "I am done" back first
            self._post("gate", "gate", "retract", replaces=[self.declared])
            self.declared = None
        slot = (key, slot_name or act)
        replaces = fields.pop("replaces", None)
        if replaces is None:
            replaces = list(self.mine.get(slot, [])) if replace else []
        event_id = self._post(kind, key, act, replaces=replaces, **fields)
        self.mine[slot] = [] if act == "retract" else [event_id]
        return event_id

    def _post(self, kind: str, key: str, act: str, **fields) -> str:
        event_id = f"ev-{self.device}-{next(_counter):08d}"
        event = {"schemaVersion": review_events.EVENT_SCHEMA, "eventId": event_id, "production": self.production, "gateId": self.gate_id,
                 "subject": {"type": kind, "key": key}, "act": act, "client": {"device": self.device, "at": "2026-12-06T05:00:00Z"},
                 "seen": {"revision": self.gate["revision"]}, **fields}
        result = self.events.accept(self.production, self.gate_id, [event], self.viewer)
        assert result["stored"] == [event_id] and not result["refused"], result
        self.last = result
        return event_id

    def propose(self, row_id: str, text: str) -> str:
        return self.send("text", self.row(row_id)["textKey"], "propose", "text", text=text)

    def accept(self, row_id: str, target: str = "base") -> str:
        return self.send("text", self.row(row_id)["textKey"], "accept", "text", target=target)

    def flag(self, row_id: str, note: str = "") -> str:
        return self.send("text", self.row(row_id)["textKey"], "flag", "text", note=note)

    def remove(self, row_id: str) -> str:
        return self.send("text", self.row(row_id)["textKey"], "remove", "cut")

    def join(self, row_id: str) -> str:
        return self.send("text", self.row(row_id)["textKey"], "join", "cut")

    def answer(self, span_id: str, value: str) -> str:
        return self.send("span", self.span(span_id)["key"], "answer", "answer", value=value)

    def resolve(self, row_id: str, target: str, covers: list[str], dimension: str = "text") -> str:
        return self.send("text", self.row(row_id)["textKey"], "resolve", f"resolve-{dimension}", dimension=dimension,
                         result={"target": target}, covers=covers)

    def done(self) -> str:
        self.declared = self._post("gate", "gate", "declare", declare="done")
        return self.declared

    # ---- a step made of a few answers (kickoff, the check after publishing)
    def field(self, field_id: str) -> dict:
        return next(field for field in self.gate["data"]["fields"] if field["id"] == field_id)

    def field_state(self, field_id: str) -> dict:
        return next(field for field in self.state()["fields"] if field["id"] == field_id)

    def choose(self, field_id: str, value, note: str | None = None, device: dict | None = None) -> str:
        extra = {**({"note": note} if note else {})}
        event_id = self.send("field", self.field(field_id)["key"], "answer", "answer", value=value, **extra,
                             **({"seen": {"revision": self.gate["revision"], "device": device}} if device else {}))
        return event_id

    def take_back(self, field_id: str) -> str:
        key = self.field(field_id)["key"]
        return self.send("field", key, "retract", "answer", replaces=list(self.mine[(key, "answer")]))

    def settle(self, field_id: str, value, covers: list[str]) -> str:
        return self.send("field", self.field(field_id)["key"], "resolve", "resolve-answer", dimension="answer", result={"value": value}, covers=covers)

    # ---- a track step: listening is reported in stretches, a problem is marked on a sentence
    def listen(self, start: float, end: float, *, rate: float = 1, basis: str = "timeupdate", track_key: str | None = None, step: float = 10) -> list[str]:
        """Play the track from `start` to `end`: the page reports every ten seconds, at a pause and at the end."""
        key, sent, at = track_key or self.gate["data"]["track"]["key"], [], start
        while at < end:
            upto = min(end, at + step * rate)
            sent.append(self._post("audio", key, "listen", listen={"from": at, "to": upto, "rate": rate, "basis": basis}))
            at = upto
        return sent

    def listen_clip(self, row_id: str) -> str:
        row = self.row(row_id)
        return self._post("audio", row["dubKey"], "listen", listen={"from": 0, "to": max(row["dur"], 0.1), "rate": 1, "basis": "clip"})

    def issue(self, row_id: str, note: str = "", *tags: str) -> str:
        row = self.row(row_id)
        return self.send("text", row["textKey"], "issue", "issue", value={"tags": list(tags), "note": note, "dubKey": row["dubKey"]})

    def clear_issue(self, row_id: str) -> str:
        key = self.row(row_id)["textKey"]
        return self.send("text", key, "retract", "issue", replaces=list(self.mine[(key, "issue")]))

    def dismiss(self, row_id: str, covers: list[str]) -> str:
        return self.send("text", self.row(row_id)["textKey"], "resolve", "resolve-issue", dimension="text", result={"issue": "dismiss"}, covers=covers)

    def heard_elsewhere(self) -> str:
        return self._post("gate", "gate", "declare", declare="heard_elsewhere")

    # ---- the decision, built from the shared state like the page builds it
    def decision(self, verdict: str = "approved", *, key: str, confirm_unfinished: bool = False, state: dict | None = None, **payload) -> dict:
        state = state or self.state()
        me = (self.gate.get("events") or {}).get("viewer") or {}
        unfinished = sorted(p["actor"] for p in state["participants"] if not p["done"] and p["actor"] != me.get("actor"))
        track, kind, data = self.gate["kind"] == "track", self.gate["kind"], self.gate["data"]
        if kind == "decisions":                                # the form shows the shared answers; a field in dispute keeps what the page offered
            a = {field["id"]: field["default"] for field in data["fields"]} | state["answers"]
            offered = {field["id"]: field["default"] for field in data["fields"]}
            title_changed = any(a[name] != offered[name] for name in a if name.startswith("title"))
            content = {"decisions": {name: a[name] for name in ("form", "locales", "sync", "publish", "speakerId")},
                       "title": {"basis": "approved_exception" if title_changed else data["title"]["basis"],
                                 "english": data["title"]["english"], "format": a["titleFormat"],
                                 "titles": {locale: a[f"title:{locale}"] for locale in a["locales"]}},
                       "window": a["window"], "passages": a["passages"], "deliverables": a["deliverables"],
                       "changedFromDefaults": sorted({"title" if name.startswith("title") else name for name in a if a[name] != offered[name]})}
        elif kind == "confirm":
            a = {field["id"]: field["default"] for field in data["fields"]} | state["answers"]
            content = {"pageId": data["pageId"], "device": {"userAgent": "test", "viewport": "390x844", "standalone": False, "language": "zh"},
                       "locales": {entry["locale"]: {"items": {item["key"]: a[f"{entry['locale']}:{item['key']}"] for item in data["items"]}, "note": ""}
                                   for entry in data["locales"]}}
        else:
            content = ({"locale": self.gate["locale"], "rows": state["marks"], "issueIds": state["issueIds"], "listening": state["listening"]} if track
                       else {"edits": state["edits"], "scripture": {"spans": state["scripture"]}})
        body = {**content,
                "approval": {"mode": "events", "foldVersion": review_fold.FOLD_VERSION, "unfinished": unfinished,
                             "approvedWithUnfinished": bool(confirm_unfinished and unfinished), "counts": state["counts"]}, **payload}
        return {"schemaVersion": "sermon-review-decision-v1", "gateId": self.gate_id, "kind": self.gate["kind"], "production": self.production,
                "locale": self.gate["locale"], "revision": self.gate["revision"], "bindings": self.gate["bindings"], "verdict": verdict,
                "checks": {name: verdict == "approved" for name in {"track": TRACK_CHECKS, "decisions": KICKOFF_CHECKS, "confirm": CONFIRM_CHECKS}.get(kind, ENGLISH_CHECKS)},
                "payload": body, "note": "" if verdict == "approved" else "see the marked items",
                "idempotencyKey": key, "client": {"submittedAt": "2026-12-06T05:30:00Z", "userAgent": "test", "viewer": self.viewer}}

    def decide(self, verdict: str = "approved", **kwargs) -> dict:
        """Send the decision the way the local service takes it: shape, bindings, then the shared state."""
        return self.store.record_decision(self.decision(verdict, **kwargs), self.viewer,
                                          check=review_events.decision_check(self.store, self.viewer))
