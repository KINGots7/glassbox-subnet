"""GlassBox command line interface.

Commands:
    glassbox validator serve ...   run live validator rounds over HTTP + set weights
    glassbox validator run ...     same runner (default one round); supports --local-sim
    glassbox miner run ...         fetch round, solve, commit, reveal
    glassbox sim ...               local multi-miner simulation (creation and/or runtime task)
    glassbox grade ...             grade fixture candidates (creation or runtime task)
    glassbox snapshot ...          capture runtime bytecode + storage snapshot JSON
    glassbox demo ...              serve the interactive web demo dashboard
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from validator.compiler import DEFAULT_DIFFICULTY, DIFFICULTIES
from validator.grading import PROJECT_ROOT, load_or_export_original
from validator.state_snapshot import (
    save_runtime_task,
    snapshot_from_anvil_deployment,
    snapshot_from_fork,
)

from . import __version__
from .miner import run_miner_cli
from .simulation import format_sim_output, run_simulation
from .validator_node import run_validator_cli


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _add_difficulty_arg(parser: argparse.ArgumentParser, *, applies_to: str) -> None:
    parser.add_argument(
        "--difficulty",
        choices=list(DIFFICULTIES),
        default=DEFAULT_DIFFICULTY,
        help=(
            f"task difficulty for {applies_to} (default: {DEFAULT_DIFFICULTY} = v0.6.3 "
            "compile settings). hard compiles ONLY the private original with via_ir and "
            "stripped revert strings; miner rebuilds are compiled exactly as before and "
            "grading is unchanged"
        ),
    )


def _add_validator_common(parser: argparse.ArgumentParser, *, default_rounds: int) -> None:
    parser.add_argument("--network", default="test", help="Bittensor network (e.g. test, finney)")
    parser.add_argument("--netuid", type=int, default=None, help="subnet netuid (required for live mode)")
    parser.add_argument("--wallet-name", default="default", help="Bittensor coldkey wallet name")
    parser.add_argument("--hotkey", default="default", help="Bittensor hotkey name")
    parser.add_argument("--wallet-path", default=None, help="wallet directory (defaults to bittensor's)")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host")
    parser.add_argument("--port", type=int, default=0, help="HTTP bind port (0 = ephemeral)")
    parser.add_argument(
        "--commit-window",
        type=float,
        default=360.0,
        help="commit phase seconds for live rounds (default: 360; short windows are configurable for local tests)",
    )
    parser.add_argument(
        "--reveal-window",
        type=float,
        default=60.0,
        help="reveal phase seconds for live rounds (default: 60)",
    )
    parser.add_argument("--rounds", type=int, default=default_rounds, help="number of rounds (0 = forever)")
    parser.add_argument("--round-interval", type=float, default=1.0, help="pause between rounds")
    parser.add_argument(
        "--task",
        choices=["creation", "runtime", "generated"],
        default="generated",
        help=(
            "task type: a fresh private contract generated per round from a secret seed "
            "(default for live rounds), creation bytecode (self-deployed MysteryToken demo "
            "fixture — local/demo only), or runtime bytecode + initial storage snapshot"
        ),
    )
    parser.add_argument(
        "--task-pool",
        default=None,
        help=(
            "EXPERIMENTAL: directory of real unverified contract task bundles (runtime bytecode + "
            "storage snapshot + optional ABI JSON) to mix randomly with generated contracts in live "
            "rounds. Each contract is served at most once per run; when exhausted, rounds fall back "
            "to generated contracts. Bundles without an ABI fall back to ERC-20-like probing; "
            "non-token contracts such as vaults require a provided ABI"
        ),
    )
    parser.add_argument("--runtime-task-path", default=None, help="runtime task JSON path")
    parser.add_argument(
        "--seed-file",
        default=None,
        help="file containing the secret generator seed for --task generated (single round only)",
    )
    parser.add_argument(
        "--seed",
        default=None,
        help="secret generator seed for --task generated (single round only; prefer --seed-file)",
    )
    parser.add_argument(
        "--generator-seed",
        default=None,
        help="alias for --seed (single round only)",
    )
    parser.add_argument(
        "--sequence-seed",
        default=None,
        help="secret seed for the ABI-driven test sequence generator (single round only; published post-reveal)",
    )
    parser.add_argument(
        "--audit-out",
        default=None,
        help=(
            "export the post-reveal audit bundle JSON; a directory writes "
            "<dir>/round_<round_id>.json and a file path in multi-round mode writes "
            "<stem>_<round_id><suffix> so earlier rounds are never overwritten"
        ),
    )
    parser.add_argument(
        "--audit-hold-seconds",
        type=float,
        default=0.0,
        help="single-round: keep the HTTP server alive this many seconds after grading so the audit endpoint is reachable",
    )
    parser.add_argument(
        "--keep-alive",
        action="store_true",
        help="keep the HTTP server running after the final round until Ctrl+C / SIGTERM",
    )
    parser.add_argument("--dry-run", action="store_true", help="compute weights but do not submit")
    parser.add_argument(
        "--score-window",
        type=int,
        default=_env_int("GLASSBOX_SCORE_WINDOW", 10),
        help=(
            "rolling weights: average each hotkey's score over the last N completed rounds "
            "(missed rounds count as 0; env GLASSBOX_SCORE_WINDOW, default 10)"
        ),
    )
    parser.add_argument(
        "--score-history",
        default=os.environ.get("GLASSBOX_SCORE_HISTORY") or None,
        help=(
            "JSON file persisting the rolling score history across restarts "
            "(env GLASSBOX_SCORE_HISTORY; default: in memory only)"
        ),
    )
    parser.add_argument(
        "--local-sim",
        action="store_true",
        help="run the complete local multi-miner simulation instead of connecting to a chain",
    )
    parser.add_argument(
        "--sim-mode",
        choices=["creation", "runtime", "generated"],
        default="creation",
        help="task mode used with --local-sim",
    )
    _add_difficulty_arg(parser, applies_to="--task generated (and --local-sim --sim-mode generated)")
    parser.add_argument("--sim-commit-window", type=float, default=0.5)
    parser.add_argument("--sim-reveal-window", type=float, default=0.7)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="glassbox",
        description="GlassBox: Bittensor subnet for EVM bytecode decompilation with differential replay",
    )
    parser.add_argument("--version", action="version", version=f"glassbox {__version__}")
    sub = parser.add_subparsers(dest="command")

    # ---- validator serve / run ----
    val = sub.add_parser("validator", help="validator commands")
    val_sub = val.add_subparsers(dest="validator_command")
    val_serve = val_sub.add_parser("serve", help="serve rounds over HTTP and set weights (live)")
    _add_validator_common(val_serve, default_rounds=0)
    val_run = val_sub.add_parser("run", help="run validator round(s); use --local-sim for offline demo")
    _add_validator_common(val_run, default_rounds=1)

    # ---- miner run ----
    miner = sub.add_parser("miner", help="miner commands")
    miner_sub = miner.add_subparsers(dest="miner_command")
    miner_run = miner_sub.add_parser("run", help="fetch round, solve, commit and reveal")
    miner_run.add_argument("--validator-url", required=True, help="validator HTTP base URL")
    miner_run.add_argument("--wallet-name", default="default")
    miner_run.add_argument("--hotkey", default="default")
    miner_run.add_argument("--wallet-path", default=None)
    miner_run.add_argument(
        "--solver",
        choices=["llm", "fixture", "claude-cli"],
        default="llm",
        help=(
            "solver backend: OpenAI-compatible LLM (env-configured), the signed-in "
            "Claude Code CLI (claude-cli), or deterministic fixture map"
        ),
    )
    miner_run.add_argument(
        "--claude-bin",
        default=None,
        help="claude CLI executable for --solver claude-cli (default: claude / GLASSBOX_CLAUDE_BIN)",
    )
    miner_run.add_argument(
        "--claude-model",
        default=None,
        help="model alias for --solver claude-cli (required with claude-cli, e.g. sonnet)",
    )
    miner_run.add_argument(
        "--solver-timeout",
        type=float,
        default=180.0,
        help="per-attempt timeout seconds for --solver claude-cli (default: 180)",
    )
    miner_run.add_argument(
        "--max-attempts",
        type=int,
        default=4,
        help="maximum compile/anti-cheat repair attempts (default: 4)",
    )
    miner_run.add_argument(
        "--fixture-map",
        default=None,
        help="comma-separated task_id=path entries for the fixture solver",
    )
    miner_run.add_argument(
        "--fixture-dir",
        default=None,
        help="directory containing <task_id>.sol for the fixture solver",
    )
    miner_run.add_argument("--rounds", type=int, default=1, help="rounds to solve (0 = forever)")
    miner_run.add_argument(
        "--round-wait-seconds",
        type=float,
        default=1800.0,
        help="how long to wait for a new round (default: 1800)",
    )
    miner_run.add_argument(
        "--min-round-seconds",
        type=float,
        default=120.0,
        help="skip a round with less commit time than this left (default: 120)",
    )
    miner_run.add_argument(
        "--deadline-buffer-seconds",
        type=float,
        default=25.0,
        help="stop the LLM compile-and-repair loop this many seconds before commit_deadline (default: 25)",
    )

    # ---- benchmark-ai-miner ----
    bench = sub.add_parser(
        "benchmark-ai-miner",
        help=(
            "run N real commit-reveal rounds locally with the AI miner (Claude CLI), "
            "isolated Foundry differential replay, and save post-reveal audit bundles"
        ),
    )
    bench.add_argument("--rounds", type=int, default=10, help="number of rounds (default: 10)")
    bench.add_argument(
        "--out",
        default=str(PROJECT_ROOT / "artifacts" / "ai_benchmark"),
        help="output directory for round_NN.json audit bundles and summary.json",
    )
    bench.add_argument(
        "--commit-window",
        type=float,
        default=900.0,
        help="commit phase seconds per round, long enough for real model calls (default: 900)",
    )
    bench.add_argument(
        "--reveal-window",
        type=float,
        default=15.0,
        help="reveal phase seconds per round (default: 15)",
    )
    bench.add_argument(
        "--solver",
        choices=["claude-cli", "llm"],
        default="claude-cli",
        help="AI solver backend (default: claude-cli)",
    )
    bench.add_argument(
        "--model",
        default=None,
        help="model for the solver (required with --solver claude-cli, e.g. sonnet)",
    )
    bench.add_argument("--claude-bin", default=None, help="claude CLI executable path")
    bench.add_argument(
        "--solver-timeout",
        type=float,
        default=300.0,
        help="per-attempt solver timeout seconds (default: 300)",
    )
    bench.add_argument("--max-attempts", type=int, default=4, help="max repair attempts (default: 4)")
    bench.add_argument(
        "--deadline-buffer-seconds",
        type=float,
        default=25.0,
        help="stop repairing this many seconds before the commit deadline (default: 25)",
    )
    bench.add_argument(
        "--poll-timeout",
        type=float,
        default=120.0,
        help="seconds the miner waits for /round to appear (default: 120)",
    )
    bench.add_argument(
        "--round-interval",
        type=float,
        default=0.0,
        help="pause seconds between rounds (default: 0)",
    )
    _add_difficulty_arg(bench, applies_to="the generated benchmark tasks")

    # ---- sim ----
    sim = sub.add_parser("sim", help="local multi-miner commit-reveal + grading simulation")
    sim.add_argument(
        "--mode",
        choices=["creation", "runtime", "generated", "both"],
        default="both",
        help="task mode to simulate (default: both = creation + runtime)",
    )
    sim.add_argument("--fixture-dir", default=None)
    sim.add_argument("--runtime-task-path", default=None)
    sim.add_argument("--commit-window", type=float, default=0.5, help="simulation commit window seconds")
    sim.add_argument("--reveal-window", type=float, default=0.7, help="simulation reveal window seconds")
    sim.add_argument("--seed", default=None, help="secret generator seed for --mode generated")
    sim.add_argument(
        "--seed-file", default=None, help="file containing the secret generator seed for --mode generated"
    )
    sim.add_argument("--sequence-seed", default=None, help="secret seed for the test sequence generator")
    sim.add_argument("--audit-out", default=None, help="export the post-reveal audit bundle JSON to this file")
    sim.add_argument("--json", action="store_true", help="emit JSON summary instead of tables")
    _add_difficulty_arg(sim, applies_to="--mode generated")

    # ---- grade ----
    grade = sub.add_parser("grade", help="grade Milestone 1 fixtures against a task")
    grade.add_argument(
        "--fixture-dir",
        default=str(PROJECT_ROOT / "contracts" / "fixtures"),
    )
    grade.add_argument(
        "--runtime-task",
        default=None,
        help="grade against runtime bytecode + initial storage snapshot JSON",
    )
    grade.add_argument("--json", action="store_true")

    # ---- snapshot ----
    snap = sub.add_parser("snapshot", help="capture runtime bytecode + storage snapshot")
    snap_sub = snap.add_subparsers(dest="snapshot_command")
    snap_dep = snap_sub.add_parser("deploy", help="deploy creation bytecode on local Anvil and snapshot")
    snap_dep.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "MysteryToken.runtime_task.json"))
    snap_dep.add_argument("--task-id", default="MysteryToken")
    snap_fork = snap_sub.add_parser("fork", help="fork a remote RPC at a pinned block and snapshot an address")
    snap_fork.add_argument("--rpc-url", required=True)
    snap_fork.add_argument("--address", required=True)
    snap_fork.add_argument("--block", type=int, default=None)
    snap_fork.add_argument("--out", required=True)
    snap_fork.add_argument("--task-id", default="forked-contract")
    snap_fork.add_argument("--abi", default=None)
    snap_fork.add_argument("--storage-slots", default=None)

    # ---- demo ----
    demo = sub.add_parser("demo", help="serve the interactive web demo dashboard")
    demo.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    demo.add_argument("--port", type=int, default=8080, help="bind port (default: 8080)")
    demo.add_argument(
        "--sequence-seed",
        default=None,
        help="optional test-sequence seed for demo rounds (default: canonical MysteryToken seed)",
    )
    demo.add_argument("--verbose", action="store_true", help="log HTTP requests")

    return parser


def _run_grade(args) -> int:
    from validator import cli as legacy_cli

    argv = ["--fixture-dir", args.fixture_dir]
    if args.runtime_task:
        argv += ["--runtime-task", args.runtime_task]
    if args.json:
        argv.append("--json")
    return legacy_cli.main(argv)


def _run_snapshot(args) -> int:
    if args.snapshot_command in (None, "deploy"):
        original = load_or_export_original()
        task = snapshot_from_anvil_deployment(
            original.creation_bytecode,
            task_id=getattr(args, "task_id", "MysteryToken"),
            abi=original.abi,
        )
        out = Path(
            getattr(args, "out", None)
            or (PROJECT_ROOT / "artifacts" / "MysteryToken.runtime_task.json")
        )
    else:
        abi = json.loads(Path(args.abi).read_text(encoding="utf-8")) if args.abi else []
        slots = args.storage_slots.split(",") if args.storage_slots else None
        task = snapshot_from_fork(
            args.rpc_url,
            args.address,
            block_number=args.block,
            task_id=args.task_id,
            abi=abi,
            storage_slots=slots,
        )
        out = Path(args.out)
    save_runtime_task(task, out)
    print(f"wrote {out} ({len(task.runtime_bytecode)} hex chars runtime, {len(task.storage)} storage slots)")
    return 0


def _run_demo(args) -> int:
    from .web.server import DemoServer

    server = DemoServer(host=args.host, port=args.port, verbose=args.verbose, sequence_seed=args.sequence_seed)
    server.start()
    print(f"GlassBox demo dashboard: {server.url}")
    print("MysteryToken is a self-deployed demonstration contract, not a third-party mainnet protocol.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.stop()
    return 0


def _run_sim(args) -> int:
    difficulty = getattr(args, "difficulty", DEFAULT_DIFFICULTY) or DEFAULT_DIFFICULTY
    if difficulty != DEFAULT_DIFFICULTY and args.mode != "generated":
        print(f"error: --difficulty {difficulty} requires --mode generated")
        return 2
    modes = ["creation", "runtime"] if args.mode == "both" else [args.mode]
    results = []
    seed = args.seed
    if args.mode == "generated" and not seed and getattr(args, "seed_file", None):
        seed = Path(args.seed_file).read_text(encoding="utf-8").strip()
    for mode in modes:
        result = run_simulation(
            mode=mode,
            fixture_dir=args.fixture_dir,
            runtime_task_path=args.runtime_task_path,
            commit_window=args.commit_window,
            reveal_window=args.reveal_window,
            seed=seed if mode == "generated" else None,
            sequence_seed=args.sequence_seed,
            audit_out=args.audit_out,
            difficulty=difficulty if mode == "generated" else DEFAULT_DIFFICULTY,
        )
        results.append(result)
        if not args.json:
            print(format_sim_output(result))
            print("")
    if args.json:
        payload = [
            {
                "mode": r["mode"],
                "task_id": r["task_id"],
                "rows": r["rows"],
                "weights": r["weights"],
                "sequence_seed": r.get("sequence_seed"),
                "generator_seed": r.get("generator_seed"),
                "difficulty": r.get("difficulty", DEFAULT_DIFFICULTY),
                "backdoor_type": r.get("backdoor_type"),
                "audit_bundle": r.get("audit_bundle"),
            }
            for r in results
        ]
        print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def _validate_solver_model_args(parser: argparse.ArgumentParser, args) -> None:
    """Require an explicit model name for the claude-cli solver."""
    if args.command == "miner" and getattr(args, "miner_command", None) == "run":
        if args.solver == "claude-cli" and not (
            isinstance(args.claude_model, str) and args.claude_model.strip()
        ):
            parser.error(
                "--solver claude-cli requires an explicit model name via "
                "--claude-model (e.g. --claude-model sonnet); refusing to fall "
                "back to the CLI default auto[1m]"
            )
    if args.command == "benchmark-ai-miner":
        if getattr(args, "solver", "claude-cli") == "claude-cli" and not (
            isinstance(getattr(args, "model", None), str) and args.model.strip()
        ):
            parser.error(
                "--solver claude-cli requires an explicit model name via --model "
                "(e.g. --model sonnet); refusing to fall back to the CLI default "
                "auto[1m]"
            )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _validate_solver_model_args(parser, args)

    if args.command == "validator":
        if getattr(args, "validator_command", None) is None:
            parser.parse_args(["validator", "--help"])
        return run_validator_cli(args)
    if args.command == "miner":
        if getattr(args, "miner_command", None) is None:
            parser.parse_args(["miner", "--help"])
        return run_miner_cli(args)
    if args.command == "benchmark-ai-miner":
        from .benchmark import run_benchmark_cli

        return run_benchmark_cli(args)
    if args.command == "sim":
        return _run_sim(args)
    if args.command == "grade":
        return _run_grade(args)
    if args.command == "snapshot":
        return _run_snapshot(args)
    if args.command == "demo":
        return _run_demo(args)

    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
