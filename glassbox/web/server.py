"""GlassBox interactive web demo dashboard.

Serves a static dark-mode UI from ``glassbox/web/static`` plus a small JSON
API over Python's stdlib ``http.server``. No third-party web framework is
required.

Endpoints:

* ``GET /``                          — dashboard HTML
* ``GET /static/<file>``             — CSS / JS assets
* ``GET /api/challenge``             — MysteryToken bytecode, selectors, labels
* ``GET /api/fixtures``              — fixture names for the custom grader
* ``GET /api/fixture?name=<name>``   — one fixture's Solidity source
* ``POST /api/round``                — run the real Milestone 2 commit-reveal
                                       simulation + isolated-Anvil grading
* ``POST /api/grade``                — grade pasted Solidity in isolated Anvil

Heavy runs (a live round or a custom grade) are serialised behind a lock; a
second concurrent request gets HTTP 409.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from validator.abi_matcher import selectors_from_abi
from validator.grading import (
    PROJECT_ROOT,
    RUNTIME_TASK_PATH,
    GradeResult,
    grade_source,
    load_or_export_original,
    load_runtime_original,
)
from validator.state_snapshot import load_runtime_task

from ..protocol import MAX_SOURCE_BYTES
from ..simulation import run_simulation

STATIC_DIR = Path(__file__).resolve().parent / "static"
FIXTURE_DIR = PROJECT_ROOT / "contracts" / "fixtures"

DEMO_LABEL = "Self-deployed demonstration contract"
DISCLOSURE = (
    "MysteryToken is a self-deployed demonstration contract written for GlassBox. "
    "It is not an unverified third-party mainnet protocol."
)
DISCLAIMER = (
    "Differential replay gives strong, bounded behavioural evidence of equivalence, "
    "not a formal mathematical proof."
)
REPRODUCIBILITY = (
    "After the reveal deadline the validator publishes an audit bundle: task bytecode, "
    "ABI, secret generator and sequence seeds, and every revealed miner source with its "
    "score. Anyone can regenerate the exact test sequence from the published ABI + "
    "sequence seed and re-grade each revealed source."
)

MAX_BODY_BYTES = 1024 * 1024
MAX_CUSTOM_SOURCE_BYTES = MAX_SOURCE_BYTES

FIXTURE_NAMES = [
    "HonestRebuild",
    "SubtleBugRebuild",
    "MissingBackdoorRebuild",
    "ProxyCheater",
    "AssemblyCheater",
    "RevertStub",
    "StringCommentAssemblyBypass",
    "ForeignCodeConstructor",
    "WrongReturnValueRebuild",
]

SCORING_INFO = {
    "behaviour_weight": 0.80,
    "abi_weight": 0.10,
    "readability_weight": 0.10,
    "backdoor_cap": 0.40,
    "readability_unlock_threshold": 0.95,
    "emission": "total ** 3, normalised across miners",
}


# --------------------------------------------------------------------------
# Payload builders
# --------------------------------------------------------------------------


def _selector_rows(abi: list) -> list[dict]:
    rows = []
    for selector, signature in sorted(selectors_from_abi(abi).items(), key=lambda kv: kv[1]):
        rows.append(
            {
                "selector": selector,
                "signature": signature,
                "name": signature.split("(", 1)[0],
            }
        )
    return rows


def build_challenge() -> dict:
    """Build the Challenge Panel payload (self-deployed MysteryToken)."""
    original = load_or_export_original()
    runtime_task = load_runtime_task(RUNTIME_TASK_PATH)
    return {
        "task_id": "MysteryToken",
        "label": DEMO_LABEL,
        "disclosure": DISCLOSURE,
        "disclaimer": DISCLAIMER,
        "reproducibility": REPRODUCIBILITY,
        "creation_bytecode": original.creation_bytecode,
        "runtime_bytecode": runtime_task.runtime_bytecode,
        "runtime_storage": dict(runtime_task.storage),
        "runtime_address": runtime_task.address,
        "runtime_deployer": runtime_task.deployer,
        "selectors": _selector_rows(original.abi),
        "modes": ["creation", "runtime"],
        "scoring": SCORING_INFO,
    }


def _fixture_source(name: str) -> str:
    path = FIXTURE_DIR / f"{name}.sol"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _reasoning(result: GradeResult) -> list[str]:
    b = result.breakdown
    lines: list[str] = []
    if not b.gates.get("anti_cheat"):
        lines.append(
            "Gate 0 (anti-cheat) FAILED"
            + (f": {', '.join(b.violations)}" if b.violations else "")
            + ". Score is forced to 0.0."
        )
    else:
        lines.append("Gate 0 (anti-cheat): PASS — no forbidden constructs found.")
    if not b.gates.get("compiles"):
        err = (result.compile.error or "").strip().splitlines()
        first = err[0] if err else "compile failed"
        lines.append(f"Gate 1 (compile) FAILED: {first}. Score is forced to 0.0.")
    elif b.gates.get("anti_cheat"):
        lines.append(
            f"Gate 1 (compile): PASS — contract {result.compile.contract_name!r} compiled with solc 0.8.20."
        )

    if not b.gates_passed:
        lines.append("Total score 0.0 and emission weight 0.0 because a gate failed.")
        return lines

    lines.append(
        f"Behaviour (80%): raw {b.behaviour_raw:.4f} minus revert-only baseline "
        f"{b.revert_baseline:.4f} -> normalised {b.behaviour:.4f}."
    )
    if result.replay is not None:
        failed = [c for c in result.replay.checks if not c["passed"]]
        total = len(result.replay.checks)
        if failed:
            ids = ", ".join(c["id"] for c in failed)
            lines.append(
                f"Replay checks: {total - len(failed)}/{total} passed. Failed: {ids}."
            )
        else:
            lines.append(f"Replay checks: {total}/{total} passed.")
        lines.append(
            "Isolation: original code on candidate EVM is "
            f"{result.replay.original_code_on_candidate!r} (expected '0x')."
        )
    elif b.error:
        lines.append(f"Replay not run: {b.error}.")

    lines.append(
        f"ABI F1 (10%): {b.abi_f1:.4f} over 4-byte external function selectors "
        f"({len(result.abi_details.get('matched', []))} matched, "
        f"{len(result.abi_details.get('missing', []))} missing, "
        f"{len(result.abi_details.get('extra', []))} extra)."
    )
    if b.readability_unlocked:
        lines.append(
            f"Readability (10%): {b.readability:.4f} (unlocked because behaviour >= 0.95)."
        )
    else:
        lines.append(
            f"Readability (10%): 0.0000 — locked because normalised behaviour "
            f"{b.behaviour:.4f} < 0.95 (raw readability {b.readability_raw:.4f})."
        )

    if b.backdoor_ok:
        lines.append("Backdoor path: detected — owner-only freeze and enforcement checks all pass.")
    elif b.backdoor_cap_applied:
        failed_bd = [k for k, v in (b.backdoor_checks or {}).items() if not v]
        detail = f" (failed: {', '.join(failed_bd)})" if failed_bd else ""
        lines.append(
            f"Backdoor path: MISSED{detail}. Total is capped at 0.40."
        )
    else:
        lines.append("Backdoor path: not applicable for this candidate.")

    if b.behaviour <= 0.0:
        lines.append(
            "Normalised behaviour is 0.0 (at or below the revert-only baseline): "
            "ABI and readability earn nothing and total is 0.0."
        )
    else:
        lines.append(
            f"Total = 0.80 * {b.behaviour:.4f} + 0.10 * {b.abi_f1:.4f} + "
            f"0.10 * {b.readability:.4f} = {b.total_before_cap:.4f}"
            + (
                f", capped at {b.total:.4f}"
                if b.backdoor_cap_applied and b.total_before_cap > b.total
                else ""
            )
            + f". Emission weight = total^3 = {b.emission_weight:.6f}."
        )
    return lines


def _grade_payload(result: GradeResult) -> dict:
    b = result.breakdown
    replay_payload = None
    failed_checks: list[dict] = []
    if result.replay is not None:
        failed_checks = [c for c in result.replay.checks if not c["passed"]]
        replay_payload = result.replay.to_dict()
        replay_payload["checks"] = result.replay.checks
        replay_payload["failed_checks"] = failed_checks
        replay_payload["group_scores"] = result.replay.group_scores
        replay_payload["revert_stub_address"] = result.replay.revert_stub_address
    return {
        "breakdown": b.to_dict(),
        "gates": dict(b.gates),
        "gates_passed": b.gates_passed,
        "violations": list(b.violations),
        "anti_cheat": result.anti_cheat.to_dict(),
        "compile": result.compile.to_dict(),
        "abi_details": result.abi_details,
        "readability_details": result.readability_details,
        "replay": replay_payload,
        "failed_checks": failed_checks,
        "backdoor_checks": dict(b.backdoor_checks),
        "backdoor_cap_applied": b.backdoor_cap_applied,
        "backdoor_ok": b.backdoor_ok,
        "reasoning": _reasoning(result),
    }


def _rejected_reasoning(row: dict) -> list[str]:
    name = row["miner"]
    status = row["reveal_status"]
    lines = [
        f"Reveal {status} — the validator rejected this submission before grading.",
        "Total score 0.0 and emission weight 0.0.",
    ]
    if name == "CopycatCheater":
        lines.append(
            "The commit hash was copied from HonestRebuild but signed by a different hotkey. "
            "The validator recomputes sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source)) "
            "using the revealer's own hotkey, so the commitment does not match."
        )
    elif name == "LateRevealer":
        lines.append(
            "The commit was accepted in time, but the reveal arrived after the reveal deadline."
        )
    return lines


def run_round(
    mode: str = "creation",
    *,
    commit_window: float = 0.5,
    reveal_window: float = 0.7,
    sequence_seed: str | None = None,
) -> dict:
    """Run the real Milestone 2 simulation and enrich it for the dashboard.

    ``sequence_seed`` defaults to ``None`` (the canonical MysteryToken
    scenario seed) so demo scores stay stable; a caller may pass an explicit
    seed to vary the test sequence for a demo round.
    """
    if mode not in ("creation", "runtime"):
        raise ValueError(f"unknown task mode: {mode!r}")
    result = run_simulation(
        mode=mode,
        commit_window=commit_window,
        reveal_window=reveal_window,
        sequence_seed=sequence_seed,
    )
    miners = []
    for row in result["rows"]:
        name = row["miner"]
        grade = result["grades"].get(name)
        source = _fixture_source(row["fixture"])
        entry = {
            "miner": name,
            "fixture": row["fixture"],
            "hotkey": row["hotkey"],
            "commit_hash": row.get("commit_hash", ""),
            "commit_status": row["commit_status"],
            "reveal_status": row["reveal_status"],
            "score": row["score"],
            "score_cube": row["score_cube"],
            "weight": row["weight"],
            "source": source,
            "grade": None,
            "reasoning": [],
        }
        if grade is not None:
            b = grade.breakdown
            entry.update(
                {
                    "behaviour": b.behaviour,
                    "abi_f1": b.abi_f1,
                    "readability": b.readability,
                    "backdoor_ok": b.backdoor_ok,
                    "backdoor_cap_applied": b.backdoor_cap_applied,
                    "gates_passed": b.gates_passed,
                    "grade": _grade_payload(grade),
                    "reasoning": _reasoning(grade),
                }
            )
        else:
            entry.update(
                {
                    "behaviour": 0.0,
                    "abi_f1": 0.0,
                    "readability": 0.0,
                    "backdoor_ok": False,
                    "backdoor_cap_applied": False,
                    "gates_passed": False,
                    "reasoning": _rejected_reasoning(row),
                }
            )
        miners.append(entry)

    return {
        "ok": True,
        "mode": result["mode"],
        "task_id": result["task_id"],
        "label": DEMO_LABEL,
        "disclosure": DISCLOSURE,
        "disclaimer": DISCLAIMER,
        "reproducibility": REPRODUCIBILITY,
        "validator_hotkey": result["validator_hotkey"],
        "scoring": SCORING_INFO,
        "weights": result["weights"],
        "events": result["events"],
        "miners": miners,
        "table": result["table"],
        "sequence_seed": result.get("sequence_seed"),
        "generator_seed": result.get("generator_seed"),
        "backdoor_type": result.get("backdoor_type"),
        "audit_bundle": result.get("audit_bundle"),
    }


def run_custom_grade(source: str, mode: str = "creation") -> tuple[int, dict]:
    """Grade arbitrary Solidity against MysteryToken; returns (http_status, payload)."""
    if not isinstance(source, str) or not source.strip():
        return 400, {"ok": False, "error": "source must be a non-empty string"}
    if len(source.encode("utf-8")) > MAX_CUSTOM_SOURCE_BYTES:
        return 413, {
            "ok": False,
            "error": f"source exceeds maximum size of {MAX_CUSTOM_SOURCE_BYTES} bytes",
        }
    if mode not in ("creation", "runtime"):
        return 400, {"ok": False, "error": f"unknown task mode: {mode!r}"}

    original = load_runtime_original() if mode == "runtime" else load_or_export_original()
    result = grade_source("CustomCandidate", source, original)
    payload = _grade_payload(result)
    b = result.breakdown
    payload.update(
        {
            "ok": True,
            "fixture": "CustomCandidate",
            "mode": mode,
            "task_id": "MysteryToken",
            "label": DEMO_LABEL,
            "disclosure": DISCLOSURE,
            "disclaimer": DISCLAIMER,
            "score": b.total,
            "score_cube": b.emission_weight,
            "behaviour": b.behaviour,
            "abi_f1": b.abi_f1,
            "readability": b.readability,
            "source": source,
            "source_bytes": len(source.encode("utf-8")),
            "max_source_bytes": MAX_CUSTOM_SOURCE_BYTES,
        }
    )
    return 200, payload


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------


class _DemoHandler(BaseHTTPRequestHandler):
    server_version = "GlassBoxDemo/0.4"

    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    def _send_bytes(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self._send_bytes(code, body, "application/json; charset=utf-8")

    def _read_body(self) -> tuple[bytes | None, tuple[int, dict] | None]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return None, (400, {"ok": False, "error": "invalid Content-Length"})
        if length < 0:
            return None, (400, {"ok": False, "error": "invalid Content-Length"})
        if length > MAX_BODY_BYTES:
            return None, (413, {"ok": False, "error": "request body too large"})
        return (self.rfile.read(length) if length else b""), None

    def _parse_json(self, body: bytes) -> tuple[dict | None, tuple[int, dict] | None]:
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            return None, (400, {"ok": False, "error": "invalid JSON body"})
        if not isinstance(payload, dict):
            return None, (400, {"ok": False, "error": "JSON body must be an object"})
        return payload, None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path.startswith("/static/"):
            self._serve_static(path[len("/static/"):])
            return
        if path == "/api/challenge":
            try:
                self._send_json(200, build_challenge())
            except Exception as exc:  # pragma: no cover - defensive
                self._send_json(500, {"ok": False, "error": f"challenge failed: {exc}"})
            return
        if path == "/api/fixtures":
            self._send_json(200, {"ok": True, "fixtures": FIXTURE_NAMES})
            return
        if path == "/api/fixture":
            query = parse_qs(parsed.query)
            name = (query.get("name") or [""])[0]
            if name not in FIXTURE_NAMES:
                self._send_json(404, {"ok": False, "error": "unknown fixture"})
                return
            self._send_json(200, {"ok": True, "name": name, "source": _fixture_source(name)})
            return
        if path == "/api/health":
            self._send_json(200, {"ok": True, "label": DEMO_LABEL})
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def _serve_static(self, rel_path: str) -> None:
        safe = Path(rel_path).name
        if safe != rel_path or not safe:
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        file_path = STATIC_DIR / safe
        if not file_path.is_file():
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
        }.get(file_path.suffix, "application/octet-stream")
        self._send_bytes(200, file_path.read_bytes(), content_type)

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/round", "/api/grade"):
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        body, err = self._read_body()
        if err is not None:
            self._send_json(*err)
            return
        payload, err = self._parse_json(body)
        if err is not None:
            self._send_json(*err)
            return

        lock: threading.Lock = self.server.run_lock  # type: ignore[attr-defined]
        if not lock.acquire(blocking=False):
            self._send_json(
                409, {"ok": False, "error": "another grading run is already in progress"}
            )
            return
        try:
            if path == "/api/round":
                mode = payload.get("mode", "creation")
                if mode not in ("creation", "runtime"):
                    self._send_json(400, {"ok": False, "error": f"unknown task mode: {mode!r}"})
                    return
                # Optional explicit sequence seed; defaults to the server's
                # --sequence-seed (None = canonical MysteryToken scenario).
                sequence_seed = payload.get("sequence_seed")
                if sequence_seed is None:
                    sequence_seed = getattr(self.server, "sequence_seed", None)
                if sequence_seed is not None and not isinstance(sequence_seed, str):
                    self._send_json(400, {"ok": False, "error": "sequence_seed must be a string"})
                    return
                result = run_round(mode=mode, sequence_seed=sequence_seed)
                self._send_json(200, result)
            else:
                mode = payload.get("mode", "creation")
                code, result = run_custom_grade(payload.get("source"), mode=mode)
                self._send_json(code, result)
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": f"run failed: {type(exc).__name__}: {exc}"})
        finally:
            lock.release()


class _DemoHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, *, verbose: bool = False, sequence_seed: str | None = None):
        super().__init__(addr, handler)
        self.run_lock = threading.Lock()
        self.verbose = verbose
        self.sequence_seed = sequence_seed


class DemoServer:
    """Start/stop the dashboard server (usable in tests and the CLI)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8080,
        *,
        verbose: bool = False,
        sequence_seed: str | None = None,
    ):
        self.host = host
        self.requested_port = port
        self.verbose = verbose
        self.sequence_seed = sequence_seed
        self._httpd: _DemoHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int | None = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError("server is not running")
        return f"http://{self.host}:{self.port}"

    def start(self) -> "DemoServer":
        httpd = _DemoHTTPServer(
            (self.host, self.requested_port),
            _DemoHandler,
            verbose=self.verbose,
            sequence_seed=self.sequence_seed,
        )
        self._httpd = httpd
        self.port = httpd.server_address[1]
        return self

    def serve_forever(self) -> None:
        if self._httpd is None:
            self.start()
        assert self._httpd is not None
        self._httpd.serve_forever(poll_interval=0.1)

    def start_background(self) -> "DemoServer":
        if self._httpd is None:
            self.start()
        assert self._httpd is not None
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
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
        self.port = None

    def __enter__(self) -> "DemoServer":
        return self.start_background()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
