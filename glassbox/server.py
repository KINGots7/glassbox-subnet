"""Stdlib HTTP server exposing GET /round, POST /commit, POST /reveal."""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .protocol import MAX_BODY_BYTES, RoundManager


class _GlassBoxHandler(BaseHTTPRequestHandler):
    server_version = "GlassBox/0.3"

    def log_message(self, fmt, *args):  # keep test/sim output clean
        return

    @property
    def manager(self) -> RoundManager:
        return self.server.manager  # type: ignore[attr-defined]

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json(
                200,
                {"ok": True, "validator_hotkey": self.manager.validator_hotkey},
            )
            return
        if path == "/round":
            public = self.manager.public_round()
            if public is None:
                self._send_json(404, {"ok": False, "error": "no active round"})
            else:
                self._send_json(200, public)
            return
        if path == "/rounds":
            self._send_json(200, self.manager.list_rounds())
            return
        if path == "/round/audit" or re.fullmatch(r"/round/[^/]+/audit", path):
            round_id = None
            if path != "/round/audit":
                round_id = path.split("/")[2]
            code, payload = self.manager.audit_bundle(round_id)
            self._send_json(code, payload)
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/commit", "/reveal"):
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "request body too large"})
            return
        body = self.rfile.read(length) if length > 0 else b""
        if path == "/commit":
            code, payload = self.manager.handle_commit(self.headers, body)
        else:
            code, payload = self.manager.handle_reveal(self.headers, body)
        self._send_json(code, payload)


class RoundServer:
    """Start/stop the HTTP server for a :class:`RoundManager` in a thread."""

    def __init__(self, manager: RoundManager, host: str = "127.0.0.1", port: int = 0):
        self.manager = manager
        self.host = host
        self.requested_port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int | None = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError("server is not running")
        return f"http://{self.host}:{self.port}"

    def start(self) -> "RoundServer":
        httpd = ThreadingHTTPServer((self.host, self.requested_port), _GlassBoxHandler)
        httpd.daemon_threads = True
        httpd.manager = self.manager  # type: ignore[attr-defined]
        self._httpd = httpd
        self.port = httpd.server_address[1]
        self._thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> "RoundServer":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
