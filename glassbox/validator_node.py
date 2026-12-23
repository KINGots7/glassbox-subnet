"""Bittensor 11 validator: rounds, grading, score^3 weights, bt.set_weights.

Axon/Dendrite/Synapse do not exist in Bittensor 11, so rounds are served over
plain HTTP authenticated with ``bt.http_auth``. On-chain weights are submitted
with ``bt.set_weights(netuid, {uid: weight}, wallet=wallet, network=network)``.
"""

from __future__ import annotations

import time
from pathlib import Path

from validator.grading import (
    ARTIFACTS_DIR,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
)
from validator.state_snapshot import load_runtime_task

from .auth import DEFAULT_CRYPTO_TYPE, require_bittensor
from .protocol import RoundManager, make_creation_task
from .server import RoundServer
from .simulation import format_sim_output, run_simulation
from .weights import emission_cube, normalise_scores, weights_for_uids


def load_task_bundle(task_name: str, runtime_task_path: str | Path | None = None):
    """Return (original_artifact, public_task_dict, task_id)."""
    name = (task_name or "creation").lower()
    if name in ("runtime", "runtime_task"):
        path = runtime_task_path or RUNTIME_TASK_PATH
        task = load_runtime_task(path)
        original = load_runtime_original(path)
        return original, task.public_dict(), task.task_id
    original = load_or_export_original()
    task_id = "MysteryToken"
    return original, make_creation_task(task_id, original.creation_bytecode), task_id


def _wait_until(timestamp: float, pad: float = 0.0) -> None:
    remaining = float(timestamp) + pad - time.time()
    if remaining > 0:
        time.sleep(remaining)


def run_validator_round(
    *,
    validator_hotkey: str,
    registered_hotkeys: set[str],
    original,
    task_id: str,
    task_public: dict,
    round_id: int,
    commit_window: float,
    reveal_window: float,
    host: str = "127.0.0.1",
    port: int = 0,
    sender_crypto_types: dict[str, int] | None = None,
) -> dict:
    """Serve one HTTP round, wait for deadlines, grade reveals, compute weights."""
    crypto = sender_crypto_types or {hk: DEFAULT_CRYPTO_TYPE for hk in registered_hotkeys}
    manager = RoundManager(
        validator_hotkey,
        registered_hotkeys,
        sender_crypto_types=crypto,
        clock=time.time,
    )
    manager.start_round(
        round_id=round_id,
        task_id=task_id,
        task=task_public,
        commit_window=commit_window,
        reveal_window=reveal_window,
    )
    with RoundServer(manager, host=host, port=port) as server:
        print(f"round {round_id}: serving {task_id} on {server.url} (commit {commit_window}s, reveal {reveal_window}s)")
        _wait_until(manager.round.reveal_deadline + 0.05)

    grades = {}
    scores_by_hotkey = {}
    for hotkey, reveal in manager.accepted_reveals().items():
        result = grade_source(task_id, reveal["source"], original)
        grades[hotkey] = result
        scores_by_hotkey[hotkey] = result.breakdown.total
    weights = normalise_scores(scores_by_hotkey)
    return {
        "round_id": round_id,
        "manager": manager,
        "grades": grades,
        "scores": scores_by_hotkey,
        "weights": weights,
    }


def _render_live_table(result: dict, hotkey_to_uid: dict[str, int]) -> str:
    headers = ["Hotkey", "UID", "Score", "Score^3", "Weight"]
    rows = []
    for hotkey in sorted(result["scores"], key=lambda hk: hotkey_to_uid.get(hk, 1 << 30)):
        score = result["scores"][hotkey]
        rows.append(
            [
                hotkey,
                str(hotkey_to_uid.get(hotkey, "-")),
                f"{score:.4f}",
                f"{emission_cube(score):.6f}",
                f"{result['weights'].get(hotkey, 0.0):.6f}",
            ]
        )
    widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) if rows else len(headers[i]) for i in range(len(headers))]
    lines = [
        "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |",
        "| " + " | ".join("-" * widths[i] for i in range(len(headers))) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    return "\n".join(lines)


def connect_metagraph(network: str, netuid: int):
    require_bittensor()
    import bittensor as bt

    subtensor = bt.Subtensor(network=network)
    metagraph = subtensor.subnets.metagraph(netuid)
    hotkey_to_uid: dict[str, int] = {}
    for neuron in getattr(metagraph, "neurons", []):
        hotkey_to_uid[neuron.hotkey] = int(neuron.uid)
    return subtensor, metagraph, hotkey_to_uid


def submit_weights(subtensor, netuid: int, weights_by_uid: dict[int, float], wallet, network: str, dry_run: bool):
    if not weights_by_uid:
        print("all scores zero (or no valid reveals): skipping weight submission")
        return None
    print(f"computed weights (uid -> weight): {weights_by_uid}")
    if dry_run:
        print("dry-run: not submitting weights")
        return None
    import bittensor as bt

    result = bt.set_weights(netuid, weights_by_uid, wallet=wallet, network=network)
    print(f"submitted weights: {result}")
    return result


def run_validator_cli(args) -> int:
    if getattr(args, "local_sim", False):
        mode = getattr(args, "sim_mode", "creation") or "creation"
        result = run_simulation(
            mode=mode,
            commit_window=float(getattr(args, "sim_commit_window", 0.5)),
            reveal_window=float(getattr(args, "sim_reveal_window", 0.7)),
        )
        print(format_sim_output(result))
        return 0

    require_bittensor()
    import bittensor as bt

    if args.netuid is None:
        print("error: --netuid is required for live validator mode (or use --local-sim)")
        return 2
    if not getattr(args, "dry_run", False) and args.netuid is None:
        return 2

    subtensor, metagraph, hotkey_to_uid = connect_metagraph(args.network, int(args.netuid))
    registered = set(hotkey_to_uid)
    print(
        f"connected to {args.network} netuid={args.netuid}: "
        f"{len(registered)} registered hotkeys"
    )

    wallet_kwargs = {"name": args.wallet_name, "hotkey": args.hotkey}
    if getattr(args, "wallet_path", None):
        wallet_kwargs["path"] = args.wallet_path
    wallet = bt.Wallet(**wallet_kwargs)
    validator_hotkey = wallet.hotkey.ss58_address
    print(f"validator hotkey: {validator_hotkey}")

    original, task_public, task_id = load_task_bundle(
        getattr(args, "task", "creation"), getattr(args, "runtime_task_path", None)
    )

    rounds = int(getattr(args, "rounds", 1) or 0)
    interval = float(getattr(args, "round_interval", 1.0))
    completed = 0
    while rounds == 0 or completed < rounds:
        round_id = int(time.time()) if completed == 0 else round_id + 1
        result = run_validator_round(
            validator_hotkey=validator_hotkey,
            registered_hotkeys=registered,
            original=original,
            task_id=task_id,
            task_public=task_public,
            round_id=round_id,
            commit_window=float(args.commit_window),
            reveal_window=float(args.reveal_window),
            host=args.host,
            port=int(args.port),
            sender_crypto_types={hk: DEFAULT_CRYPTO_TYPE for hk in registered},
        )
        print("")
        print(_render_live_table(result, hotkey_to_uid))
        weights_by_uid = weights_for_uids(result["weights"], hotkey_to_uid)
        submit_weights(
            subtensor,
            int(args.netuid),
            weights_by_uid,
            wallet,
            args.network,
            bool(getattr(args, "dry_run", False)),
        )
        completed += 1
        if rounds == 0 or completed < rounds:
            time.sleep(interval)
    return 0
