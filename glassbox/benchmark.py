"""Local end-to-end AI miner benchmark.

Runs N real commit-reveal rounds through the actual HTTP protocol and isolated
Foundry differential replay pipeline, with no wallet files and no chain access:

* a :class:`~glassbox.validator_node.ValidatorSession` serves a freshly
  generated private contract every round (fresh secret generator seed and
  fresh secret sequence seed per round, generated task mode = live default);
* ephemeral in-memory sr25519 keys are generated for the validator and miner;
* a real :class:`~glassbox.miner.MinerRunner` using the configured solver
  (default ``claude-cli``) fetches ``/round``, solves, commits and reveals
  over signed HTTP;
* after the reveal deadline (or once the miner finishes/fails) the validator
  grades the revealed source with the real grader and produces the full
  post-reveal audit bundle.

Each round's audit bundle is saved as ``round_01.json`` .. ``round_NN.json``
with the per-round solver metadata (backend, model, attempts, elapsed seconds,
errors), and ``summary.json`` records per-round scores, compile/anti-cheat
status, backdoor detection, solver time, Claude-CLI-reported cost/models and
aggregate statistics, plus provenance (benchmark type/label, git HEAD commit,
dirty flag, installed glassbox version, start/finish timestamps).

Failures are reported honestly: a round where the miner does not produce a
valid reveal is recorded with score 0 / no reveal and is never re-rolled.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from validator.compiler import DEFAULT_DIFFICULTY, normalise_difficulty
from validator.generator import generate_task  # noqa: F401  (re-exported for callers/tests)
from validator.grading import PROJECT_ROOT

from .auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from .miner import ClaudeCLISolver, LLMSolver, MinerRunner, solver_metadata
from .validator_node import ValidatorSession, load_task_bundle


def _default_solver_factory(
    *,
    solver_name: str = "claude-cli",
    model: str | None = None,
    claude_bin: str | None = None,
    solver_timeout: float = 300.0,
    max_attempts: int = 4,
    deadline_buffer_seconds: float = 25.0,
):
    def factory(_round_index: int):
        if solver_name == "claude-cli":
            return ClaudeCLISolver(
                claude_bin=claude_bin,
                model=model,
                timeout=solver_timeout,
                max_attempts=max_attempts,
                deadline_buffer_seconds=deadline_buffer_seconds,
            )
        return LLMSolver(
            model=model,
            timeout=solver_timeout,
            max_attempts=max_attempts,
            deadline_buffer_seconds=deadline_buffer_seconds,
        )

    return factory


BENCHMARK_TYPE = "local"
BENCHMARK_LABEL = (
    "LOCAL benchmark: local HTTP validator + isolated Foundry differential replay "
    "on this machine; NOT run through a live Bittensor Testnet subnet/NetUID"
)
COST_NOTE = (
    "cost_usd is the total_cost_usd value reported by the Claude CLI JSON output "
    "(--output-format json), summed exactly as reported; it is an API-equivalent "
    "estimate reported by the CLI, not an invoice. The solver ran through the "
    "locally signed-in Claude Code CLI. null means the CLI did not report a cost."
)
AGGREGATE_DEFINITIONS = {
    "failed_rounds": "rounds without an accepted reveal that compiled and passed anti-cheat, "
    "or with a validator/miner error",
    "compile_failures": "rounds whose revealed source failed to compile",
    "missed_deadlines": "rounds where the solver exhausted its commit-deadline budget, "
    "the solver/CLI timed out, or the commit/reveal was rejected for a passed deadline",
    "no_reveals": "rounds without an accepted reveal",
}


def _git(args: list[str], cwd: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def git_provenance(repo: Path = PROJECT_ROOT) -> dict:
    """Exact HEAD commit and whether tracked files have uncommitted changes.

    Untracked files (including benchmark output) are ignored.
    """
    head = _git(["rev-parse", "HEAD"], repo)
    status = _git(["status", "--porcelain", "--untracked-files=no"], repo)
    return {
        "git_commit": head.strip() if head else None,
        "git_dirty": (bool(status.strip()) if status is not None else None),
    }


def glassbox_version() -> str | None:
    # v0.7.1: prefer the in-repo ``glassbox.__version__`` so newly generated
    # benchmark/summary/audit JSON stamps the code that actually ran. (A stale
    # installed distribution in a shared venv previously shadowed it via
    # importlib.metadata, stamping e.g. "0.6.2" on v0.7.x output.)
    try:
        from . import __version__

        return __version__
    except Exception:
        try:
            from importlib.metadata import version

            return version("glassbox-validator")
        except Exception:  # pragma: no cover - defensive
            return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _missed_deadline(record: dict) -> bool:
    texts = [
        str(record.get("miner_error") or ""),
        str(record.get("commit_status") or ""),
        str(record.get("reveal_status") or ""),
        *[str(e) for e in record.get("solver_errors") or []],
    ]
    needles = ("deadline budget exhausted", "deadline passed", "timed out")
    return any(n in t for t in texts for n in needles)


def _round_failed(record: dict) -> bool:
    return (
        record.get("reveal_status") != "accepted"
        or not record.get("compile_ok")
        or not record.get("anti_cheat_ok")
        or bool(record.get("validator_error"))
        or bool(record.get("miner_error"))
    )


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class BenchmarkAuditError(RuntimeError):
    """Raised when a saved benchmark round audit is incomplete or invalid."""


def _audit_problems(
    *,
    index: int,
    bundle: dict,
    miner_result: dict | None,
    miner_hotkey: str,
) -> list[str]:
    """Validate one saved round audit bundle; return human-readable problems.

    The benchmark must fail loudly when a saved audit is not a real graded
    post-reveal bundle: ``ok`` false, or an accepted miner reveal that is
    missing from the bundle or saved without its revealed source.
    """
    problems: list[str] = []
    if not bundle.get("ok"):
        problems.append(
            f"saved audit bundle has ok={bundle.get('ok')!r}"
            f" (error={bundle.get('error')!r})"
        )
    reveals = bundle.get("reveals") or []
    for reveal in reveals:
        if not str(reveal.get("source") or "").strip():
            problems.append(
                f"accepted reveal for {reveal.get('hotkey')!r} was saved with an empty source"
            )
    reveal_accepted = bool(miner_result) and miner_result.get("reveal_status") == "accepted"
    if reveal_accepted:
        hotkeys = {str(r.get("hotkey")) for r in reveals}
        if miner_hotkey not in hotkeys:
            problems.append(
                "miner reveal_status was 'accepted' but the audit bundle has no "
                f"reveal for hotkey {miner_hotkey!r}"
            )
    return [f"round {index}: {p}" for p in problems]


def _round_summary(
    *,
    index: int,
    round_id: int,
    task_id: str,
    solver_meta: dict,
    miner_result: dict | None,
    miner_error: str | None,
    grade_result,
    validator_error: str | None,
) -> dict:
    commit_status = "not attempted"
    reveal_status = "not attempted"
    if miner_result:
        commit_status = str(miner_result.get("commit_status", "unknown"))
        reveal_status = str(miner_result.get("reveal_status", "unknown"))
    elif miner_error:
        commit_status = "miner failed"
        reveal_status = "no reveal"

    if grade_result is not None:
        b = grade_result.breakdown
        score = float(b.total)
        compile_ok = bool(grade_result.compile.ok)
        anti_ok = bool(grade_result.anti_cheat.passed)
        record = {
            "round": index,
            "round_id": round_id,
            "task_id": task_id,
            "score": score,
            "compile_status": "compiled" if compile_ok else "compile_failed",
            "compile_ok": compile_ok,
            "anti_cheat_status": "passed" if anti_ok else "failed",
            "anti_cheat_ok": anti_ok,
            "anti_cheat_violations": list(grade_result.anti_cheat.violations),
            "backdoor_detected": bool(b.backdoor_ok),
            "backdoor_type": grade_result.backdoor_type,
            "behaviour": b.behaviour,
            "abi_f1": b.abi_f1,
            "readability": b.readability,
            "gates_passed": b.gates_passed,
            "backdoor_cap_applied": b.backdoor_cap_applied,
            "critical_invariant_ok": b.critical_invariant_ok,
            "critical_cap_applied": b.critical_cap_applied,
            "critical_failures": list(b.critical_failures),
            "error": b.error,
        }
    else:
        record = {
            "round": index,
            "round_id": round_id,
            "task_id": task_id,
            "score": 0.0,
            "compile_status": "no_reveal",
            "compile_ok": False,
            "anti_cheat_status": "no_reveal",
            "anti_cheat_ok": False,
            "anti_cheat_violations": [],
            "backdoor_detected": None,
            "backdoor_type": None,
            "behaviour": None,
            "abi_f1": None,
            "readability": None,
            "gates_passed": False,
            "backdoor_cap_applied": False,
            "critical_invariant_ok": None,
            "critical_cap_applied": False,
            "critical_failures": [],
            "error": "no valid reveal",
        }
    record.update(
        {
            "commit_status": commit_status,
            "reveal_status": reveal_status,
            "miner_error": miner_error,
            "validator_error": validator_error,
            "solver_backend": solver_meta.get("backend"),
            "solver_model": solver_meta.get("model"),
            "solver_attempts": solver_meta.get("attempts"),
            "solver_time_seconds": solver_meta.get("elapsed_seconds"),
            "solver_errors": list(solver_meta.get("errors") or []),
            "solver_models": list(solver_meta.get("models") or []),
            "cost_usd": solver_meta.get("cost_usd_total"),
            "cost_usd_per_attempt": solver_meta.get("cost_usd_per_attempt"),
            "usage": solver_meta.get("usage"),
            "audit_file": f"round_{index:02d}.json",
        }
    )
    return record


def run_benchmark(
    *,
    rounds: int = 10,
    out_dir: str | Path = PROJECT_ROOT / "artifacts" / "ai_benchmark",
    commit_window: float = 900.0,
    reveal_window: float = 15.0,
    solver_factory=None,
    solver_name: str = "claude-cli",
    deadline_buffer_seconds: float = 25.0,
    poll_timeout: float = 120.0,
    round_interval: float = 0.0,
    announce: bool = True,
    difficulty: str | None = DEFAULT_DIFFICULTY,
) -> dict:
    """Run ``rounds`` real local commit-reveal rounds and write audit JSON files.

    ``difficulty`` (v0.7.0, default ``standard`` = v0.6.3 behaviour) is
    recorded in every round audit file, every per-round record and
    ``summary.json``.
    """
    rounds = max(1, int(rounds))
    difficulty = normalise_difficulty(difficulty)
    started_at = _utc_now()
    # Capture provenance before any output is written.
    provenance = {
        "benchmark_type": BENCHMARK_TYPE,
        "benchmark_label": BENCHMARK_LABEL,
        **git_provenance(),
        "glassbox_version": glassbox_version(),
        "solver_backend": solver_name,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if solver_factory is None:
        solver_factory = _default_solver_factory(
            solver_name=solver_name,
            deadline_buffer_seconds=deadline_buffer_seconds,
        )

    validator_kp = generate_keypair()
    miner_kp = generate_keypair()
    miner_hotkey = miner_kp.ss58_address
    session = ValidatorSession(
        validator_kp.ss58_address,
        {miner_hotkey},
        sender_crypto_types={miner_hotkey: DEFAULT_CRYPTO_TYPE},
    )
    session.start()
    per_round: list[dict] = []
    try:
        for index in range(1, rounds + 1):
            # Fresh secret generator seed + fresh secret sequence seed per
            # round (live default generated task mode).
            original, task_public, task_id, audit_meta = load_task_bundle(
                "generated", difficulty=difficulty
            )
            round_id = index
            solver = solver_factory(index)
            runner = MinerRunner(
                session.url,
                miner_kp,
                solver,
                poll_timeout=poll_timeout,
                deadline_buffer_seconds=deadline_buffer_seconds,
            )

            stop_waiting = threading.Event()
            validator_box: dict = {}

            def _serve():
                try:
                    validator_box["result"] = session.serve_round(
                        original=original,
                        task_id=task_id,
                        task_public=task_public,
                        round_id=round_id,
                        commit_window=commit_window,
                        reveal_window=reveal_window,
                        audit_meta=audit_meta,
                        sequence_seed=original.sequence_seed,
                        multi_round=rounds > 1,
                        announce=False,
                        stop_waiting=stop_waiting,
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    validator_box["error"] = f"{type(exc).__name__}: {exc}"

            thread = threading.Thread(target=_serve, name=f"glassbox-bench-round-{index}")
            thread.start()
            if announce:
                print(
                    f"round {index}/{rounds}: task={task_id} difficulty={difficulty} "
                    f"(commit window {commit_window}s, reveal window {reveal_window}s)"
                )

            miner_result = None
            miner_error = None
            try:
                miner_result = runner.run_round()
            except Exception as exc:
                miner_error = f"{type(exc).__name__}: {exc}"
            finally:
                # Once the miner has revealed (or failed), no further reveal
                # can arrive: let the validator finish grading immediately.
                stop_waiting.set()
            thread.join()

            validator_result = validator_box.get("result")
            validator_error = validator_box.get("error")
            solver_meta = solver_metadata(solver)

            grade_result = None
            audit_bundle: dict
            if validator_result is not None:
                grade_result = validator_result.get("grades", {}).get(miner_hotkey)
                audit_bundle = dict(validator_result.get("audit_bundle") or {})
            else:
                audit_bundle = {
                    "ok": False,
                    "error": validator_error or "validator round failed",
                    "round_id": round_id,
                    "task_id": task_id,
                    "audit": audit_meta,
                    "reveals": [],
                }
            if "ok" not in audit_bundle:
                audit_bundle["ok"] = True
            # v0.7.1: hard-mode transfer rules, written only now (after
            # grading) and only when present (standard output unchanged).
            transfer_rules = (audit_meta or {}).get("transfer_rules")
            if transfer_rules is not None:
                audit_bundle["transfer_rules"] = dict(transfer_rules)
            audit_bundle["round_index"] = index
            audit_bundle["difficulty"] = difficulty
            audit_bundle["solver_metadata"] = solver_meta
            audit_bundle["miner_result"] = miner_result or {"error": miner_error}
            audit_bundle.update(provenance)
            audit_bundle["solver_backend"] = solver_meta.get("backend") or solver_name
            audit_bundle["benchmark_started_at"] = started_at
            audit_bundle["round_finished_at"] = _utc_now()
            audit_bundle["models"] = list(solver_meta.get("models") or [])
            audit_bundle["cost_usd"] = solver_meta.get("cost_usd_total")
            audit_bundle["cost_note"] = COST_NOTE
            _write_json(out / f"round_{index:02d}.json", audit_bundle)

            # The benchmark must fail loudly when a saved audit is not a real
            # graded post-reveal bundle: ok false, or an accepted reveal saved
            # without its revealed source (cross-checked against the miner's
            # own reveal_status).
            problems = _audit_problems(
                index=index,
                bundle=audit_bundle,
                miner_result=miner_result,
                miner_hotkey=miner_hotkey,
            )
            if problems:
                raise BenchmarkAuditError(
                    "; ".join(problems)
                    + f"; saved file: {out / f'round_{index:02d}.json'}"
                )

            record = _round_summary(
                index=index,
                round_id=round_id,
                task_id=task_id,
                solver_meta=solver_meta,
                miner_result=miner_result,
                miner_error=miner_error,
                grade_result=grade_result,
                validator_error=validator_error,
            )
            record["generator_seed"] = getattr(original, "generator_seed", None)
            record["sequence_seed"] = getattr(original, "sequence_seed", None)
            record["difficulty"] = difficulty
            if transfer_rules is not None:
                record["transfer_rules"] = dict(transfer_rules)
            per_round.append(record)
            if announce:
                print(
                    f"round {index}: score={record['score']:.4f} "
                    f"compile={record['compile_status']} anti_cheat={record['anti_cheat_status']} "
                    f"backdoor_detected={record['backdoor_detected']} "
                    f"solver_time={record['solver_time_seconds']}s "
                    f"attempts={record['solver_attempts']} cost_usd={record['cost_usd']}"
                )
            if round_interval > 0 and index < rounds:
                time.sleep(float(round_interval))
    finally:
        session.stop()

    scores = [float(r["score"]) for r in per_round]
    mean_score = round(sum(scores) / len(scores), 6) if scores else 0.0
    best_score = round(max(scores), 6) if scores else 0.0
    worst_score = round(min(scores), 6) if scores else 0.0
    aggregate = {
        "rounds": rounds,
        "mean_score": mean_score,
        "best_score": best_score,
        "worst_score": worst_score,
        "min_score": worst_score,
        "max_score": best_score,
        "count_score_1_0": sum(1 for s in scores if s >= 0.999999),
        "mean_solver_time_seconds": round(
            sum(float(r["solver_time_seconds"] or 0.0) for r in per_round) / len(per_round), 3
        )
        if per_round
        else 0.0,
        "valid_reveals": sum(1 for r in per_round if r["reveal_status"] == "accepted"),
        "no_reveals": sum(1 for r in per_round if r["reveal_status"] != "accepted"),
        "failed_rounds": sum(1 for r in per_round if _round_failed(r)),
        "compile_failures": sum(1 for r in per_round if r["compile_status"] == "compile_failed"),
        "missed_deadlines": sum(1 for r in per_round if _missed_deadline(r)),
    }
    models: list[str] = []
    for r in per_round:
        for name in r.get("solver_models") or []:
            if name not in models:
                models.append(name)
    cost_per_round = [r.get("cost_usd") for r in per_round]
    reported_costs = [c for c in cost_per_round if c is not None]
    backends = sorted({str(r["solver_backend"]) for r in per_round if r.get("solver_backend")})
    finished_at = _utc_now()
    summary = {
        **provenance,
        "solver_backend": backends[0] if len(backends) == 1 else (backends or solver_name),
        "started_at": started_at,
        "finished_at": finished_at,
        "generated_at": finished_at,
        "out_dir": str(out),
        "rounds": rounds,
        "commit_window": float(commit_window),
        "reveal_window": float(reveal_window),
        "task_mode": "generated",
        "difficulty": difficulty,
        "solver_name": solver_name,
        "models": models,
        "cost_usd_per_round": cost_per_round,
        "cost_usd_total": sum(reported_costs) if reported_costs else None,
        "cost_reported_rounds": len(reported_costs),
        "cost_note": COST_NOTE,
        "per_round": per_round,
        "aggregate": aggregate,
        "aggregate_definitions": AGGREGATE_DEFINITIONS,
    }
    _write_json(out / "summary.json", summary)
    if announce:
        print("")
        print(
            f"summary: mean={aggregate['mean_score']:.4f} min={aggregate['min_score']:.4f} "
            f"max={aggregate['max_score']:.4f} scored_1.0={aggregate['count_score_1_0']}/{rounds} "
            f"valid_reveals={aggregate['valid_reveals']}/{rounds}"
        )
        print(
            f"failed_rounds={aggregate['failed_rounds']} compile_failures={aggregate['compile_failures']} "
            f"missed_deadlines={aggregate['missed_deadlines']} no_reveals={aggregate['no_reveals']} "
            f"cost_usd_total={summary['cost_usd_total']} models={models}"
        )
        print(BENCHMARK_LABEL)
        print(f"wrote {out / 'summary.json'} and {rounds} round audit bundle(s) in {out}")
    return summary


def run_benchmark_cli(args) -> int:
    """CLI entry point for ``glassbox benchmark-ai-miner``."""
    solver_name = getattr(args, "solver", "claude-cli") or "claude-cli"
    model = getattr(args, "model", None)
    if solver_name == "claude-cli" and not (isinstance(model, str) and model.strip()):
        print(
            "benchmark error: --solver claude-cli requires an explicit model name "
            "via --model (e.g. --model sonnet); refusing to fall back to the "
            "CLI default auto[1m]"
        )
        return 2
    try:
        factory = _default_solver_factory(
            solver_name=solver_name,
            model=model.strip() if isinstance(model, str) else model,
            claude_bin=getattr(args, "claude_bin", None),
            solver_timeout=float(getattr(args, "solver_timeout", 300.0)),
            max_attempts=int(getattr(args, "max_attempts", 4)),
            deadline_buffer_seconds=float(getattr(args, "deadline_buffer_seconds", 25.0)),
        )
        run_benchmark(
            rounds=int(getattr(args, "rounds", 10) or 10),
            out_dir=getattr(args, "out", PROJECT_ROOT / "artifacts" / "ai_benchmark"),
            commit_window=float(getattr(args, "commit_window", 900.0)),
            reveal_window=float(getattr(args, "reveal_window", 15.0)),
            solver_factory=factory,
            solver_name=getattr(args, "solver", "claude-cli") or "claude-cli",
            deadline_buffer_seconds=float(getattr(args, "deadline_buffer_seconds", 25.0)),
            poll_timeout=float(getattr(args, "poll_timeout", 120.0)),
            round_interval=float(getattr(args, "round_interval", 0.0)),
            difficulty=getattr(args, "difficulty", None) or DEFAULT_DIFFICULTY,
        )
    except Exception as exc:
        print(f"benchmark error: {exc}")
        return 1
    return 0
