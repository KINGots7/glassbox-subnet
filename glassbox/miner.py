"""GlassBox miner: fetch round, solve, commit, wait, reveal.

Pluggable solver backends:

* ``fixture`` — deterministic local mapping ``task_id -> .sol file`` for
  testing/demos (``--fixture-map task=path,...`` or ``--fixture-dir DIR``
  containing ``<task_id>.sol``).
* ``llm`` — OpenAI-compatible chat completions via ``urllib``, configured by
  environment variables ``GLASSBOX_LLM_API_KEY`` (required),
  ``GLASSBOX_LLM_BASE_URL`` (default ``https://api.openai.com/v1``) and
  ``GLASSBOX_LLM_MODEL``. The solver compiles each draft with the pinned
  solc 0.8.20 and runs the AST anti-cheat gate, feeding exact compile errors
  or anti-cheat failures back to the model for repair for up to
  ``max_attempts`` (default 4) attempts before committing. The API key is
  never logged or included in errors.
* ``claude-cli`` — calls the signed-in Claude Code CLI (``claude``) in print
  mode (``-p --tools "" --no-session-persistence --output-format json``) from
  an empty temporary working directory, passing only the public miner task
  payload via stdin. Same solc 0.8.20 + AST anti-cheat validation and repair
  loop as the ``llm`` backend; solver metadata (backend, model, attempts,
  elapsed seconds, errors) is recorded on the solver.

The prompt (:func:`build_miner_prompt`) includes bytecode-derived hints
extracted from the PUBLIC task bytecode only — 4-byte function selectors
(PUSH4 scan) and 32-byte event topic0 hashes (PUSH32 values near LOG
opcodes), matched against a local table of standard public signatures plus an
optional best-effort 4byte.directory lookup (~2s budget, silent offline
fallback, disabled with ``GLASSBOX_4BYTE_LOOKUP=0``) — and instructs the
miner to emit ``// @glassbox-fn`` / ``// @glassbox-event`` annotation
comments for renamed functions, public state variable getters and events.
Private generated names never enter the prompt.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from validator import abi_matcher
from validator.commit_reveal import compute_commit

from .protocol import http_get_json, signed_post_json

DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LLM_MODEL = "gpt-4o-mini"
DEFAULT_DEADLINE_BUFFER_SECONDS = 25.0

# Public signature databases used for bytecode hints. Only standard, publicly
# documented signatures (ERC-20, Ownable, Pausable, ...) are listed here —
# never a generated task's private names.
FOURBYTE_DIRECTORY_URL = "https://www.4byte.directory/api/v1/signatures/"
LOOKUP_BUDGET_SECONDS = 2.0
MAX_REMOTE_LOOKUPS = 8

# Standard public function signatures whose 4-byte selectors are computed
# locally with keccak (no network needed).
STANDARD_FUNCTION_SIGNATURES = (
    "name()",
    "symbol()",
    "decimals()",
    "totalSupply()",
    "balanceOf(address)",
    "transfer(address,uint256)",
    "transferFrom(address,address,uint256)",
    "approve(address,uint256)",
    "allowance(address,address)",
    "owner()",
    "renounceOwnership()",
    "transferOwnership(address)",
    "mint(address,uint256)",
    "burn(uint256)",
    "burn(address,uint256)",
    "paused()",
    "pause()",
    "unpause()",
    "increaseAllowance(address,uint256)",
    "decreaseAllowance(address,uint256)",
    "nonces(address)",
    "DOMAIN_SEPARATOR()",
    "permit(address,address,uint256,uint256,uint8,bytes32,bytes32)",
)

# Standard public event signatures whose topic0 hashes are computed locally.
STANDARD_EVENT_SIGNATURES = (
    "Transfer(address,address,uint256)",
    "Approval(address,address,uint256)",
    "OwnershipTransferred(address,address)",
    "Paused(address)",
    "Unpaused(address)",
)


def _standard_tables() -> tuple[dict[str, str], dict[str, str]]:
    """Return ({selector -> signature}, {topic0 -> event signature})."""
    selectors = {
        abi_matcher.selector_for_signature(sig): sig for sig in STANDARD_FUNCTION_SIGNATURES
    }
    topics = {
        "0x" + abi_matcher.keccak256(sig.encode("utf-8")).hex(): sig
        for sig in STANDARD_EVENT_SIGNATURES
    }
    return selectors, topics


def _lookup_4byte_disabled() -> bool:
    return os.environ.get("GLASSBOX_4BYTE_LOOKUP", "1").strip().lower() in (
        "0",
        "false",
        "no",
        "off",
)


def _lookup_4byte_signatures(
    selectors: list[str],
    *,
    budget_seconds: float = LOOKUP_BUDGET_SECONDS,
    timeout: float = 2.0,
) -> dict[str, list[str]]:
    """Best-effort public lookup of unknown selectors on 4byte.directory.

    Silent offline fallback: any error (no network, timeout, bad payload)
    simply skips that selector. Disabled entirely with
    ``GLASSBOX_4BYTE_LOOKUP=0``. Bounded by a total wall-clock budget so
    prompt building can never hang.
    """
    if _lookup_4byte_disabled() or not selectors:
        return {}
    found: dict[str, list[str]] = {}
    deadline = time.time() + float(budget_seconds)
    for selector in selectors[:MAX_REMOTE_LOOKUPS]:
        remaining = deadline - time.time()
        if remaining <= 0.05:
            break
        try:
            request = urllib.request.Request(
                f"{FOURBYTE_DIRECTORY_URL}?hex_signature={selector}",
                headers={"User-Agent": "glassbox-miner"},
            )
            with urllib.request.urlopen(request, timeout=min(float(timeout), remaining)) as response:
                data = json.loads(response.read().decode("utf-8"))
            signatures = [
                str(item.get("text_signature"))
                for item in data.get("results", [])
                if item.get("text_signature")
            ]
            if signatures:
                found[selector] = signatures[:4]
        except Exception:  # silent offline fallback — never fail prompt building
            continue
    return found


def build_bytecode_hints(task: dict) -> dict:
    """Extract public-bytecode-only hints for the miner prompt.

    Reads ONLY the public task payload's bytecode (creation or runtime):
    4-byte function selectors (PUSH4 scan) and 32-byte event topic0 hashes
    (PUSH32 values near LOG0..LOG4 opcodes). Selectors/topics are matched
    against a small local table of standard public signatures, plus an
    optional best-effort 4byte.directory lookup for unknown selectors.
    Private generated names never enter this path.
    """
    task_type = task.get("type", "creation")
    bytecode = (
        task.get("runtime_bytecode", "")
        if task_type == "runtime"
        else task.get("creation_bytecode", "")
    )
    known_fns, known_events = _standard_tables()
    selectors = sorted(abi_matcher.selectors_from_bytecode(str(bytecode)))
    topics = sorted(abi_matcher.topics_from_bytecode(str(bytecode)))
    unknown = [s for s in selectors if s not in known_fns]
    remote = _lookup_4byte_signatures(unknown)
    return {
        "selectors": selectors,
        "topics": topics,
        "known_functions": known_fns,
        "known_events": known_events,
        "remote_matches": remote,
    }


def _hint_lines(task: dict) -> list[str]:
    """Render the bytecode-hint + annotation-instruction prompt section."""
    hints = build_bytecode_hints(task)
    lines = [
        "Bytecode hints (derived only from the public task bytecode above):",
    ]
    if hints["selectors"]:
        lines.append(
            "4-byte function selectors present in the bytecode "
            "(public state variable getters have selectors too):"
        )
        for selector in hints["selectors"][:40]:
            known = hints["known_functions"].get(selector)
            if known:
                lines.append(f"  {selector} -> {known} (standard signature)")
            else:
                remote = hints["remote_matches"].get(selector)
                if remote:
                    lines.append(
                        f"  {selector} -> unknown; possible public matches: "
                        + ", ".join(remote)
                    )
                else:
                    lines.append(f"  {selector} -> unknown (not in the public signature table)")
    else:
        lines.append("No 4-byte function selectors could be extracted from the bytecode.")
    if hints["topics"]:
        lines.append("32-byte event topic0 hashes found near LOG opcodes:")
        for topic in hints["topics"][:20]:
            known = hints["known_events"].get(topic)
            lines.append(f"  {topic} -> {known or 'unknown event signature'}")
    else:
        lines.append("No event topic0 hashes could be extracted from the bytecode.")
    lines += [
        "",
        "If your rebuild uses different (non-standard) names for ANY function,",
        "public state variable getter, or event, keep the behaviour identical and",
        "add one comment line per renamed entry mapping the ORIGINAL bytecode",
        "identifier to your renamed signature:",
        "  // @glassbox-fn 0x<original 4-byte selector> yourFunctionName(canonical,types)",
        "  // @glassbox-event 0x<original 32-byte topic0 hash> YourEventName(canonical,types)",
        "A mapped function must take exactly the same argument types as the",
        "original; a mapped event must have the same argument types and the same",
        "indexed positions. Each original selector/topic maps to at most one of",
        "your functions/events and each of your functions/events is used at most",
        "once. Annotation comments must be plain comments (they are ignored by",
        "the compiler and covered by your commit hash).",
    ]
    return lines


class SolverError(RuntimeError):
    """Solver failure. ``payload`` holds the parsed CLI JSON when available
    (e.g. an ``is_error`` result that still reports cost/usage)."""

    def __init__(self, message: str = "", payload: dict | None = None):
        super().__init__(message)
        self.payload = payload


def build_miner_prompt(task: dict) -> str:
    """Build the decompilation prompt from the PUBLIC miner task payload only.

    Only whitelisted public fields are read: task id, task type, creation
    bytecode, or runtime bytecode + storage snapshot + address/deployer.
    Ground-truth source, ABI, metadata and seeds are never included even if a
    caller accidentally passes them in ``task``. The bytecode-hint section is
    derived only from that public bytecode (4-byte selectors, event topic0
    hashes) plus public signature databases (a local standard-signature table
    and an optional best-effort 4byte.directory lookup, disabled with
    ``GLASSBOX_4BYTE_LOOKUP=0``) — never from private generated names.
    """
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
        lines.append(
            f"Runtime bytecode:\n0x{str(task.get('runtime_bytecode', '')).removeprefix('0x')}"
        )
        storage = task.get("storage") or {}
        if storage:
            lines.append("Initial storage snapshot (slot -> value):")
            for slot, value in storage.items():
                lines.append(f"  {slot}: {value}")
    else:
        lines.append(
            f"Creation bytecode:\n0x{str(task.get('creation_bytecode', '')).removeprefix('0x')}"
        )
    lines.append("")
    lines += _hint_lines(task)
    return "\n".join(lines)


def extract_solidity_source(content: str) -> str:
    if not isinstance(content, str):
        return ""
    fenced = re.search(r"```(?:solidity|sol)?\s*\n(.*?)```", content, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip() + "\n"
    return content.strip() + "\n"


def validate_candidate_source(source: str) -> str | None:
    """Return an error string if ``source`` fails compile or anti-cheat."""
    if not source.strip():
        return "LLM returned empty source"
    from validator import anti_cheat, compiler

    comp = compiler.compile_source(source, file_stem="Candidate")
    if not comp.ok:
        return f"forge build / solc 0.8.20 failed:\n{comp.error}"
    anti = anti_cheat.scan_source(source, ast=comp.ast)
    if not anti.passed:
        return "anti-cheat gate failed: " + ", ".join(anti.violations)
    return None


def solver_metadata(solver) -> dict:
    """Return recorded solver metadata when the backend supports it."""
    if hasattr(solver, "metadata"):
        try:
            return dict(solver.metadata())
        except Exception:  # pragma: no cover - defensive
            pass
    return {"backend": type(solver).__name__}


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

    def solve(self, task: dict, **kwargs) -> str:
        task_id = str(task.get("task_id", ""))
        path = self._path_for(task_id)
        if not path.exists():
            raise SolverError(f"fixture solution not found: {path}")
        return path.read_text(encoding="utf-8")


class LLMSolver:
    """OpenAI-compatible chat-completions solver with a compile/repair loop."""

    DEFAULT_MAX_ATTEMPTS = 4
    MIN_ATTEMPT_SECONDS = 0.5

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        deadline_buffer_seconds: float = DEFAULT_DEADLINE_BUFFER_SECONDS,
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
        self.max_attempts = max(1, int(max_attempts))
        self.deadline_buffer_seconds = float(deadline_buffer_seconds)
        self.last_repair_feedback: str = ""
        # Per-attempt HTTP timeouts actually used (shrinks to fit the round's
        # remaining commit window); also useful for tests.
        self.request_timeouts: list[float] = []
        self._request_timeout: float = float(timeout)

    def __repr__(self) -> str:  # never include the key
        return f"LLMSolver(base_url={self.base_url!r}, model={self.model!r})"

    def _scrub(self, text: str) -> str:
        if self._api_key and self._api_key in text:
            return text.replace(self._api_key, "[redacted]")
        return text

    def _prompt(self, task: dict) -> str:
        return build_miner_prompt(task)

    @staticmethod
    def _extract_source(content: str) -> str:
        return extract_solidity_source(content)

    def _complete(self, messages: list[dict]) -> str:
        """Call the chat-completions backend and return the assistant content."""
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": messages,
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
            with urllib.request.urlopen(request, timeout=self._request_timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise SolverError(self._scrub(f"LLM request failed: HTTP {exc.code}: {detail}")) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SolverError(self._scrub(f"LLM request failed: {exc}")) from None

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise SolverError("LLM response did not contain choices[0].message.content") from None
        if not isinstance(content, str):
            raise SolverError("LLM returned non-string content")
        return content

    def _validate(self, source: str) -> str | None:
        """Return an error string if ``source`` fails compile or anti-cheat."""
        return validate_candidate_source(source)

    def _deadline_at(
        self, commit_deadline: float | None, deadline_buffer_seconds: float | None
    ) -> float | None:
        if commit_deadline is None:
            return None
        buffer = (
            self.deadline_buffer_seconds
            if deadline_buffer_seconds is None
            else float(deadline_buffer_seconds)
        )
        return float(commit_deadline) - buffer

    def solve(
        self,
        task: dict,
        *,
        commit_deadline: float | None = None,
        deadline_buffer_seconds: float | None = None,
    ) -> str:
        messages: list[dict] = [
            {
                "role": "system",
                "content": "You are an expert Solidity decompiler. Output compilable Solidity only.",
            },
            {"role": "user", "content": self._prompt(task)},
        ]
        last_error = "no attempts made"
        deadline_at = self._deadline_at(commit_deadline, deadline_buffer_seconds)
        best_valid_source: str | None = None
        attempts_made = 0
        for attempt in range(1, self.max_attempts + 1):
            # Check the remaining wall-clock budget before spending another
            # LLM call; stop repairing rather than miss the commit deadline.
            if deadline_at is not None:
                remaining = deadline_at - time.time()
                if remaining < self.MIN_ATTEMPT_SECONDS:
                    last_error = (
                        f"commit deadline budget exhausted after {attempts_made} attempt(s) "
                        f"(remaining {max(0.0, remaining):.2f}s)"
                    )
                    break
                self._request_timeout = max(
                    self.MIN_ATTEMPT_SECONDS, min(float(self.timeout), remaining)
                )
            else:
                self._request_timeout = float(self.timeout)
            self.request_timeouts.append(self._request_timeout)
            attempts_made += 1
            try:
                content = self._complete(messages)
            except SolverError as exc:
                last_error = self._scrub(str(exc))
                if deadline_at is not None and (deadline_at - time.time()) < self.MIN_ATTEMPT_SECONDS:
                    break
                continue
            source = self._extract_source(content)
            error = self._validate(source)
            if error is None:
                self.last_repair_feedback = ""
                best_valid_source = source
                return source
            last_error = self._scrub(error)
            self.last_repair_feedback = last_error
            if attempt >= self.max_attempts:
                break
            messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Your previous draft failed validation on attempt {attempt}.\n"
                        f"{last_error}\n\n"
                        "Fix the exact error above and return ONLY the complete corrected "
                        "Solidity source in one code block. It must compile with solc 0.8.20 "
                        "and must not use inline assembly, delegatecall, callcode, selfdestruct, "
                        "or raw hex bytecode blobs."
                    ),
                }
            )
        if best_valid_source is not None:  # pragma: no cover - defensive fallback
            return best_valid_source
        raise SolverError(
            f"LLM failed to produce a valid rebuild after {attempts_made} attempt(s): {last_error}"
        )


class ClaudeCLISolver:
    """Solver backend that calls the signed-in Claude Code CLI in print mode.

    Each attempt runs ``claude -p --tools "" --no-session-persistence
    --output-format json`` in an empty temporary working directory with the
    prompt supplied on stdin, so the model only sees the public miner task
    payload and cannot read repository files. Drafts go through the same
    solc 0.8.20 + AST anti-cheat validation and repair loop as
    :class:`LLMSolver`, bounded by the round's commit deadline.
    """

    DEFAULT_MAX_ATTEMPTS = 4
    MIN_ATTEMPT_SECONDS = 0.5
    DEFAULT_CLAUDE_BIN = "claude"

    def __init__(
        self,
        claude_bin: str | None = None,
        model: str | None = None,
        timeout: float = 180.0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        deadline_buffer_seconds: float = DEFAULT_DEADLINE_BUFFER_SECONDS,
    ):
        self.claude_bin = (
            claude_bin or os.environ.get("GLASSBOX_CLAUDE_BIN") or self.DEFAULT_CLAUDE_BIN
        )
        self.model = model or os.environ.get("GLASSBOX_CLAUDE_MODEL") or None
        self.timeout = float(timeout)
        self.max_attempts = max(1, int(max_attempts))
        self.deadline_buffer_seconds = float(deadline_buffer_seconds)
        self.last_repair_feedback: str = ""
        self.request_timeouts: list[float] = []
        self._request_timeout: float = float(timeout)
        self.last_metadata: dict = self._metadata(0, 0.0, self.model, [])

    def __repr__(self) -> str:
        return f"ClaudeCLISolver(claude_bin={self.claude_bin!r}, model={self.model!r})"

    def _scrub(self, text: str) -> str:
        for name in ("ANTHROPIC_API_KEY", "GLASSBOX_LLM_API_KEY"):
            secret = os.environ.get(name, "")
            if secret and secret in text:
                text = text.replace(secret, "[redacted]")
        return text

    def _command(self) -> list[str]:
        cmd = [
            self.claude_bin,
            "-p",
            "--tools",
            "",
            "--no-session-persistence",
            "--output-format",
            "json",
        ]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def _run_cli(self, prompt: str, timeout: float) -> tuple[str, dict]:
        """Run one Claude CLI print-mode call in an empty temp directory."""
        with tempfile.TemporaryDirectory(prefix="glassbox-claude-") as workdir:
            try:
                proc = subprocess.run(
                    self._command(),
                    input=prompt,
                    text=True,
                    capture_output=True,
                    cwd=workdir,
                    timeout=max(0.1, float(timeout)),
                    env=os.environ.copy(),
                )
            except subprocess.TimeoutExpired:
                raise SolverError(
                    f"claude CLI timed out after {float(timeout):.1f}s"
                ) from None
            except OSError as exc:
                raise SolverError(
                    self._scrub(f"claude CLI failed to start: {exc}")
                ) from None
        if proc.returncode != 0:
            detail = self._scrub((proc.stderr or proc.stdout or "").strip()[:500])
            raise SolverError(
                f"claude CLI exited with code {proc.returncode}: {detail}"
            )
        raw = (proc.stdout or "").strip()
        try:
            data = json.loads(raw)
        except ValueError:
            raise SolverError(
                self._scrub(f"claude CLI returned non-JSON output: {raw[:500]}")
            ) from None
        if not isinstance(data, dict):
            raise SolverError("claude CLI returned unexpected JSON payload")
        if data.get("is_error"):
            raise SolverError(
                self._scrub(
                    f"claude CLI reported an error: {str(data.get('result', ''))[:500]}"
                ),
                payload=data,
            )
        result = data.get("result")
        if not isinstance(result, str):
            raise SolverError(
                "claude CLI JSON output did not contain a string result", payload=data
            )
        return result, data

    def _model_from_payload(self, data: dict) -> str | None:
        model = data.get("model")
        if isinstance(model, str) and model:
            return model
        usage = data.get("modelUsage")
        if isinstance(usage, dict) and usage:
            first = next(iter(usage))
            if isinstance(first, str) and first:
                return first
        return self.model

    @staticmethod
    def _attempt_record(attempt: int, data: dict | None, error: str | None) -> dict:
        """Capture exactly what the CLI JSON reported for one attempt.

        Values are copied as reported; anything the CLI did not report is
        recorded as ``None`` (never estimated).
        """
        data = data if isinstance(data, dict) else {}
        cost = data.get("total_cost_usd")
        if isinstance(cost, bool) or not isinstance(cost, (int, float)):
            cost = None
        model_usage = data.get("modelUsage")
        models: list[str] = []
        if isinstance(model_usage, dict):
            models = [k for k in model_usage if isinstance(k, str) and k]
        top_model = data.get("model")
        if isinstance(top_model, str) and top_model and top_model not in models:
            models.insert(0, top_model)
        usage = data.get("usage")
        duration_ms = data.get("duration_ms")
        duration_api_ms = data.get("duration_api_ms")
        return {
            "attempt": int(attempt),
            "cli_reported": bool(data),
            "cost_usd": cost,
            "models": models,
            "model_usage": model_usage if isinstance(model_usage, dict) else None,
            "usage": usage if isinstance(usage, dict) else None,
            "duration_ms": duration_ms if isinstance(duration_ms, (int, float)) else None,
            "duration_api_ms": (
                duration_api_ms if isinstance(duration_api_ms, (int, float)) else None
            ),
            "num_turns": data.get("num_turns"),
            "session_id": data.get("session_id"),
            "error": error,
        }

    @staticmethod
    def _sum_usage(usages: list[dict]) -> dict | None:
        """Sum numeric token counters across attempts (top level only)."""
        if not usages:
            return None
        total: dict = {}
        for usage in usages:
            for key, value in usage.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                total[key] = total.get(key, 0) + value
        return total

    def _metadata(
        self,
        attempts: int,
        elapsed: float,
        model,
        errors: list[str],
        attempt_details: list[dict] | None = None,
    ) -> dict:
        details = [dict(d) for d in (attempt_details or [])]
        for d in details:
            if d.get("error"):
                d["error"] = self._scrub(str(d["error"]))
        per_attempt = [d.get("cost_usd") for d in details]
        reported = [c for c in per_attempt if c is not None]
        models: list[str] = []
        for d in details:
            for name in d.get("models") or []:
                if name not in models:
                    models.append(name)
        durations = [d["duration_ms"] for d in details if d.get("duration_ms") is not None]
        return {
            "backend": "claude-cli",
            "model": model,
            "models": models,
            "attempts": int(attempts),
            "elapsed_seconds": round(float(elapsed), 3),
            "errors": [self._scrub(str(e)) for e in errors],
            # Exact total_cost_usd values reported by the Claude CLI JSON
            # output, one entry per attempt (None if not reported).
            "cost_usd_per_attempt": per_attempt,
            # Sum of the reported values; None if no attempt reported a cost.
            "cost_usd_total": sum(reported) if reported else None,
            "cost_reported_attempts": len(reported),
            "usage": self._sum_usage([d["usage"] for d in details if d.get("usage")]),
            "cli_duration_ms_total": sum(durations) if durations else None,
            "attempt_details": details,
        }

    def metadata(self) -> dict:
        return dict(self.last_metadata)

    def _deadline_at(
        self, commit_deadline: float | None, deadline_buffer_seconds: float | None
    ) -> float | None:
        if commit_deadline is None:
            return None
        buffer = (
            self.deadline_buffer_seconds
            if deadline_buffer_seconds is None
            else float(deadline_buffer_seconds)
        )
        return float(commit_deadline) - buffer

    def solve(
        self,
        task: dict,
        *,
        commit_deadline: float | None = None,
        deadline_buffer_seconds: float | None = None,
    ) -> str:
        started = time.time()
        base_prompt = build_miner_prompt(task)
        prompt = base_prompt
        deadline_at = self._deadline_at(commit_deadline, deadline_buffer_seconds)
        attempts_made = 0
        errors: list[str] = []
        last_error = "no attempts made"
        reported_model = self.model
        details: list[dict] = []
        for attempt in range(1, self.max_attempts + 1):
            if deadline_at is not None:
                remaining = deadline_at - time.time()
                if remaining < self.MIN_ATTEMPT_SECONDS:
                    last_error = (
                        f"commit deadline budget exhausted after {attempts_made} attempt(s) "
                        f"(remaining {max(0.0, remaining):.2f}s)"
                    )
                    errors.append(last_error)
                    break
                self._request_timeout = max(
                    self.MIN_ATTEMPT_SECONDS, min(float(self.timeout), remaining)
                )
            else:
                self._request_timeout = float(self.timeout)
            self.request_timeouts.append(self._request_timeout)
            attempts_made += 1
            try:
                content, data = self._run_cli(prompt, self._request_timeout)
            except SolverError as exc:
                last_error = self._scrub(str(exc))
                errors.append(last_error)
                payload = getattr(exc, "payload", None)
                details.append(self._attempt_record(attempt, payload, last_error))
                if isinstance(payload, dict):
                    model = self._model_from_payload(payload)
                    if model:
                        reported_model = model
                if deadline_at is not None and (deadline_at - time.time()) < self.MIN_ATTEMPT_SECONDS:
                    break
                continue
            model = self._model_from_payload(data)
            if model:
                reported_model = model
            source = extract_solidity_source(content)
            error = validate_candidate_source(source)
            if error is None:
                details.append(self._attempt_record(attempt, data, None))
                self.last_repair_feedback = ""
                self.last_metadata = self._metadata(
                    attempts_made, time.time() - started, reported_model, errors, details
                )
                return source
            last_error = self._scrub(error)
            errors.append(last_error)
            details.append(self._attempt_record(attempt, data, last_error))
            self.last_repair_feedback = last_error
            if attempt >= self.max_attempts:
                break
            prompt = (
                base_prompt
                + f"\n\nYour previous draft (attempt {attempt}) failed validation.\n"
                + f"{last_error}\n\n"
                + "Previous draft:\n```solidity\n"
                + content
                + "\n```\n\n"
                + "Fix the exact error above and return ONLY the complete corrected "
                + "Solidity source in one code block. It must compile with solc 0.8.20 "
                + "and must not use inline assembly, delegatecall, callcode, selfdestruct, "
                + "or raw hex bytecode blobs."
            )
        self.last_metadata = self._metadata(
            attempts_made, time.time() - started, reported_model, errors, details
        )
        raise SolverError(
            f"Claude CLI failed to produce a valid rebuild after {attempts_made} attempt(s): {last_error}"
        )


class MinerRunner:
    """Drives one miner identity through the HTTP commit-reveal round."""

    def __init__(
        self,
        validator_url: str,
        signer,
        solver,
        poll_timeout: float = 60.0,
        deadline_buffer_seconds: float = DEFAULT_DEADLINE_BUFFER_SECONDS,
    ):
        self.validator_url = validator_url.rstrip("/")
        self.signer = signer
        self.solver = solver
        self.poll_timeout = poll_timeout
        self.deadline_buffer_seconds = float(deadline_buffer_seconds)
        self.hotkey = signer.ss58_address

    def fetch_round(
        self,
        *,
        skip_round_id=None,
        min_time_left: float | None = None,
        poll_interval: float = 0.05,
    ) -> dict:
        """Fetch the active round.

        With ``min_time_left`` set, wait for a round that is not
        ``skip_round_id`` and still has that many commit seconds left. The
        validator keeps returning a finished round until the next one starts,
        so without this a looping miner would solve the same round again.
        """
        deadline = time.time() + self.poll_timeout
        last = (0, {})
        while time.time() < deadline:
            status, payload = http_get_json(self.validator_url, "/round")
            last = (status, payload)
            if status == 200:
                if min_time_left is None:
                    return payload
                # Compare the validator's own clock values.
                server_now = float(payload.get("now") or time.time())
                time_left = float(payload["commit_deadline"]) - server_now
                if payload["round_id"] != skip_round_id and time_left >= min_time_left:
                    return dict(payload, clock_offset=time.time() - server_now)
                last = (status, {"error": "no new round with enough time left"})
            elif status not in (404, 0) and not (
                min_time_left is not None and status in (502, 503, 504)
            ):
                break
            time.sleep(poll_interval)
        status, payload = last
        raise RuntimeError(f"could not fetch /round (status={status}): {payload.get('error', payload)}")

    def run_round(self, round_info: dict | None = None) -> dict:
        if round_info is None:
            round_info = self.fetch_round()
        round_id = round_info["round_id"]
        validator_hotkey = round_info["validator_hotkey"]
        # Pass the round's commit deadline and the safety buffer into the
        # solver so its compile-and-repair loop stops before the deadline.
        if hasattr(self.solver, "deadline_buffer_seconds"):
            self.solver.deadline_buffer_seconds = self.deadline_buffer_seconds
        source = self.solver.solve(
            round_info["task"],
            commit_deadline=round_info.get("commit_deadline"),
            deadline_buffer_seconds=self.deadline_buffer_seconds,
        )
        meta = solver_metadata(self.solver)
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
                "solver": meta,
            }

        # Deadlines are on the validator's clock. Correct for a local clock that
        # is off by more than a second, or an early reveal would be rejected.
        offset = float(round_info.get("clock_offset") or 0.0)
        _wait_until(round_info["commit_deadline"] + (offset if abs(offset) > 1.0 else 0.0))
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
            "solver": meta,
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
    if solver_name == "claude-cli":
        model = getattr(args, "claude_model", None)
        if not (isinstance(model, str) and model.strip()):
            raise SolverError(
                "--solver claude-cli requires an explicit model name via "
                "--claude-model (e.g. --claude-model sonnet); refusing to fall "
                "back to the CLI default auto[1m]"
            )
        return ClaudeCLISolver(
            claude_bin=getattr(args, "claude_bin", None),
            model=model.strip(),
            timeout=float(getattr(args, "solver_timeout", 180.0)),
            max_attempts=int(
                getattr(args, "max_attempts", ClaudeCLISolver.DEFAULT_MAX_ATTEMPTS)
            ),
            deadline_buffer_seconds=float(
                getattr(args, "deadline_buffer_seconds", DEFAULT_DEADLINE_BUFFER_SECONDS)
            ),
        )
    raise SolverError(f"unknown solver backend: {solver_name!r}")


def run_miner_cli(args) -> int:
    from .auth import require_bittensor

    try:
        solver = load_solver_from_args(args)
    except SolverError as exc:
        print(f"miner error: {exc}")
        return 2
    require_bittensor()
    import bittensor as bt
    wallet_kwargs = {"name": args.wallet_name, "hotkey": args.hotkey}
    if getattr(args, "wallet_path", None):
        wallet_kwargs["path"] = args.wallet_path
    wallet = bt.Wallet(**wallet_kwargs)
    runner = MinerRunner(
        args.validator_url,
        wallet.hotkey,
        solver,
        poll_timeout=float(getattr(args, "round_wait_seconds", 1800.0)),
        deadline_buffer_seconds=float(
            getattr(args, "deadline_buffer_seconds", DEFAULT_DEADLINE_BUFFER_SECONDS)
        ),
    )
    min_time_left = float(getattr(args, "min_round_seconds", 120.0))
    rounds = int(getattr(args, "rounds", 1) or 0)
    completed = 0
    last_round_id = None
    while rounds == 0 or completed < rounds:
        try:
            print("waiting for a new round...")
            round_info = runner.fetch_round(
                skip_round_id=last_round_id, min_time_left=min_time_left, poll_interval=3.0
            )
            last_round_id = round_info["round_id"]
            print(f"round {last_round_id}: solving {round_info['task_id']}")
            result = runner.run_round(round_info)
        except Exception as exc:
            print(f"miner error: {exc}")
            if rounds == 0:
                time.sleep(3.0)
                continue
            return 1
        print(
            f"round {result['round_id']}: hotkey={result['hotkey']} "
            f"commit={result['commit_status']} reveal={result['reveal_status']}"
        )
        completed += 1
        if rounds == 0:
            time.sleep(1.0)
    return 0
