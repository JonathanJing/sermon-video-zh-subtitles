#!/usr/bin/env python3
"""Serve a rendered focus run directory to the LAN and collect listening answers.

    python3 serve_review.py --run-dir <dir> [--port 8765]

Serves the directory (listen.html + arm WAVs) on 0.0.0.0 and accepts
POST /api/answers with one JSON object per submitted judgement. Answers are
appended to answers.jsonl next to the audio, tagged with the client address so
two listeners on two phones stay distinguishable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import threading
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCK = threading.Lock()
RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")


def lan_addresses() -> list[str]:
    addresses: list[str] = []
    try:
        output = subprocess.run(
            ["ifconfig"], capture_output=True, text=True, check=False
        ).stdout
    except Exception:  # noqa: BLE001 - fall back to the UDP probe below
        output = ""
    for line in output.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == "inet" and not parts[1].startswith("127."):
            addresses.append(parts[1])
    if not addresses:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.168.1.1", 80))
            addresses.append(probe.getsockname()[0])
        except Exception:  # noqa: BLE001
            pass
        finally:
            probe.close()
    return addresses


def make_handler(root: Path, answers_path: Path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def end_headers(self) -> None:
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, fmt: str, *args) -> None:  # quieter, still useful
            print("[%s] %s" % (self.address_string(), fmt % args), flush=True)

        def do_POST(self) -> None:  # noqa: N802 - stdlib naming
            if self.path.rstrip("/") != "/api/answers":
                self.send_error(404, "unknown endpoint")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 64 * 1024:
                self.send_error(400, "bad body")
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                self.send_error(400, "invalid json")
                return
            payload.setdefault("device", "unknown")
            payload["clientAddress"] = self.client_address[0]
            payload["receivedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            with LOCK:
                with answers_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            body = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _maybe_range(self) -> bool:
            """Serve byte ranges so Safari and iOS will play media from this server."""
            header = self.headers.get("Range")
            if not header:
                return False
            path = self.translate_path(self.path)
            if not path or not os.path.isfile(path):
                return False
            match = RANGE_PATTERN.match(header.strip())
            if not match:
                return False
            size = os.path.getsize(path)
            start = int(match.group(1)) if match.group(1) else 0
            end = int(match.group(2)) if match.group(2) else size - 1
            if start >= size:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return True
            end = min(end, size - 1)
            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("Content-Length", str(length))
            self.end_headers()
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            return True

        def do_GET(self) -> None:  # noqa: N802 - stdlib naming
            if self._maybe_range():
                return
            if self.path.rstrip("/") == "/api/answers/summary":
                count = 0
                if answers_path.is_file():
                    count = sum(1 for line in answers_path.read_text(encoding="utf-8").splitlines() if line.strip())
                body = json.dumps({"answers": count}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args(argv)

    run_dir = args.run_dir.resolve()
    if not (run_dir / "listen.html").is_file():
        raise SystemExit("listen.html missing; run build_listen_page.py first: %s" % run_dir)

    answers = run_dir / "answers.jsonl"
    server = ThreadingHTTPServer((args.host, args.port), make_handler(run_dir, answers))
    port = server.server_address[1]
    print("serving %s" % run_dir, flush=True)
    print("answers -> %s" % answers, flush=True)
    print("local:  http://127.0.0.1:%d/listen.html" % port, flush=True)
    for address in lan_addresses():
        print("LAN:    http://%s:%d/listen.html" % (address, port), flush=True)
    print("Ctrl-C to stop", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
