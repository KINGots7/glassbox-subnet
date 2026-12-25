"""v0.7.2: import ban and miners that wait for a fresh round."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from glassbox.miner import MinerRunner
from validator import compiler
from validator.anti_cheat import has_import, scan_source

CLEAN = 'pragma solidity 0.8.20;\ncontract C { string public name = "x"; }\n'


@pytest.mark.parametrize(
    "line",
    [
        'import "/home/glassbox/wallets/validator/hotkeys/default";',
        "import '../../secret';",
        'import {A} from "x.sol";',
        'import * as A from "x.sol";',
        'import/**/"x.sol";',
        'string constant S = "/*"; import "x.sol"; string constant T = "*/";',
        '// note\u2028import "x.sol";',
        '// note\rimport "x.sol";',
        "string constant S = 'a\\'b'; import \"x.sol\";",
    ],
)
def test_imports_are_rejected(line):
    source = line + "\n" + CLEAN
    assert has_import(source)
    result = scan_source(source)
    assert not result.passed and "import statement" in result.violations


@pytest.mark.parametrize(
    "line",
    [
        "// import is not used here",
        '/* import "x.sol"; */',
        'string constant S = "import this";',
        "uint256 constant important = 1;",
        'string constant S = "// not a comment"; uint256 constant importance = 2;',
    ],
)
def test_the_word_import_elsewhere_is_allowed(line):
    assert not has_import(CLEAN + line + "\n")


def test_compiler_refuses_imports_before_running_forge(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("forge must not run")

    monkeypatch.setattr(compiler.subprocess, "run", fail)
    result = compiler.compile_source('import "/etc/passwd";\n' + CLEAN)
    assert not result.ok and "import" in result.error


class _Signer:
    ss58_address = "5Test"


def _serve(rounds):
    """Serve each payload once, repeating the last one."""
    state = {"calls": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_GET(self):
            code, payload = rounds[min(state["calls"], len(rounds) - 1)]
            state["calls"] += 1
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def _round(round_id, left, now=None):
    now = time.time() if now is None else now
    return 200, {"round_id": round_id, "now": now, "commit_deadline": now + left}


def _runner(server, timeout=3.0):
    return MinerRunner(
        f"http://127.0.0.1:{server.server_address[1]}", _Signer(), None, poll_timeout=timeout
    )


def test_miner_skips_finished_and_already_solved_rounds():
    server, state = _serve(
        [_round(1, -5), (502, {}), _round(1, 300), _round(2, 30), _round(3, 300)]
    )
    try:
        got = _runner(server).fetch_round(skip_round_id=1, min_time_left=120, poll_interval=0.01)
    finally:
        server.shutdown()
    assert got["round_id"] == 3 and state["calls"] == 5


def test_miner_gives_up_when_no_new_round_appears():
    server, _ = _serve([_round(1, 300)])
    try:
        with pytest.raises(RuntimeError, match="no new round"):
            _runner(server, 0.2).fetch_round(skip_round_id=1, min_time_left=60, poll_interval=0.01)
    finally:
        server.shutdown()


def test_round_records_clock_offset():
    server, _ = _serve([_round(1, 300, now=time.time() - 40)])
    try:
        got = _runner(server).fetch_round(min_time_left=60)
    finally:
        server.shutdown()
    assert 39 < got["clock_offset"] < 42


def test_default_fetch_round_is_unchanged():
    server, state = _serve([_round(1, -5)])
    try:
        got = _runner(server).fetch_round()
    finally:
        server.shutdown()
    assert got["round_id"] == 1 and "clock_offset" not in got and state["calls"] == 1
