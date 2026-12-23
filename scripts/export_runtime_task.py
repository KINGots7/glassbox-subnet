#!/usr/bin/env python3
"""Export artifacts/MysteryToken.runtime_task.json from a local Anvil deployment.

Deploys the compiled MysteryToken creation bytecode on a fresh Anvil, then
captures runtime bytecode, initial storage (owner, totalSupply, balances,
strings), address, deployer, balance/nonce and ABI. Also supports capturing a
forked contract from a remote RPC at a pinned block.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from validator.grading import ARTIFACTS_DIR, RUNTIME_TASK_PATH, load_or_export_original
from validator.state_snapshot import (
    save_runtime_task,
    snapshot_from_anvil_deployment,
    snapshot_from_fork,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")

    dep = sub.add_parser("deploy", help="snapshot a fresh local Anvil deployment of MysteryToken")
    dep.add_argument("--out", default=str(RUNTIME_TASK_PATH))
    dep.add_argument("--task-id", default="MysteryToken")

    fork = sub.add_parser("fork", help="snapshot an address from a forked RPC at a pinned block")
    fork.add_argument("--rpc-url", required=True)
    fork.add_argument("--address", required=True)
    fork.add_argument("--block", type=int, default=None)
    fork.add_argument("--out", required=True)
    fork.add_argument("--task-id", default="forked-contract")
    fork.add_argument("--abi", default=None, help="path to ABI JSON to include")
    fork.add_argument("--storage-slots", default=None, help="comma-separated slot keys to read")

    args = parser.parse_args(argv)
    if args.command in (None, "deploy"):
        original = load_or_export_original()
        task = snapshot_from_anvil_deployment(
            original.creation_bytecode,
            task_id=getattr(args, "task_id", "MysteryToken"),
            abi=original.abi,
        )
        out = Path(getattr(args, "out", RUNTIME_TASK_PATH))
    elif args.command == "fork":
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
    else:  # pragma: no cover
        parser.error("unknown command")

    save_runtime_task(task, out)
    print(f"wrote {out}")
    print(f"task_id: {task.task_id}")
    print(f"runtime bytecode: {len(task.runtime_bytecode)} hex chars")
    print(f"storage slots: {len(task.storage)}")
    print(f"address: {task.address}")
    print(f"deployer: {task.deployer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
