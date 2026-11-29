#!/usr/bin/env python3
"""Mirror this Mac's review steps to the hosted review site, and bring its decisions back.

    python3 tools/ops/review_cloud_sync.py --config <review-cloud.json> once
    python3 tools/ops/review_cloud_sync.py --config <review-cloud.json> watch --interval 15
    python3 tools/ops/review_cloud_sync.py --config <review-cloud.json> agent install|uninstall|print

The Mac stays the authority. Every pass does two things, in this order:

  pull   decisions stored by the hosted site as `queued` go through the same local store as a
         decision posted over Tailscale (review_gates.Store.record_decision: open revision,
         echoed hashes, one per revision). The cloud copy is then marked `recorded` or
         `refused` with the reason, and the driver is started exactly as the local service does.
  push   the overview (progress) and each step of the recent productions are written to the
         review database; the data each page shows and the media it lists are uploaded to the
         private bucket under their SHA-256, never overwritten, never public.

Nothing here writes a receipt or sets humanApproval: the driver still checks the hashes against
the files before it acts. Credentials come from Application Default Credentials on this Mac
(`gcloud auth application-default login`); nothing secret is stored in the config or in Git.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review_gates  # noqa: E402
from review_gates import GateError, Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MEDIA_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "video/mp4", ".png": "image/png"}
STATE_NAME = ".cloud-sync.json"
LABEL = "org.sermonvideo.weekly-auto.cloud-sync"
SUPPORT = Path.home() / "Library" / "Application Support" / "org.sermonvideo.weekly-auto"
HEARTBEAT_SECONDS = 60
RETAIN_DAYS = 60


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def referenced_media(data) -> list[str]:
    """Relative media paths a page's data names (a "|" joins clips played one after another)."""
    found: set[str] = set()

    def walk(value):
        if isinstance(value, dict):
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, str) and len(value) < 512:
            for part in value.split("|"):
                if Path(part).suffix.lower() in MEDIA_TYPES and not part.startswith(("/", "http:", "https:", "data:")):
                    found.add(part)
    walk(data)
    return sorted(found)


class Sync:
    """One Mac, one work root, one cloud. `cloud` is FirebaseCloud in use and a fake in tests."""

    def __init__(self, store: Store, cloud, *, allow_logins: set[str] | None = None, on_decision=None,
                 now=lambda: dt.datetime.now(dt.timezone.utc)):
        self.store, self.cloud = store, cloud
        self.allow_logins = {login.lower() for login in (allow_logins or set())}
        self.on_decision = on_decision
        self.now = now
        self.state_path = store.root / STATE_NAME
        try:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self.state.setdefault("files", {})       # path -> [size, mtime_ns, sha256]
        self.state.setdefault("uploaded", {})    # object name -> true
        self.state.setdefault("pushed", {})      # doc key -> fingerprint
        self.state.setdefault("beats", {})       # production -> last heartbeat epoch seconds

    def save(self) -> None:
        review_gates.write_json(self.state_path, self.state)

    def iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def expires(self) -> dt.datetime:
        return self.now() + dt.timedelta(days=RETAIN_DAYS)

    # ---- pull
    def pull(self) -> list[str]:
        touched: list[str] = []
        for cloud_id, record in self.cloud.queued_decisions():
            reviewer = record.get("reviewer") or {}
            decision = record.get("decision")
            login = str(reviewer.get("login") or "").lower()
            try:
                if reviewer.get("source") != "google" or not login:
                    raise GateError(403, "not_a_reviewer", "云端决定没有带 Google 身份")
                if self.allow_logins and login not in self.allow_logins:
                    raise GateError(403, "not_a_reviewer", "这个身份不能提交决定")
                if not isinstance(decision, dict):
                    raise GateError(400, "invalid_decision", "决定必须是一个 JSON 对象")
                local = self.store.record_decision(decision, {"login": login, "name": reviewer.get("name") or login, "source": "google"})
            except GateError as error:
                self.cloud.mark_decision(cloud_id, "refused", refusal={"code": error.code, "message": error.message}, at=self.iso())
                continue
            self.cloud.mark_decision(cloud_id, "recorded", local_decision_id=local["decisionId"], at=self.iso())
            production = decision["production"]
            if production not in touched:
                touched.append(production)
        for production in touched:
            if self.on_decision:
                self.on_decision(production)
        return touched

    # ---- push
    def file_sha(self, path: Path) -> str:
        info = path.stat()
        cached = self.state["files"].get(str(path))
        if cached and cached[0] == info.st_size and cached[1] == info.st_mtime_ns:
            return cached[2]
        digest = sha256_file(path)
        self.state["files"][str(path)] = [info.st_size, info.st_mtime_ns, digest]
        return digest

    def upload(self, uploads: list[tuple[str, object, str]]) -> None:
        """(object name, bytes or Path, content type); objects are content-addressed, so present means done."""
        todo = [item for item in uploads if not self.state["uploaded"].get(item[0])]
        if not todo:
            return
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for name in pool.map(lambda item: (self.cloud.put_object(*item), item[0])[1], todo):
                self.state["uploaded"][name] = True

    def push_gate(self, production: str, gate_id: str) -> bool:
        descriptor = self.store.descriptor(production, gate_id, {"login": None, "name": None, "source": "local"})
        data = descriptor.pop("data")
        last = descriptor.pop("lastDecision")
        for name in ("viewer", "assetsBase"):
            descriptor.pop(name, None)
        data_bytes = canonical(data)
        data_sha = sha256_bytes(data_bytes)
        uploads: list[tuple[str, object, str]] = [(f"objects/{data_sha}.json", data_bytes, "application/json")]
        assets = {}
        for relative in referenced_media(data):
            try:
                path = self.store.asset(production, gate_id, relative)
            except GateError:
                continue                                   # named in the data but not on disk: the page shows it as missing
            suffix = path.suffix.lower()
            obj = f"objects/{self.file_sha(path)}{suffix}"
            assets[relative] = {"object": obj, "contentType": MEDIA_TYPES[suffix], "sizeBytes": path.stat().st_size}
            uploads.append((obj, path, MEDIA_TYPES[suffix]))
        key = f"{production}~{gate_id}"
        fields = {"production": production, "gateId": gate_id, "state": descriptor["state"], "revision": descriptor["revision"],
                  "gateJson": json.dumps(descriptor, ensure_ascii=False), "lastDecisionJson": json.dumps(last, ensure_ascii=False) if last else None,
                  "dataSha256": data_sha, "assets": assets}
        fingerprint = sha256_bytes(canonical(fields))
        if self.state["pushed"].get(key) == fingerprint:
            return False
        self.upload(uploads)                               # media first: a mirrored gate never names a missing object
        self.cloud.put_gate(key, {**fields, "updatedAt": self.iso(), "expiresAt": self.expires()})
        self.state["pushed"][key] = fingerprint
        return True

    def push(self, production: str, *, force_beat: bool = False) -> dict:
        changed = [gate["gateId"] for gate in self.store.gates(production) if self.push_gate(production, gate["gateId"])]
        index = self.store.index(production)
        fingerprint = sha256_bytes(canonical(index))
        beat_due = time.time() - self.state["beats"].get(production, 0) >= HEARTBEAT_SECONDS
        if force_beat or beat_due or self.state["pushed"].get(production) != fingerprint:
            record_path = self.store.production_dir(production) / "production.json"
            updated = dt.datetime.fromtimestamp(record_path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
            self.cloud.put_production(production, {"indexJson": json.dumps(index, ensure_ascii=False), "syncedAt": self.iso(),
                                                   "updatedAt": updated, "expiresAt": self.expires()})
            self.state["pushed"][production] = fingerprint
            self.state["beats"][production] = time.time()
        return {"production": production, "gatesPushed": changed}

    def recent(self, days: int = 14, limit: int = 3) -> list[str]:
        cutoff = time.time() - days * 86400
        names = [name for name in self.store.productions()
                 if (self.store.production_dir(name) / "production.json").stat().st_mtime >= cutoff]
        return names[:limit]

    def once(self, productions: list[str] | None = None) -> dict:
        touched = self.pull()
        names = productions or self.recent()
        for name in touched:
            if name not in names:
                names.append(name)
        report = {"pulled": touched, "pushed": [self.push(name, force_beat=name in touched) for name in names]}
        self.save()
        return report


class FirebaseCloud:
    """Firestore over REST and Cloud Storage, both with this Mac's Application Default Credentials."""

    def __init__(self, project: str, database: str, bucket: str):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        from google.cloud import storage

        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.http = AuthorizedSession(credentials)
        self.base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/{database}/documents"
        self.bucket = storage.Client(project=project, credentials=credentials).bucket(bucket)

    # Firestore REST values
    @classmethod
    def encode(cls, value):
        if value is None:
            return {"nullValue": None}
        if isinstance(value, bool):
            return {"booleanValue": value}
        if isinstance(value, int):
            return {"integerValue": str(value)}
        if isinstance(value, float):
            return {"doubleValue": value}
        if isinstance(value, dt.datetime):
            return {"timestampValue": value.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")}
        if isinstance(value, str):
            return {"stringValue": value}
        if isinstance(value, dict):
            return {"mapValue": {"fields": {key: cls.encode(item) for key, item in value.items()}}}
        if isinstance(value, (list, tuple)):
            return {"arrayValue": {"values": [cls.encode(item) for item in value]}}
        raise TypeError(type(value))

    @classmethod
    def decode(cls, value: dict):
        kind, inner = next(iter(value.items()))
        if kind == "mapValue":
            return {key: cls.decode(item) for key, item in (inner.get("fields") or {}).items()}
        if kind == "arrayValue":
            return [cls.decode(item) for item in inner.get("values") or []]
        if kind == "integerValue":
            return int(inner)
        return inner                                      # strings, booleans, doubles, null and timestamps as text

    def _patch(self, path: str, fields: dict, *, must_exist: bool = False) -> None:
        params = [("updateMask.fieldPaths", name) for name in fields]
        if must_exist:
            params.append(("currentDocument.exists", "true"))
        response = self.http.patch(f"{self.base}/{path}", params=params, timeout=30,
                                   json={"fields": {name: self.encode(value) for name, value in fields.items()}})
        response.raise_for_status()

    def put_production(self, production: str, fields: dict) -> None:
        self._patch(f"reviewProductions/{production}", fields)

    def put_gate(self, key: str, fields: dict) -> None:
        self._patch(f"reviewGates/{key}", fields)

    def queued_decisions(self):
        query = {"structuredQuery": {"from": [{"collectionId": "reviewDecisions"}], "limit": 50,
                                     "where": {"fieldFilter": {"field": {"fieldPath": "state"}, "op": "EQUAL", "value": {"stringValue": "queued"}}}}}
        response = self.http.post(f"{self.base}:runQuery", json=query, timeout=30)
        response.raise_for_status()
        rows = [row["document"] for row in response.json() if "document" in row]
        rows.sort(key=lambda doc: doc.get("createTime", ""))
        return [(doc["name"].rsplit("/", 1)[1], self.decode({"mapValue": {"fields": doc.get("fields", {})}})) for doc in rows]

    def mark_decision(self, cloud_id: str, state: str, *, at: str, local_decision_id: str | None = None, refusal: dict | None = None) -> None:
        fields = {"state": state, "handledAt": at}
        if local_decision_id:
            fields["localDecisionId"] = local_decision_id
        if refusal:
            fields["refusal"] = refusal
        self._patch(f"reviewDecisions/{cloud_id}", fields, must_exist=True)

    def put_object(self, name: str, source, content_type: str) -> None:
        from google.api_core.exceptions import PreconditionFailed

        blob = self.bucket.blob(name)
        try:                                              # if_generation_match=0: create only, never overwrite
            if isinstance(source, (bytes, bytearray)):
                blob.upload_from_string(bytes(source), content_type=content_type, if_generation_match=0)
            else:
                blob.upload_from_filename(str(source), content_type=content_type, if_generation_match=0)
        except PreconditionFailed:
            pass                                          # already there: same name means same bytes


def load_config(path: Path) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    for name in ("projectId", "databaseId", "bucket"):
        if not isinstance(config.get(name), str) or not config[name]:
            raise SystemExit(f"{path}: {name} is required")
    if config["databaseId"] == "(default)":
        raise SystemExit("use the named review database, never the default one")
    return config


def make_sync(args, config: dict) -> Sync:
    import review_gate_server

    store = Store(args.work_root)
    cloud = FirebaseCloud(config["projectId"], config["databaseId"], config["bucket"])
    apply = None if args.no_apply else review_gate_server.spawn_apply(args.work_root)
    return Sync(store, cloud, allow_logins=set(config.get("reviewers") or []), on_decision=apply)


def agent_plist(args, python: str) -> dict:
    return {"Label": LABEL, "RunAtLoad": True, "KeepAlive": True, "WorkingDirectory": str(ROOT),
            "ProgramArguments": [python, str(Path(__file__).resolve()), "--work-root", str(Path(args.work_root).resolve()),
                                 "--config", str(Path(args.config).resolve()), "watch", "--interval", "15"],
            "StandardOutPath": str(SUPPORT / "cloud-sync.log"), "StandardErrorPath": str(SUPPORT / "cloud-sync.log")}


def cmd_agent(args, config: dict) -> int:
    plist = agent_plist(args, args.python or sys.executable)
    domain, path = f"gui/{os.getuid()}", Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    launch = lambda *a: subprocess.run(["/bin/launchctl", *a], capture_output=True, text=True, check=False)
    if args.action == "print":
        print(json.dumps(plist, ensure_ascii=False, indent=1))
    elif args.action == "install":
        SUPPORT.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(plist))
        launch("bootout", f"{domain}/{LABEL}")
        time.sleep(1)
        result = launch("bootstrap", domain, str(path))
        if result.returncode != 0:
            print(result.stderr.strip(), file=sys.stderr)
            return 1
        # Notices link to the hosted pages from now on (weekly_auto.py reads cloudReviewBaseUrl first).
        local_path = SUPPORT / "local.json"
        local = json.loads(local_path.read_text(encoding="utf-8")) if local_path.is_file() else {}
        if config.get("origin"):
            local["cloudReviewBaseUrl"] = config["origin"].rstrip("/")
            review_gates.write_json(local_path, local)
        print(json.dumps({"installed": LABEL, "reviewUrl": local.get("cloudReviewBaseUrl"), "log": str(SUPPORT / "cloud-sync.log")}, ensure_ascii=False))
    elif args.action == "uninstall":
        launch("bootout", f"{domain}/{LABEL}")
        path.unlink(missing_ok=True)
        local_path = SUPPORT / "local.json"
        if local_path.is_file():
            local = json.loads(local_path.read_text(encoding="utf-8"))
            if local.pop("cloudReviewBaseUrl", None):
                review_gates.write_json(local_path, local)
        print(json.dumps({"removed": LABEL}))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work-root", type=Path, default=ROOT, help="the checkout whose artifacts/ holds the productions")
    parser.add_argument("--config", type=Path, required=True, help="projectId, databaseId, bucket, origin, reviewers (see infra/firebase/review)")
    parser.add_argument("--no-apply", action="store_true", help="record decisions but do not start the driver")
    commands = parser.add_subparsers(dest="command", required=True)
    once = commands.add_parser("once", help="one pull and push")
    once.add_argument("--production", action="append", help="only these productions (default: the 3 most recent within 14 days)")
    watch = commands.add_parser("watch", help="pull and push forever")
    watch.add_argument("--interval", type=float, default=15)
    agent = commands.add_parser("agent", help="install the LaunchAgent that runs `watch`")
    agent.add_argument("action", choices=("install", "uninstall", "print"))
    agent.add_argument("--python", help="interpreter for the agent (default: this one)")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.command == "agent":
        return cmd_agent(args, config)
    sync = make_sync(args, config)
    if args.command == "once":
        print(json.dumps(sync.once(args.production), ensure_ascii=False))
        return 0
    while True:                                           # a failed pass is logged and retried; it never exits the agent
        try:
            report = sync.once()
            if report["pulled"] or any(item["gatesPushed"] for item in report["pushed"]):
                print(json.dumps({"at": sync.iso(), **report}, ensure_ascii=False), flush=True)
        except Exception as error:                        # noqa: BLE001 - network or credential trouble; say which, not the body
            print(json.dumps({"at": sync.iso(), "error": type(error).__name__}), flush=True)
        time.sleep(max(5.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
