"""The hosted review site for tests: the real function core and pages on a node process with the
database in memory (tests/support/hosted_review_site.mjs), and the client the Mac's sync uses to
reach it. `HttpCloud` has the methods of review_cloud_sync.FirebaseCloud; a hosted reviewer's page is
`HostedPage`, which talks to the site's own routes with a signed session. No names here are real
reviewers."""
from __future__ import annotations

import base64
import datetime as dt
import http.client
import itertools
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
_counter = itertools.count(1)


def node_missing() -> bool:
    return shutil.which("node") is None


def _plain(value):
    if isinstance(value, dt.datetime):
        return value.isoformat()
    raise TypeError(type(value))


class Site:
    def __init__(self):
        self.process = subprocess.Popen(["node", str(ROOT / "tests" / "support" / "hosted_review_site.mjs")], cwd=ROOT,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.port = json.loads(self.process.stdout.readline())["port"]
        self.base = f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()

    def request(self, method: str, path: str, body=None, *, cookie: str | None = None, origin: str | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {"Origin": origin or self.base}
        if cookie:
            headers["Cookie"] = cookie
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, default=_plain).encode("utf-8")
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, (json.loads(raw) if raw else None)

    def admin(self, call: str, **args):
        status, reply = self.request("POST", f"/admin/{call}", args)
        assert status == 200, reply
        return reply

    def session(self, email: str, name: str) -> str:
        return self.admin("session", email=email, name=name)["cookie"]

    def dump(self) -> dict:
        return self.admin("dump")


class HttpCloud:
    """What review_cloud_sync.Sync needs from the cloud, against the test site."""
    EVENT_QUERY_LIMIT = 300

    def __init__(self, site: Site):
        self.site = site
        self.fail_next_commit = False                       # a test's stand-in for a network failure mid-push
        self.commits = 0

    def put_production(self, production, fields):
        self.site.admin("put_production", production=production, fields=fields)

    def put_gate(self, key, fields):
        self.site.admin("put_gate", key=key, fields=fields)

    def put_object(self, name, source, content_type):
        data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
        self.site.admin("put_object", name=name, base64=base64.b64encode(data).decode("ascii"), contentType=content_type)

    def put_receipt(self, key, fields):
        self.site.admin("put_receipt", key=key, fields=fields)

    def queued_decisions(self):
        return [tuple(item) for item in self.site.admin("queued_decisions")]

    def mark_decision(self, cloud_id, state, *, at, local_decision_id=None, refusal=None):
        self.site.admin("mark_decision", id=cloud_id, fields={"state": state, "handledAt": at, "localDecisionId": local_decision_id, "refusal": refusal})

    def queued_events(self):
        return [tuple(item) for item in self.site.admin("queued_events", limit=self.EVENT_QUERY_LIMIT)]

    def mark_event(self, cloud_id, state, *, at, refusal=None):
        self.site.admin("mark_event", id=cloud_id, fields={"state": state, "queue": None, "handledAt": at, "refusal": refusal})

    def put_events(self, docs):
        if self.fail_next_commit:
            self.fail_next_commit = False
            raise OSError("the network went away")
        self.commits += 1
        self.site.admin("put_events", docs=[[doc_id, fields] for doc_id, fields in docs])


class HostedPage:
    """A reviewer on the hosted site: signed in with Google, sends events and reads everyone's."""

    def __init__(self, site: Site, production: str, gate_id: str, name: str):
        self.site, self.production, self.gate_id = site, production, gate_id
        self.cookie = site.session(f"{name}@example.com", name.title())
        self.device = f"web-{name}"
        self.query = f"production={production}&gate={gate_id}"
        self.cursor = "0"
        self.known: dict[str, dict] = {}
        self.load()

    def load(self) -> dict:
        status, self.gate = self.site.request("GET", f"/api/gate?{self.query}", cookie=self.cookie)
        assert status == 200, self.gate
        return self.gate

    def row(self, row_id: str) -> dict:
        return next(row for row in self.gate["data"]["rows"] if row["id"] == row_id)

    def event(self, kind: str, key: str, act: str, **fields) -> dict:
        return {"schemaVersion": "sermon-review-event-v1", "eventId": f"ev-{self.device}-{next(_counter):08d}", "production": self.production,
                "gateId": self.gate_id, "subject": {"type": kind, "key": key}, "act": act,
                "client": {"device": self.device, "at": "2026-12-06T05:00:00Z"}, "seen": {"revision": self.gate["revision"]}, **fields}

    def post(self, events: list[dict]):
        return self.site.request("POST", "/api/events", {"production": self.production, "gate": self.gate_id, "events": events}, cookie=self.cookie)

    def send(self, kind: str, key: str, act: str, **fields) -> str:
        event = self.event(kind, key, act, **fields)
        status, reply = self.post([event])
        assert status == 200 and reply["stored"] == [event["eventId"]] and not reply["refused"], reply
        self.last = reply
        return event["eventId"]

    def propose(self, row_id: str, text: str, **fields) -> str:
        return self.send("text", self.row(row_id)["textKey"], "propose", text=text, **fields)

    def accept(self, row_id: str, target: str = "base", **fields) -> str:
        return self.send("text", self.row(row_id)["textKey"], "accept", target=target, **fields)

    def done(self) -> str:
        return self.send("gate", "gate", "declare", declare="done")

    def listen(self, start: float, end: float, *, rate: float = 1, step: float = 10) -> list[str]:
        """Play a track from `start` to `end`: one event per stretch, as the track page reports them."""
        sent, at = [], start
        while at < end:
            upto = min(end, at + step * rate)
            sent.append(self.send("audio", self.gate["data"]["track"]["key"], "listen", listen={"from": at, "to": upto, "rate": rate, "basis": "timeupdate"}))
            at = upto
        return sent

    def issue(self, row_id: str, note: str = "", *tags: str) -> str:
        row = self.row(row_id)
        return self.send("text", row["textKey"], "issue", value={"tags": list(tags), "note": note, "dubKey": row["dubKey"]})

    def pull(self) -> dict:
        """Read like apps/review-web/events.mjs does: the Mac's records by order, provisional copies until then."""
        while True:
            status, reply = self.site.request("GET", f"/api/events?{self.query}&cursor={self.cursor}", cookie=self.cookie)
            assert status == 200, reply
            waiting = set()
            for record in reply["events"]:
                event_id, held = record["event"]["eventId"], self.known.get(record["event"]["eventId"])
                if record.get("provisional"):
                    waiting.add(event_id)
                    if held is None:
                        self.known[event_id] = record
                elif held is None or held.get("provisional") or (record.get("contentSha256") or "") < (held.get("contentSha256") or ""):
                    self.known[event_id] = record
            for event_id in [key for key, record in self.known.items() if record.get("provisional") and key not in waiting]:
                del self.known[event_id]
            self.cursor = reply["cursor"]
            self.last_pull = reply
            if not reply.get("more"):
                return reply

    def records(self) -> list[dict]:
        self.pull()
        return list(self.known.values())

    def decide(self, decision: dict):
        return self.site.request("POST", "/api/decisions", decision, cookie=self.cookie)


def decision_from(gate: dict, state: dict, *, key: str, verdict: str = "approved", confirm_unfinished: bool = False,
                  checks=("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries", "window")) -> dict:
    """The decision apps/review-web/english.mjs builds from the state its page computed."""
    me = (gate.get("events") or {}).get("viewer") or {}
    unfinished = sorted(p["actor"] for p in state["participants"] if not p["done"] and p["actor"] != me.get("actor"))
    if gate["kind"] == "track":                               # as apps/review-web/track.mjs builds it
        content = {"locale": gate["locale"], "rows": state["marks"], "issueIds": state["issueIds"], "listening": state["listening"]}
        checks = ("translation", "voice", "sync")
    else:
        content = {"edits": state["edits"], "scripture": {"spans": state["scripture"]}}
    payload = {**content,
               "approval": {"mode": "events", "foldVersion": state.get("foldVersion", gate["events"]["foldVersion"]), "unfinished": unfinished,
                            "approvedWithUnfinished": bool(confirm_unfinished and unfinished), "counts": state["counts"]}}
    return {"schemaVersion": "sermon-review-decision-v1", "gateId": gate["gateId"], "kind": gate["kind"], "production": gate["production"],
            "locale": gate["locale"], "revision": gate["revision"], "bindings": gate["bindings"], "verdict": verdict,
            "checks": {name: verdict == "approved" for name in checks}, "payload": payload, "note": "",
            "idempotencyKey": key, "client": {"submittedAt": "2026-12-06T05:30:00Z", "userAgent": "test", "viewer": gate.get("viewer")}}
