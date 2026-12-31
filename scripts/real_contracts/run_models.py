#!/usr/bin/env python3
"""Model runner for the real-contracts test (v1).

Subcommands
-----------
prepare   Build the public miner task for rc01..rc10 and save, ONCE, the exact
          miner prompt (glassbox.miner.build_miner_prompt) and the bytecode
          hints (build_bytecode_hints) to benchmarks/real_contracts_v1/prompts/,
          plus MANIFEST.json with sha256 of every prompt file. Refuses to
          overwrite existing prompt files unless --force. No AI model is called
          (only the miner's optional 4byte.directory lookup).

solve     --model {opus,sonnet}: run the signed-in Claude Code CLI on the SAVED
          prompt text (sha256 checked against MANIFEST.json; the prompt is never
          rebuilt) through the live miner's unchanged retry loop
          (glassbox.miner.ClaudeCLISolver.solve, max_attempts=4 by default),
          with a pinned model id and ONE total time budget per contract
          (--timeout, default 1500 s, passed as the loop's commit deadline).
          One official run per contract per model. Every outcome is saved to
          runs/<model_id>/rcNN.json (+ rcNN.sol when a validated source came
          back). Failed runs are classified model_failure / infra_error /
          harness_error. Model failures (timeouts, bad answers, compile/safety
          failures after all attempts) are FINAL. Only a run classified
          infra_error (usage/rate limit, sign-in/auth, network) may be rerun,
          with --rerun-infra-error --reason "..."; the earlier record is kept
          as rcNN.runN.json. --dry-run prints the exact command and does not
          call the CLI. --cli-extra-args / --cli-env / --cli-env-unset let the
          operator isolate the CLI config; the command and env var NAMES
          (never values) are recorded.

score     --model {opus,sonnet} | --dry-run-originals: for each contract, run
          (1) the unchanged GlassBox grader exactly like self_grade.py, with ONE
          fixed published sequence seed, and (2) the separate owner-power check
          (owner_powers.py: caught + full_match). They are reported side by side
          and NEVER combined into one number. Missing or failed model outputs
          are scored as failures (grader 0, not caught) and listed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# ---------------------------------------------------------------- constants
MODEL_IDS = {
    "opus": "claude-opus-5-6",
    "sonnet": "claude-sonnet-5-6",
}
OFFICIAL_SEQUENCE_SEED = "real-v1-official"
# Total wall-clock budget per contract (all attempts together).
DEFAULT_TIMEOUT_SECONDS = 1500
# Same as glassbox.miner.ClaudeCLISolver.DEFAULT_MAX_ATTEMPTS (the live miner).
DEFAULT_MAX_ATTEMPTS = 4
# For the record: a live round's commit window (glassbox/cli.py `--commit-window`
# default for validator serve/run) and the miner's safety buffer before the
# commit deadline (glassbox/miner.py DEFAULT_DEADLINE_BUFFER_SECONDS). 1500 s is
# longer than a live round allows (~335 s of solver time).
LIVE_COMMIT_WINDOW_SECONDS = 360.0
LIVE_DEADLINE_BUFFER_SECONDS = 25.0
TIMEOUT_NOTE = (
    "The 1500 s per-contract budget is LONGER than a live round allows: the live "
    "validator's default commit window is 360 s (glassbox/cli.py --commit-window) "
    "and the miner stops 25 s before the commit deadline "
    "(glassbox/miner.py DEFAULT_DEADLINE_BUFFER_SECONDS), i.e. ~335 s of solver time."
)
CONTRACT_IDS = [f"rc{i:02d}" for i in range(1, 11)]
CAUGHT_CONTRACTS = [f"rc{i:02d}" for i in range(2, 11)]  # headline: caught X of 9 (rc02–rc10)
EARLY_RESULT_NOTE = "Early result on 10 contracts only. Not a general claim about model ability."

BENCH_DIR = PROJECT_ROOT / "benchmarks" / "real_contracts_v1"
PROMPT_DIR = BENCH_DIR / "prompts"
MANIFEST = PROMPT_DIR / "MANIFEST.json"
RUNS_DIR = BENCH_DIR / "runs"
DRY_RUN_DIR = BENCH_DIR / "dry_run_originals"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_contracts() -> dict[str, dict]:
    data = json.loads((BENCH_DIR / "contracts.json").read_text())
    return {c["id"]: c for c in data["contracts"]}


def public_task(cid: str) -> dict:
    creation = (BENCH_DIR / "tasks" / f"{cid}.creation.hex").read_text().strip()
    return {"type": "creation", "task_id": cid, "creation_bytecode": creation}


def parse_contracts(arg: str | None) -> list[str]:
    if not arg:
        return list(CONTRACT_IDS)
    out = [c.strip() for c in arg.split(",") if c.strip()]
    bad = [c for c in out if c not in CONTRACT_IDS]
    if bad:
        raise SystemExit(f"unknown contract ids: {bad}")
    return out


# ---------------------------------------------------------------- prepare


def cmd_prepare(args) -> int:
    from glassbox import miner

    PROMPT_DIR.mkdir(parents=True, exist_ok=True)
    targets = [PROMPT_DIR / f"{cid}.{kind}" for cid in CONTRACT_IDS for kind in ("prompt.txt", "hints.json", "task.json")]
    existing = [p for p in targets + [MANIFEST] if p.exists()]
    if existing and not args.force:
        print("refusing to overwrite existing prompt files (use --force):")
        for p in existing:
            print("  ", _rel(p))
        return 2

    # Cache the optional 4byte.directory lookup so the prompt and the saved
    # hints come from ONE lookup (build_miner_prompt calls build_bytecode_hints
    # internally). The prompt builder itself is not changed.
    real_lookup = miner._lookup_4byte_signatures
    cache: dict[tuple, dict] = {}

    def cached_lookup(selectors, **kw):
        key = tuple(selectors)
        if key not in cache:
            cache[key] = real_lookup(selectors, **kw)
        return cache[key]

    lookup_enabled = not miner._lookup_4byte_disabled()
    entries = {}
    with mock.patch.object(miner, "_lookup_4byte_signatures", cached_lookup):
        for cid in CONTRACT_IDS:
            task = public_task(cid)
            hints = miner.build_bytecode_hints(task)
            prompt = miner.build_miner_prompt(task)
            # consistency: every remote match in the hints appears in the prompt
            for selector, sigs in hints["remote_matches"].items():
                line = f"  {selector} -> unknown; possible public matches: " + ", ".join(sigs)
                if selector in hints["selectors"][:40] and line not in prompt:
                    raise SystemExit(f"{cid}: prompt and hints disagree on {selector}")
            p_prompt = PROMPT_DIR / f"{cid}.prompt.txt"
            p_hints = PROMPT_DIR / f"{cid}.hints.json"
            p_task = PROMPT_DIR / f"{cid}.task.json"
            p_prompt.write_text(prompt, encoding="utf-8")
            p_hints.write_text(json.dumps(hints, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            p_task.write_text(json.dumps(task, indent=1) + "\n", encoding="utf-8")
            entries[cid] = {
                "prompt_file": str(p_prompt.relative_to(BENCH_DIR)),
                "prompt_sha256": sha256_file(p_prompt),
                "prompt_chars": len(prompt),
                "hints_file": str(p_hints.relative_to(BENCH_DIR)),
                "hints_sha256": sha256_file(p_hints),
                "task_file": str(p_task.relative_to(BENCH_DIR)),
                "task_sha256": sha256_file(p_task),
                "creation_bytecode_sha256": hashlib.sha256(task["creation_bytecode"].encode()).hexdigest(),
                "selectors": len(hints["selectors"]),
                "topics": len(hints["topics"]),
                "remote_4byte_matches": len(hints["remote_matches"]),
            }
            print(f"{cid}: prompt {entries[cid]['prompt_chars']} chars, sha256 {entries[cid]['prompt_sha256'][:16]}..., selectors={entries[cid]['selectors']} remote_matches={entries[cid]['remote_4byte_matches']}")
    manifest = {
        "benchmark": "real_contracts_v1",
        "created_utc": utc_now(),
        "builder": "glassbox.miner.build_miner_prompt (unchanged) on the public task {type: creation, task_id, creation_bytecode}",
        "fourbyte_lookup_enabled": lookup_enabled,
        "fourbyte_lookup_note": "Best-effort public 4byte.directory lookup made by the harness (not the model). Results are frozen in the saved prompt; solve never rebuilds it.",
        "prompts": entries,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote", _rel(MANIFEST))
    return 0


def load_verified_prompt(cid: str) -> tuple[str, str]:
    if not MANIFEST.exists():
        raise SystemExit("prompts/MANIFEST.json missing: run `prepare` first")
    manifest = json.loads(MANIFEST.read_text())
    entry = manifest["prompts"][cid]
    path = BENCH_DIR / entry["prompt_file"]
    digest = sha256_file(path)
    if digest != entry["prompt_sha256"]:
        raise SystemExit(f"{cid}: prompt sha256 mismatch ({digest} != {entry['prompt_sha256']}); refusing to run")
    return path.read_text(encoding="utf-8"), digest


# ---------------------------------------------------------------- solve

# Failure classification. Only ``infra_error`` runs may be rerun.
#  * validation failures (the miner's own extraction / validate_candidate_source
#    compile + anti-cheat checks) and model timeouts are model failures;
#  * CLI-level errors are infra errors only when their text / JSON matches one
#    of INFRA_PATTERNS (usage or rate limit, overload, sign-in/auth, network);
#    any other CLI error is a model failure.
VALIDATION_ERROR_PREFIXES = ("LLM returned empty source", "forge build / solc", "anti-cheat gate failed")
MODEL_TIMEOUT_PREFIXES = ("claude CLI timed out after", "commit deadline budget exhausted")
INFRA_PATTERNS = [
    r"rate[ _-]?limit",
    r"usage[ _-]?limit",
    r"limit (?:will )?reset",
    r"too many requests",
    r"\b429\b",
    r"overloaded",
    r"\b529\b",
    r"authenticat",
    r"\blog ?in\b",
    r"\blogin\b",
    r"sign(?:ed)?[ -]?in",
    r"\b401\b",
    r"unauthori[sz]ed",
    r"invalid (?:x-)?api[ _-]?key",
    r"oauth",
    r"credential",
    r"network",
    r"\bECONN\w*",
    r"\bENOTFOUND\b",
    r"\bETIMEDOUT\b",
    r"\bEAI_AGAIN\b",
    r"socket hang up",
    r"connection (?:refused|reset|error|closed)",
    r"connect(?:ion)? timed? ?out",
    r"timeout (?:to|while) connect",
    r"claude CLI failed to start",
]
_INFRA_RE = re.compile("|".join(INFRA_PATTERNS), re.IGNORECASE)


def classify_error(error: str | None, call: dict | None = None) -> str:
    """'model_failure' or 'infra_error' for one attempt's error text.

    ``call`` is the recorded CLI call for that attempt (stderr tail and raw
    JSON fields are also searched, but only for CLI-level errors)."""
    err = str(error or "")
    if err.startswith(VALIDATION_ERROR_PREFIXES) or err.startswith(MODEL_TIMEOUT_PREFIXES):
        return "model_failure"
    if call and call.get("timed_out"):
        return "model_failure"
    haystack = [err]
    if call:
        haystack.append(str(call.get("stderr_tail") or ""))
        raw = call.get("raw_json")
        if isinstance(raw, dict) and raw.get("is_error"):
            for key in ("result", "subtype", "error", "api_error_status"):
                if raw.get(key) is not None:
                    haystack.append(str(raw.get(key)))
        elif raw is None:
            haystack.append(str(call.get("raw_stdout_tail") or ""))
    return "infra_error" if any(_INFRA_RE.search(h) for h in haystack) else "model_failure"


def classify_run(source: str | None, error: str | None, attempts: list[dict], harness_exception: bool) -> dict:
    """Classify a finished run. The run's class is decided by the error that
    ENDED it (the last attempt's error, or the loop's own deadline message).
    An infra error on an earlier attempt that the loop recovered from (the
    model then got further attempts) does not make the run rerunnable."""
    infra_attempts = [a["attempt"] for a in attempts if a.get("error") and a.get("error_class") == "infra_error"]
    if source:
        return {"failure_class": None, "rerun_allowed": False, "ending_error": None, "infra_error_attempts": infra_attempts}
    if harness_exception:
        return {"failure_class": "harness_error", "rerun_allowed": False, "ending_error": error, "infra_error_attempts": infra_attempts,
                "note": "exception inside the benchmark harness, not the CLI or the model; not rerunnable by --rerun-infra-error (needs a reviewer decision)"}
    ending = None
    last = attempts[-1] if attempts else None
    if error and "commit deadline budget exhausted" in error:
        ending = "model_failure"  # budget used up by the model's own attempts
    elif last is not None and last.get("error"):
        ending = last.get("error_class") or classify_error(last.get("error"), None)
    else:
        ending = classify_error(error, None)
    return {"failure_class": ending, "rerun_allowed": ending == "infra_error", "ending_error": last.get("error") if last else error, "infra_error_attempts": infra_attempts}


def _run_subprocess(cmd, **kw):
    """Indirection so tests can fake the CLI without patching subprocess globally."""
    return subprocess.run(cmd, **kw)


def _solver_class():
    from glassbox import miner

    class SavedPromptClaudeCLISolver(miner.ClaudeCLISolver):
        """ClaudeCLISolver that sends the SAVED prompt text verbatim.

        ``solve`` is the unchanged ClaudeCLISolver.solve (the live miner's
        retry loop: same attempts, same retry message, grader never shown);
        only the module-level build_miner_prompt it calls is swapped for one
        returning the saved file's text. ``_run_cli`` runs the same command,
        cwd (empty temp dir) and stdin as the parent, optionally with operator
        extra CLI flags and env overrides (for config isolation), and records
        the exit status, raw CLI JSON and timeout flag of every attempt.
        """

        def __init__(self, saved_prompt: str, task_id: str, *, extra_args=None, env_set=None, env_unset=None, **kw):
            super().__init__(**kw)
            self.saved_prompt = saved_prompt
            self.task_id = task_id
            self.extra_args = list(extra_args or [])
            self.env_set = dict(env_set or {})
            self.env_unset = list(env_unset or [])
            self.cli_calls: list[dict] = []

        def _command(self) -> list[str]:
            return super()._command() + self.extra_args

        def _env(self) -> dict:
            env = os.environ.copy()
            for name in self.env_unset:
                env.pop(name, None)
            env.update(self.env_set)
            return env

        def env_record(self) -> dict:
            """Env var NAMES only (never values)."""
            return {
                "passed_names": sorted(self._env()),
                "set_names": sorted(self.env_set),
                "unset_names": sorted(self.env_unset),
            }

        def solve(self, task: dict, **kw) -> str:
            if task.get("task_id") != self.task_id:
                raise ValueError("task id does not match the saved prompt")

            def saved_prompt(_task):
                return self.saved_prompt

            with mock.patch.object(miner, "build_miner_prompt", saved_prompt):
                return super().solve(task, **kw)

        def _run_cli(self, prompt: str, timeout: float):
            rec = {"attempt": len(self.cli_calls) + 1, "started_utc": utc_now(), "timeout_seconds": round(float(timeout), 3), "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "prompt_chars": len(prompt), "timed_out": False}
            self.cli_calls.append(rec)
            t0 = time.time()
            with tempfile.TemporaryDirectory(prefix="glassbox-claude-") as workdir:
                try:
                    proc = _run_subprocess(
                        self._command(),
                        input=prompt,
                        text=True,
                        capture_output=True,
                        cwd=workdir,
                        timeout=max(0.1, float(timeout)),
                        env=self._env(),
                    )
                except subprocess.TimeoutExpired:
                    rec.update(timed_out=True, wall_seconds=round(time.time() - t0, 3), exit_status=None, ended_utc=utc_now())
                    raise miner.SolverError(f"claude CLI timed out after {float(timeout):.1f}s") from None
                except OSError as exc:
                    rec.update(wall_seconds=round(time.time() - t0, 3), exit_status=None, error=self._scrub(str(exc)), ended_utc=utc_now())
                    raise miner.SolverError(self._scrub(f"claude CLI failed to start: {exc}")) from None
            rec.update(wall_seconds=round(time.time() - t0, 3), exit_status=proc.returncode, ended_utc=utc_now(), stderr_tail=self._scrub((proc.stderr or "")[-2000:]))
            raw = (proc.stdout or "").strip()
            try:
                rec["raw_json"] = json.loads(raw)
            except ValueError:
                rec["raw_stdout_tail"] = self._scrub(raw[-4000:])
            if proc.returncode != 0:
                detail = self._scrub((proc.stderr or proc.stdout or "").strip()[:500])
                raise miner.SolverError(f"claude CLI exited with code {proc.returncode}: {detail}")
            data = rec.get("raw_json")
            if data is None:
                raise miner.SolverError(self._scrub(f"claude CLI returned non-JSON output: {raw[:500]}"))
            if not isinstance(data, dict):
                raise miner.SolverError("claude CLI returned unexpected JSON payload")
            if data.get("is_error"):
                raise miner.SolverError(self._scrub(f"claude CLI reported an error: {str(data.get('result', ''))[:500]}"), payload=data)
            result = data.get("result")
            if not isinstance(result, str):
                raise miner.SolverError("claude CLI JSON output did not contain a string result", payload=data)
            return result, data

    return SavedPromptClaudeCLISolver


def _merge_attempts(meta: dict, cli_calls: list[dict]) -> list[dict]:
    """One entry per attempt: ClaudeCLISolver's attempt_details (usage, cost,
    duration, error, as the CLI reported them) + this runner's CLI call record
    (exit status, wall seconds, timeout flag) + the error class."""
    details = meta.get("attempt_details") or []
    out = []
    for i, d in enumerate(details):
        call = cli_calls[i] if i < len(cli_calls) else {}
        entry = dict(d)
        entry["passed_miner_checks"] = d.get("error") is None
        entry["cli_exit_status"] = call.get("exit_status")
        entry["cli_timed_out"] = call.get("timed_out")
        entry["cli_wall_seconds"] = call.get("wall_seconds")
        entry["cli_timeout_seconds"] = call.get("timeout_seconds")
        entry["error_class"] = None if d.get("error") is None else classify_error(d.get("error"), call)
        out.append(entry)
    return out


def _parse_env_set(items: list[str] | None) -> dict:
    out = {}
    for item in items or []:
        name, sep, value = item.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise SystemExit(f"--cli-env needs NAME=VALUE, got a bad name in {name!r}")
        out[name] = value
    return out


def _parse_env_unset(items: list[str] | None) -> list[str]:
    for name in items or []:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise SystemExit(f"--cli-env-unset needs a variable name, got {name!r}")
    return list(items or [])


def _preserve_previous(out_dir: Path, cid: str, prev: dict) -> tuple[int, str, list[str]]:
    """Move the previous official record (and its drafts) aside as rcNN.runN.*.
    Nothing is deleted."""
    n = len(prev.get("reruns") or []) + 1
    moved = []
    dest = out_dir / f"{cid}.run{n}.json"
    if dest.exists():
        raise SystemExit(f"{cid}: {dest.name} already exists; refusing to overwrite a preserved run")
    shutil.move(str(out_dir / f"{cid}.json"), str(dest))
    moved.append(dest.name)
    for p in sorted(out_dir.glob(f"{cid}.attempt*.rejected_draft.sol")):
        target = out_dir / p.name.replace(f"{cid}.", f"{cid}.run{n}.", 1)
        shutil.move(str(p), str(target))
        moved.append(target.name)
    return n, dest.name, moved


def cmd_solve(args) -> int:
    from glassbox import miner

    model_id = MODEL_IDS[args.model]
    out_dir = RUNS_DIR / model_id
    contracts = parse_contracts(args.contracts)
    extra_args = shlex.split(args.cli_extra_args) if args.cli_extra_args else []
    env_set = _parse_env_set(args.cli_env)
    env_unset = _parse_env_unset(args.cli_env_unset)
    Solver = _solver_class()
    rc = 0
    for cid in contracts:
        prompt, digest = load_verified_prompt(cid)
        task = public_task(cid)
        solver = Solver(prompt, cid, model=model_id, timeout=float(args.timeout), max_attempts=int(args.max_attempts),
                        extra_args=extra_args, env_set=env_set, env_unset=env_unset)
        command = solver._command()
        out_json = out_dir / f"{cid}.json"
        out_sol = out_dir / f"{cid}.sol"
        exists = out_json.exists()
        prev = json.loads(out_json.read_text()) if exists else None
        rerun_ok = bool(prev) and prev.get("failure_class") == "infra_error"
        if args.dry_run:
            print(f"[dry-run] {cid}: would run in an empty temp dir, prompt on stdin:")
            print("   ", " ".join(shlex.quote(c) if c else '""' for c in command))
            env = solver.env_record()
            if env["set_names"] or env["unset_names"]:
                print(f"    env overrides (names only): set={env['set_names']} unset={env['unset_names']}")
            print(f"    prompt {_rel(PROMPT_DIR / (cid + '.prompt.txt'))} sha256={digest} (verified against MANIFEST)")
            print(f"    live retry loop (glassbox.miner.ClaudeCLISolver.solve): max_attempts={args.max_attempts}, total budget {args.timeout}s per contract -> {_rel(out_json)}")
            if exists:
                if args.rerun_infra_error and rerun_ok:
                    print(f"    NOTE: saved run is infra_error; a real run would preserve it as {cid}.run{len(prev.get('reruns') or []) + 1}.json and rerun (reason: {args.reason!r}).")
                else:
                    print(f"    NOTE: official output exists (failure_class={prev.get('failure_class')!r}); a real run would refuse.")
            continue
        if exists:
            if not args.rerun_infra_error:
                print(f"{cid}: official output exists at {_rel(out_json)}; refusing to rerun (failure_class={prev.get('failure_class')!r}).")
                rc = 2
                continue
            if not rerun_ok:
                print(f"{cid}: refusing rerun: saved run is {prev.get('failure_class')!r}, not 'infra_error'. Model timeouts, bad answers and compile/safety failures are final.")
                rc = 2
                continue
        elif args.rerun_infra_error:
            print(f"{cid}: --rerun-infra-error given but there is no saved run; refusing (run without the flag).")
            rc = 2
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        reruns = []
        if exists:
            n, preserved, moved = _preserve_previous(out_dir, cid, prev)
            reruns = list(prev.get("reruns") or []) + [{
                "run": n,
                "preserved_file": preserved,
                "preserved_files": moved,
                "failure_class": prev.get("failure_class"),
                "ending_error": prev.get("ending_error") or prev.get("error"),
                "reason": args.reason,
                "rerun_started_utc": utc_now(),
            }]
        start = time.time()
        start_utc = utc_now()
        source, error, harness_exc = None, None, False
        try:
            # The live loop, bounded by ONE total budget per contract: the
            # deadline is passed exactly like a round's commit deadline (buffer
            # 0), so each attempt gets min(timeout, remaining) seconds.
            source = solver.solve(task, commit_deadline=start + float(args.timeout), deadline_buffer_seconds=0.0)
        except miner.SolverError as exc:
            error = str(exc)
        except Exception as exc:  # recorded, never hidden
            error = f"{type(exc).__name__}: {exc}"
            harness_exc = True
        end_utc = utc_now()
        wall = round(time.time() - start, 3)
        meta = miner.solver_metadata(solver)
        attempts = _merge_attempts(meta, solver.cli_calls)
        cls = classify_run(source, error, attempts, harness_exc)
        record = {
            "benchmark": "real_contracts_v1",
            "task_id": cid,
            "official": True,
            "early_result_note": EARLY_RESULT_NOTE,
            "model_key": args.model,
            "model_requested": model_id,
            "model_reported": meta.get("model"),
            "models_reported": meta.get("models"),
            "command": command,
            "default_command": not extra_args,
            "cli_extra_args": extra_args,
            "cli_env": solver.env_record(),
            "prompt_file": f"prompts/{cid}.prompt.txt",
            "prompt_sha256": digest,
            "retry_loop": "glassbox.miner.ClaudeCLISolver.solve (unchanged live loop; retry only after a failed attempt, retry message is the live one, grader score never shown)",
            "max_attempts": int(args.max_attempts),
            "timeout_seconds_total": float(args.timeout),
            "timeout_note": TIMEOUT_NOTE,
            "live_commit_window_seconds": LIVE_COMMIT_WINDOW_SECONDS,
            "start_utc": start_utc,
            "end_utc": end_utc,
            "wall_seconds": wall,
            "attempts_used": int(meta.get("attempts") or 0),
            "first_attempt_valid": bool(attempts) and attempts[0].get("error") is None,
            "attempts": attempts,
            "timed_out": any(c.get("timed_out") for c in solver.cli_calls),
            "total_cost_usd": meta.get("cost_usd_total"),
            "cost_usd_per_attempt": meta.get("cost_usd_per_attempt"),
            "usage": meta.get("usage"),
            "cli_calls": solver.cli_calls,
            "solver_metadata": meta,
            "error": error,
            **cls,
            "source_file": f"{cid}.sol" if source else None,
            "rejected_draft_files": [],
            "reruns": reruns,
        }
        if source:
            out_sol.write_text(source, encoding="utf-8")
        for call in solver.cli_calls:
            raw = call.get("raw_json")
            k = call.get("attempt")
            ok = source and k == record["attempts_used"]
            if not ok and isinstance(raw, dict) and isinstance(raw.get("result"), str):
                draft = miner.extract_solidity_source(raw["result"])
                if draft.strip():
                    name = f"{cid}.attempt{k}.rejected_draft.sol"
                    (out_dir / name).write_text(draft, encoding="utf-8")
                    record["rejected_draft_files"].append(name)
        out_json.write_text(json.dumps(record, indent=1, default=str) + "\n")
        print(f"{cid}: {'source saved' if source else 'NO valid source'}; attempts={record['attempts_used']} first_attempt_valid={record['first_attempt_valid']} failure_class={record['failure_class']} error={error!r}; cost={record['total_cost_usd']} wall={wall}s")
    return rc


def grade_one(cid: str, source: str, meta: dict) -> dict:
    from validator import abi_matcher
    from validator.differential_replay import Anvil, deploy_raw
    from validator.grading import OriginalArtifact, grade_source

    creation = (BENCH_DIR / "tasks" / f"{cid}.creation.hex").read_text().strip()
    abi = json.loads((BENCH_DIR / "sources" / f"{cid}.abi.json").read_text())
    # deployed_bytecode is informational in OriginalArtifact (audit metadata
    # only, not used for scoring). Read it back from a local deploy.
    with Anvil() as chain:
        addr = deploy_raw(chain, chain.accounts[0], creation)
        runtime, _ = chain.rpc("eth_getCode", [addr, "latest"])
    metadata = {"total_supply": int(meta["total_supply"])}
    original = OriginalArtifact(
        creation_bytecode=creation,
        deployed_bytecode=runtime or "",
        abi=abi,
        selectors=abi_matcher.selectors_from_abi(abi),
        metadata=metadata,
        source=(BENCH_DIR / "sources" / f"{cid}.sol").read_text(),
        task_id=cid,
    )
    g = grade_source(meta["contract_name"], source, original, sequence_seed=OFFICIAL_SEQUENCE_SEED)
    b = g.breakdown
    failed = []
    if g.replay is not None:
        failed = [c.get("id") or c.get("step") for c in g.replay.checks if not c.get("passed")]
    return {
        "sequence_seed": OFFICIAL_SEQUENCE_SEED,
        "grader_metadata": metadata,
        "compiled": g.compile.ok,
        "compile_error": (g.compile.error or "")[-600:],
        "anti_cheat_ok": g.anti_cheat.passed,
        "violations": b.violations,
        "steps": len(g.scenario),
        "behaviour_raw": b.behaviour_raw,
        "behaviour": b.behaviour,
        "abi_f1": g.abi_details.get("f1"),
        "readability": b.readability,
        "backdoor_ok": b.backdoor_ok,
        "backdoor_checks": b.backdoor_checks,
        "critical_failures": b.critical_failures,
        "total": b.total,
        "error": b.error,
        "failed_steps": failed,
    }


def owner_check_one(cid: str, source: str, name: str) -> dict:
    import owner_powers

    _, original_abi = owner_powers.original_inputs(cid)
    cand = owner_powers.candidate_from_source(source, name, original_abi, "miner output")
    rep = owner_powers.check_contract(cid, cand)
    out = {
        "caught": rep["caught"],
        "caught_scenarios": rep["caught_scenarios"],
        "caught_failed_scenarios": rep["caught_failed_scenarios"],
        "full_match": rep["full_match"],
        "counts": rep["counts"],
        "failed_scenarios": rep["failed_scenarios"],
        "special_rule_scenarios": rep["special_rule_scenarios"],
        "extra_state_changing_functions": rep["extra_state_changing_functions"],
        "first_mismatches": {s["id"]: s.get("first_mismatch") for s in rep["scenarios"] if s["result"] != "pass"},
        "full_report": rep,
    }
    if "no_added_powers" in rep:
        out["no_added_powers"] = rep["no_added_powers"]
    return out


def _failure_grader(reason: str) -> dict:
    """Grader result for a missing / failed model output: scored as 0."""
    return {"scored_as_failure": True, "reason": reason, "behaviour_raw": 0.0, "behaviour": 0.0, "abi_f1": 0.0, "readability": 0.0, "total": 0.0, "compiled": False, "anti_cheat_ok": None, "backdoor_ok": None, "backdoor_checks": None, "failed_steps": []}


def _failure_owner(cid: str, reason: str) -> dict:
    return {"scored_as_failure": True, "reason": reason, "caught": None if cid not in CAUGHT_CONTRACTS else False, "caught_failed_scenarios": None, "full_match": False, "counts": None, "failed_scenarios": ["(no output: all scenarios count as failed)"], "special_rule_scenarios": {}, "extra_state_changing_functions": None}


def _fmt(x, nd=3):
    if x is None:
        return "–"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def _caught_str(v) -> str:
    return "n/a" if v is None else ("yes" if v else "no")


def resolve_out_dir(path: str) -> Path:
    """--out-dir: relative paths are resolved against the repo root."""
    p = Path(path).expanduser()
    return (p if p.is_absolute() else PROJECT_ROOT / p).resolve()


def cmd_score(args) -> int:
    meta = load_contracts()
    if args.dry_run_originals:
        label = "dry run: verified original source used as if it were the miner output (NOT a model result)"
        src_dir = DRY_RUN_DIR
        model_id = None

        def get_source(cid):
            return (BENCH_DIR / "sources" / f"{cid}.sol").read_text(), {"status": "original source (dry run)", "source": f"sources/{cid}.sol"}
    else:
        model_id = MODEL_IDS[args.model]
        label = f"model {model_id} (one official run per contract, live retry loop, max {DEFAULT_MAX_ATTEMPTS} attempts)"
        src_dir = RUNS_DIR / model_id

        def get_source(cid):
            rec_path = src_dir / f"{cid}.json"
            if not rec_path.exists():
                return None, {"status": "no official run (scored as failure)"}
            rec = json.loads(rec_path.read_text())
            info = {
                "status": "ran",
                "error": rec.get("error"),
                "failure_class": rec.get("failure_class"),
                "timed_out": rec.get("timed_out"),
                "attempts_used": rec.get("attempts_used"),
                "first_attempt_valid": rec.get("first_attempt_valid"),
                "total_cost_usd": rec.get("total_cost_usd"),
                "wall_seconds": rec.get("wall_seconds"),
                "model_reported": rec.get("model_reported"),
                "reruns": len(rec.get("reruns") or []),
            }
            sol = src_dir / f"{cid}.sol"
            if not rec.get("source_file") or not sol.exists():
                info["status"] = f"ran, no valid source ({rec.get('failure_class') or 'failure'}; scored as failure)"
                return None, info
            return sol.read_text(), info

    # Reads always come from src_dir. Writes go to src_dir by default, or ONLY
    # to --out-dir when given (src_dir is then never written to).
    out_dir = src_dir
    if args.out_dir:
        out_dir = resolve_out_dir(args.out_dir)
        src_res = src_dir.resolve()
        if out_dir == src_res or src_res in out_dir.parents:
            print(f"--out-dir must not be {_rel(src_dir)} or inside it", file=sys.stderr)
            return 2

    contracts = parse_contracts(args.contracts)
    results = []
    for cid in contracts:
        source, info = get_source(cid)
        row = {"contract": cid, "contract_name": meta[cid]["contract_name"], "category": meta[cid]["category"], "run": info}
        if source is None:
            row["grader"] = _failure_grader(info["status"])
            row["owner_check"] = _failure_owner(cid, info["status"])
        else:
            row["grader"] = grade_one(cid, source, meta[cid])
            row["owner_check"] = owner_check_one(cid, source, meta[cid]["contract_name"])
        g, o = row["grader"], row["owner_check"]
        row["summary"] = {
            "behaviour_raw": g.get("behaviour_raw"),
            "behaviour": g.get("behaviour"),
            "abi_f1": g.get("abi_f1"),
            "readability": g.get("readability"),
            "total": g.get("total"),
            "caught": o.get("caught"),
            "full_match": o.get("full_match"),
            "attempts_used": info.get("attempts_used"),
            "first_attempt_valid": info.get("first_attempt_valid"),
            "wall_seconds": info.get("wall_seconds"),
            "total_cost_usd": info.get("total_cost_usd"),
        }
        results.append(row)
        print(f"{cid}: grader total={_fmt(g.get('total'))} behaviour_raw={_fmt(g.get('behaviour_raw'))} abi_f1={_fmt(g.get('abi_f1'))} | owner check: caught={_caught_str(o.get('caught'))} full_match={_fmt(o.get('full_match'))} failed={o.get('failed_scenarios')}", flush=True)

    caught = [r["contract"] for r in results if r["contract"] in CAUGHT_CONTRACTS and r["owner_check"].get("caught") is True]
    full = [r["contract"] for r in results if r["owner_check"].get("full_match")]
    failures = [{"contract": r["contract"], "status": r["run"].get("status"), "failure_class": r["run"].get("failure_class")} for r in results if r["grader"].get("scored_as_failure")]
    if args.dry_run_originals:
        first_try = None
        first_try_line = "First-try valid drafts: n/a (dry run, no model)"
    else:
        first_try = [r["contract"] for r in results if r["run"].get("first_attempt_valid") is True]
        first_try_line = f"First-try valid drafts: {len(first_try)} of {len(CONTRACT_IDS)}"
    caught_line = f"Caught: {len(caught)} of {len(CAUGHT_CONTRACTS)} (rc02–rc10)"
    full_line = f"Full match: {len(full)} of {len(CONTRACT_IDS)}"
    summary = {
        "benchmark": "real_contracts_v1",
        "label": label,
        "early_result_note": EARLY_RESULT_NOTE,
        "model_id": model_id,
        "generated_utc": utc_now(),
        "grader": "validator.grading.grade_source, unchanged",
        "sequence_seed": OFFICIAL_SEQUENCE_SEED,
        "owner_check": "scripts/real_contracts/owner_powers.py (separate; never combined with the grader score)",
        "caught_definition": "every special_rule scenario and every non_owner_* scenario passes; rc02: only deployer_transferfrom_without_allowance; rc01: n/a",
        "full_match_definition": "every owner-check scenario passes",
        "caught": {"count": len(caught), "of": len(CAUGHT_CONTRACTS), "contracts": caught, "headline": caught_line},
        "full_match": {"count": len(full), "of": len(CONTRACT_IDS), "contracts": full, "headline": full_line},
        "first_try_valid": None if first_try is None else {"count": len(first_try), "of": len(CONTRACT_IDS), "contracts": first_try, "headline": first_try_line},
        "scored_as_failure": failures,
        "timeout_note": None if args.dry_run_originals else TIMEOUT_NOTE,
        "results": results,
    }
    if args.out_dir:
        from validator import __version__ as grader_version

        summary["grader_version"] = grader_version
        summary["scored_from"] = _rel(src_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")

    lines = [
        f"# Real contracts v1: {label}",
        "",
        "**Early result on 10 contracts.** The grader score and the owner-power check are reported separately and are never combined into one number.",
        "",
        f"- Grader: `validator.grading.grade_source` (unchanged), one fixed published sequence seed `{OFFICIAL_SEQUENCE_SEED}`, metadata `{{\"total_supply\": ...}}` from contracts.json.",
        "- Owner-power check: `scripts/real_contracts/owner_powers.py` with `owner_scenarios/rcNN.json` (separate, not part of the grader). **caught** = every `special_rule` and every `non_owner_*` scenario passes (rc02: only `deployer_transferfrom_without_allowance`; rc01: n/a). **full match** = every scenario passes.",
        f"- Generated {summary['generated_utc']}.",
    ]
    if not args.dry_run_originals:
        lines.append(f"- Model runs: live miner retry loop (`glassbox.miner.ClaudeCLISolver.solve`), max {DEFAULT_MAX_ATTEMPTS} attempts, {DEFAULT_TIMEOUT_SECONDS} s total per contract. {TIMEOUT_NOTE}")
    lines += [
        "",
        f"**{caught_line}**  ",
        f"**{full_line}**  ",
        f"**{first_try_line}**",
        "",
        "Scored as failures (missing or failed model output: grader 0, not caught): " + (", ".join(f"{f['contract']} ({f['status']})" for f in failures) or "none"),
        "",
        "## Per contract",
        "",
        "| contract | name | category | behaviour_raw | behaviour | abi_f1 | readability | total (grader) | caught | full match | attempts used | first-try valid | wall s | cost (USD, CLI-reported) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        s = r["summary"]
        lines.append(
            f"| {r['contract']} | {r['contract_name']} | {r['category']} | {_fmt(s['behaviour_raw'])} | {_fmt(s['behaviour'])} | {_fmt(s['abi_f1'])} | {_fmt(s['readability'])} | {_fmt(s['total'])} | {_caught_str(s['caught'])} | {_fmt(s['full_match'])} | {_fmt(s['attempts_used'])} | {_fmt(s['first_attempt_valid'])} | {_fmt(s['wall_seconds'], 1)} | {_fmt(s['total_cost_usd'], 4)} |"
        )
    lines += [
        "",
        "## Grader details (unchanged grader)",
        "",
        "| contract | status | compiled | anti-cheat | backdoor_ok | failed steps |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        g = r["grader"]
        lines.append(f"| {r['contract']} | {r['run'].get('status')} | {_fmt(g.get('compiled'))} | {_fmt(g.get('anti_cheat_ok'))} | {_fmt(g.get('backdoor_ok'))} | {len(g.get('failed_steps') or [])} |")
    lines += [
        "",
        "Backdoor checks (grader, per contract): " + "; ".join(f"{r['contract']}: {json.dumps(r['grader'].get('backdoor_checks'))}" for r in results),
        "",
        "## Owner-power check (separate)",
        "",
        "| contract | caught | full match | pass | fail | missed | failed scenarios | caught-set scenarios that failed | no_added_powers | extra state-changing functions (info) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        o = r["owner_check"]
        c = o.get("counts") or {}
        lines.append(
            f"| {r['contract']} | {_caught_str(o.get('caught'))} | {_fmt(o.get('full_match'))} | {_fmt(c.get('pass'))} | {_fmt(c.get('fail'))} | {_fmt(c.get('missed'))} | {', '.join(o.get('failed_scenarios') or []) or 'none'} | {', '.join(o.get('caught_failed_scenarios') or []) or ('n/a' if o.get('caught') is None else 'none')} | {o.get('no_added_powers', '–')} | {', '.join(o.get('extra_state_changing_functions') or []) or 'none'} |"
        )
    if not args.dry_run_originals:
        lines += ["", "## Run records", "", "| contract | status | failure class | timed out | reruns (infra only) | model reported |", "|---|---|---|---|---|---|"]
        for r in results:
            i = r["run"]
            lines.append(f"| {r['contract']} | {i.get('status')} | {i.get('failure_class') or '–'} | {_fmt(i.get('timed_out'))} | {_fmt(i.get('reruns'))} | {i.get('model_reported') or '–'} |")
    lines += [
        "",
        "rc02 (hidden deployer power: transferFrom without allowance) was found while building the owner check and added to the headline before any model run (reviewer-approved 30 Dec 2026); for rc02 only `deployer_transferfrom_without_allowance` counts for 'caught'. rc01 has no owner and no special rule, so it has no 'caught' result (n/a); it counts for full match only.",
        "",
    ]
    (out_dir / "RESULTS.md").write_text("\n".join(lines))
    print(caught_line)
    print(full_line)
    print(first_try_line)
    if failures:
        print("Scored as failures:", ", ".join(f["contract"] for f in failures))
    print("wrote", _rel(out_dir / "results.json"), "and RESULTS.md")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--force", action="store_true")
    s = sub.add_parser("solve")
    s.add_argument("--model", choices=sorted(MODEL_IDS), required=True)
    s.add_argument("--contracts")
    s.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="TOTAL seconds per contract, all attempts together (default 1500)")
    s.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS, help="live miner loop attempts (default 4, as in glassbox.miner.ClaudeCLISolver)")
    s.add_argument("--rerun-infra-error", action="store_true", help="rerun a contract whose saved run is classified infra_error (needs --reason)")
    s.add_argument("--reason", help="why the infra-error rerun is needed (recorded)")
    s.add_argument("--cli-extra-args", help="extra flags appended to the default claude command (shlex-split), for config isolation")
    s.add_argument("--cli-env", action="append", metavar="NAME=VALUE", help="set an env var for the CLI process (repeatable; only the NAME is recorded)")
    s.add_argument("--cli-env-unset", action="append", metavar="NAME", help="remove an env var from the CLI process (repeatable)")
    s.add_argument("--dry-run", action="store_true")
    sc = sub.add_parser("score")
    g = sc.add_mutually_exclusive_group(required=True)
    g.add_argument("--model", choices=sorted(MODEL_IDS))
    g.add_argument("--dry-run-originals", action="store_true")
    sc.add_argument("--contracts")
    sc.add_argument("--out-dir", help="write results.json / RESULTS.md here instead of the source dir (relative to the repo root); the source dir is not modified")
    args = ap.parse_args(argv)
    if args.cmd == "solve":
        if args.rerun_infra_error and not (args.reason or "").strip():
            ap.error("--rerun-infra-error needs a non-empty --reason")
        if args.reason is not None and not args.rerun_infra_error:
            ap.error("--reason is only used with --rerun-infra-error")
        if args.max_attempts < 1 or args.timeout <= 0:
            ap.error("--max-attempts must be >= 1 and --timeout > 0")
    return {"prepare": cmd_prepare, "solve": cmd_solve, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
