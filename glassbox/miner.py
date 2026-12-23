"""GlassBox miner: fetch round, solve, commit, wait, reveal.

Pluggable solver backends:

* ``fixture`` — deterministic local mapping ``task_id -> .sol file`` for
  testing/demos (``--fixture-map task=path,...`` or ``--fixture-dir DIR``
  containing ``<task_id>.sol``).
* ``llm`` — OpenAI-compatible chat completions via ``urllib``, configured by
  environment variables ``GLASSBOX_LLM_API_KEY`` (required),
  ``GLASSBOX_LLM_BASE_URL`` (default ``https://api.openai.com/v1``) and
  ``GLASSBOX_LLM_MODEL``. The API key is never logged or included in errors.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

from validator.commit_reveal import compute_commit

from .protocol import http_get_json, signed_post_json

DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LLM_MODEL = "gpt-4o-mini"


class SolverError(RuntimeError):
    pass


def _wait_until(timestamp: float, pad: float = 0.02) -> None:
    remaining = float(timestamp) + pad - time.time()
    if remaining > 0:
        time.sleep(remaining)


class FixtureSolver:
    """Deterministic solver mapping task_id -> local Solidity source file."""

    def __init__(self, fixture_map: dict[str, str] | None = None, fixture_dir: str | Path | None = None):
        self.fixture_map = dict(fixture_map or {})
        self.fixture_dir = Path(fixture_dir) if fixture_dir else None

    def _path_for(self, task_id: str) -> Path:
        if task_id in self.fixture_map:
            return Path(self.fixture_map[task_id])
        if self.fixture_dir is not None:
            return self.fixture_dir / f"{task_id}.sol"
        raise SolverError(
            f"fixture solver has no entry for task_id={task_id!r}; "
            "pass --fixture-map task=path or --fixture-dir DIR"
        )

    def solve(self, task: dict) -> str:
        task_id = str(task.get("task_id", ""))
        path = self._path_for(task_id)
        if not path.exists():
            raise SolverError(f"fixture solution not found: {path}")
        return path.read_text(encoding="utf-8")


class LLMSolver:
    """OpenAI-compatible chat-completions solver configured via env vars."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
    ):
        key = api_key if api_key is not None else os.environ.get("GLASSBOX_LLM_API_KEY", "")
        if not key.strip():
            raise SolverError(
                "GLASSBOX_LLM_API_KEY is not set; export it or use --solver fixture"
            )
        self._api_key = key.strip()
        self.base_url = (base_url or os.environ.get("GLASSBOX_LLM_BASE_URL") or DEFAULT_LLM_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("GLASSBOX_LLM_MODEL") or DEFAULT_LLM_MODEL
        self.timeout = timeout

    def __repr__(self) -> str:  # never include the key
        return f"LLMSolver(base_url={self.base_url!r}, model={self.model!r})"

    def _prompt(self, task: dict) -> str:
        task_type = task.get("type", "creation")
        lines = [
            "You are reconstructing a Solidity 0.8.20 contract from raw EVM bytecode.",
            "Return ONLY the complete Solidity source in one code block.",
            "It must compile with solc 0.8.20, must not use inline assembly,",
            "delegatecall, callcode, selfdestruct, or raw hex bytecode blobs,",
            "and must reproduce all observable behaviour including hidden admin paths.",
            "",
            f"Task id: {task.get('task_id', 'unknown')}",
            f"Task type: {task_type}",
        ]
        if task_type == "runtime":
            lines.append(f"Contract address: {task.get('address')}")
            lines.append(f"Deployer/owner address: {task.get('deployer')}")
            lines.append(f"Runtime bytecode:\n0x{str(task.get('runtime_bytecode', '')).removeprefix('0x')}")
            storage = task.get("storage") or {}
            if storage:
                lines.append("Initial storage snapshot (slot -> value):")
                for slot, value in storage.items():
                    lines.append(f"  {slot}: {value}")
        else:
            lines.append(f"Creation bytecode:\n0x{str(task.get('creation_bytecode', '')).removeprefix('0x')}")
        return "\n".join(lines)

    @staticmethod
    def _extract_source(content: str) -> str:
        if not isinstance(content, str):
            return ""
        fenced = re.search(r"```(?:solidity|sol)?\s*\n(.*?)```", content, flags=re.DOTALL)
        if fenced:
            return fenced.group(1).strip() + "\n"
        return content.strip() + "\n"

    def solve(self, task: dict) -> str:
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert Solidity decompiler. Output compilable Solidity only."
                    ),
                },
                {"role": "user", "content": self._prompt(task)},
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise SolverError(f"LLM request failed: HTTP {exc.code}: {detail}") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SolverError(f"LLM request failed: {exc}") from None

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise SolverError("LLM response did not contain choices[0].message.content") from None
        source = self._extract_source(content)
        if not source.strip():
            raise SolverError("LLM returned empty source")
        return source


class MinerRunner:
    """Drives one miner identity through the HTTP commit-reveal round."""

    def __init__(self, validator_url: str, signer, solver, poll_timeout: float = 60.0):
        self.validator_url = validator_url.rstrip("/")
        self.signer = signer
        self.solver = solver
        self.poll_timeout = poll_timeout
        self.hotkey = signer.ss58_address

    def fetch_round(self) -> dict:
        deadline = time.time() + self.poll_timeout
        last = (0, {})
        while time.time() < deadline:
            status, payload = http_get_json(self.validator_url, "/round")
            last = (status, payload)
            if status == 200:
                return payload
            if status not in (404, 0):
                break
            time.sleep(0.05)
        status, payload = last
        raise RuntimeError(f"could not fetch /round (status={status}): {payload.get('error', payload)}")

    def run_round(self, round_info: dict | None = None) -> dict:
        if round_info is None:
            round_info = self.fetch_round()
        round_id = round_info["round_id"]
        validator_hotkey = round_info["validator_hotkey"]
        source = self.solver.solve(round_info["task"])
        salt = "0x" + secrets.token_hex(32)
        commit = compute_commit(self.hotkey, round_id, salt, source)

        commit_status, commit_resp = signed_post_json(
            self.validator_url,
            "/commit",
            {"hotkey": self.hotkey, "round_id": round_id, "commit": commit},
            self.signer,
            validator_hotkey,
        )
        if commit_status != 200:
            return {
                "hotkey": self.hotkey,
                "round_id": round_id,
                "commit_status": f"rejected: {commit_resp.get('error', commit_status)}",
                "reveal_status": "not attempted",
            }

        _wait_until(round_info["commit_deadline"])
        reveal_status, reveal_resp = signed_post_json(
            self.validator_url,
            "/reveal",
            {
                "hotkey": self.hotkey,
                "round_id": round_id,
                "salt": salt,
                "source": source,
            },
            self.signer,
            validator_hotkey,
        )
        return {
            "hotkey": self.hotkey,
            "round_id": round_id,
            "commit_status": "accepted",
            "reveal_status": (
                "accepted" if reveal_status == 200 else f"rejected: {reveal_resp.get('error', reveal_status)}"
            ),
        }


def load_solver_from_args(args):
    solver_name = getattr(args, "solver", "llm")
    if solver_name == "fixture":
        fixture_map: dict[str, str] = {}
        raw_map = getattr(args, "fixture_map", None)
        if raw_map:
            for item in raw_map.split(","):
                if not item.strip():
                    continue
                if "=" not in item:
                    raise SolverError(f"invalid --fixture-map entry {item!r}; expected task_id=path")
                task_id, path = item.split("=", 1)
                fixture_map[task_id.strip()] = path.strip()
        return FixtureSolver(fixture_map=fixture_map, fixture_dir=getattr(args, "fixture_dir", None))
    if solver_name == "llm":
        return LLMSolver()
    raise SolverError(f"unknown solver backend: {solver_name!r}")


def run_miner_cli(args) -> int:
    from .auth import require_bittensor

    require_bittensor()
    import bittensor as bt

    solver = load_solver_from_args(args)
    wallet_kwargs = {"name": args.wallet_name, "hotkey": args.hotkey}
    if getattr(args, "wallet_path", None):
        wallet_kwargs["path"] = args.wallet_path
    wallet = bt.Wallet(**wallet_kwargs)
    runner = MinerRunner(args.validator_url, wallet.hotkey, solver)
    rounds = int(getattr(args, "rounds", 1) or 0)
    completed = 0
    while rounds == 0 or completed < rounds:
        try:
            result = runner.run_round()
        except Exception as exc:
            print(f"miner error: {exc}")
            return 1
        print(
            f"round {result['round_id']}: hotkey={result['hotkey']} "
            f"commit={result['commit_status']} reveal={result['reveal_status']}"
        )
        completed += 1
        if rounds == 0:
            time.sleep(1.0)
    return 0
