"""A connection that drops mid-response must not stop a polling miner."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from glassbox.miner import MinerRunner
from glassbox.protocol import http_get_json


class _Signer:
    ss58_address = "5Test"


@pytest.fixture
def flaky_validator():
    """Cuts the first /round response short, then answers normally."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            now = time.time()
            body = json.dumps({"round_id": 7, "now": now, "commit_deadline": now + 300}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:10] if len(calls) == 1 else body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", calls
    server.shutdown()
    server.server_close()


def test_get_reports_dropped_connection_as_status_zero(flaky_validator):
    url, _ = flaky_validator
    status, payload = http_get_json(url, "/round")
    assert status == 0
    assert "IncompleteRead" in payload["error"]


def test_fetch_round_retries_after_dropped_connection(flaky_validator):
    url, calls = flaky_validator
    runner = MinerRunner(url, _Signer(), solver=None, poll_timeout=10.0)
    assert runner.fetch_round(min_time_left=120.0, poll_interval=0.01)["round_id"] == 7
    assert len(calls) == 2
