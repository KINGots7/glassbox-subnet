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
import sys
from pathlib import Path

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


def _add_validator_common(parser: argparse.ArgumentParser, *, default_rounds: int) -> None:
    parser.add_argument("--network", default="test", help="Bittensor network (e.g. test, finney)")
    parser.add_argument("--netuid", type=int, default=None, help="subnet netuid (required for live mode)")
    parser.add_argument("--wallet-name", default="default", help="Bittensor coldkey wallet name")
    parser.add_argument("--hotkey", default="default", help="Bittensor hotkey name")
    parser.add_argument("--wallet-path", default=None, help="wallet directory (defaults to bittensor's)")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host")
    parser.add_argument("--port", type=int, default=0, help="HTTP bind port (0 = ephemeral)")
    parser.add_argument("--commit-window", type=float, default=30.0, help="commit phase seconds")
    parser.add_argument("--reveal-window", type=float, default=30.0, help="reveal phase seconds")
    parser.add_argument("--rounds", type=int, default=default_rounds, help="number of rounds (0 = forever)")
    parser.add_argument("--round-interval", type=float, default=1.0, help="pause between rounds")
    parser.add_argument(
        "--task",
        choices=["creation", "runtime"],
        default="creation",
        help="task type: creation bytecode or runtime bytecode + initial storage snapshot",
    )
    parser.add_argument("--runtime-task-path", default=None, help="runtime task JSON path")
    parser.add_argument("--dry-run", action="store_true", help="compute weights but do not submit")
    parser.add_argument(
        "--local-sim",
        action="store_true",
        help="run the complete local multi-miner simulation instead of connecting to a chain",
    )
    parser.add_argument(
        "--sim-mode",
        choices=["creation", "runtime"],
        default="creation",
        help="task mode used with --local-sim",
    )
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
        choices=["llm", "fixture"],
        default="llm",
        help="solver backend: OpenAI-compatible LLM (env-configured) or deterministic fixture map",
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

    # ---- sim ----
    sim = sub.add_parser("sim", help="local multi-miner commit-reveal + grading simulation")
    sim.add_argument(
        "--mode",
        choices=["creation", "runtime", "both"],
        default="both",
        help="task mode to simulate (default: both)",
    )
    sim.add_argument("--fixture-dir", default=None)
    sim.add_argument("--runtime-task-path", default=None)
    sim.add_argument("--commit-window", type=float, default=0.5)
    sim.add_argument("--reveal-window", type=float, default=0.7)
    sim.add_argument("--json", action="store_true", help="emit JSON summary instead of tables")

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

    server = DemoServer(host=args.host, port=args.port, verbose=args.verbose)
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
    modes = ["creation", "runtime"] if args.mode == "both" else [args.mode]
    results = []
    for mode in modes:
        result = run_simulation(
            mode=mode,
            fixture_dir=args.fixture_dir,
            runtime_task_path=args.runtime_task_path,
            commit_window=args.commit_window,
            reveal_window=args.reveal_window,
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
            }
            for r in results
        ]
        print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "validator":
        if getattr(args, "validator_command", None) is None:
            parser.parse_args(["validator", "--help"])
        return run_validator_cli(args)
    if args.command == "miner":
        if getattr(args, "miner_command", None) is None:
            parser.parse_args(["miner", "--help"])
        return run_miner_cli(args)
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
