"""Bittensor 11 validator: rounds, grading, score^3 weights, bt.set_weights.

Axon/Dendrite/Synapse do not exist in Bittensor 11, so rounds are served over
plain HTTP authenticated with ``bt.http_auth``. On-chain weights are submitted
with ``bt.set_weights(netuid, {uid: weight}, wallet=wallet, network=network)``.
"""

from __future__ import annotations

import time
from pathlib import Path

from validator.generator import generate_task, new_secret_seed
from validator.grading import (
    ARTIFACTS_DIR,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
    task_audit_metadata,
)
from validator.state_snapshot import load_runtime_task

from .auth import DEFAULT_CRYPTO_TYPE, require_bittensor
from .protocol import RoundManager, make_creation_task, save_audit_bundle
from .server import RoundServer
from .simulation import format_sim_output, run_simulation
from .weights import emission_cube, normalise_scores, weights_for_uids


def load_task_bundle(
    task_name: str,
    runtime_task_path: str | Path | None = None,
    *,
    seed: str | None = None,
    seed_file: str | Path | None = None,
    sequence_seed: str | None = None,
):
    """Return (original_artifact, public_task_dict, task_id, audit_meta).

    Live-round behaviour: when ``sequence_seed`` is not supplied, a fresh
    cryptographically random secret sequence seed (``secrets.token_hex`` via
    :func:`validator.generator.new_secret_seed`) is drawn on every call, so
    live rounds never fall back to the public canonical
    ``DEFAULT_SEQUENCE_SEED``. Local fixture grading (``validator.cli``), the
    local simulation and the web demo keep the canonical default so their
    published scores stay stable.
    """
    name = (task_name or "creation").lower()
    if sequence_seed is None:
        # Live rounds get a fresh secret sequence seed per call; it is held
        # private until the reveal deadline and published only in the
        # post-reveal audit bundle.
        sequence_seed = new_secret_seed()
    if name == "generated":
        if seed_file:
            seed_value = Path(seed_file).read_text(encoding="utf-8").strip()
        else:
            seed_value = str(seed) if seed else new_secret_seed()
        task = generate_task(seed_value, sequence_seed=sequence_seed)
        original = task.original_artifact()
        audit_meta = task.audit_meta()
        audit_meta.update(
            {
                "task_type": "creation",
                "scenario": task.scenario(),
                "metadata": dict(task.metadata),
            }
        )
        return original, task.public_task(), task.task_id, audit_meta
    if name in ("runtime", "runtime_task"):
        path = runtime_task_path or RUNTIME_TASK_PATH
        task = load_runtime_task(path)
        original = load_runtime_original(path)
        if sequence_seed is not None:
            original.sequence_seed = sequence_seed
        audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)
        return original, task.public_dict(), task.task_id, audit_meta
    original = load_or_export_original()
    if sequence_seed is not None:
        original.sequence_seed = sequence_seed
    task_id = original.task_id
    audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)
    return original, make_creation_task(task_id, original.creation_bytecode), task_id, audit_meta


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
    audit_meta: dict | None = None,
    sequence_seed: str | None = None,
    audit_out: str | Path | None = None,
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
        audit=audit_meta,
    )
    with RoundServer(manager, host=host, port=port) as server:
        print(f"round {round_id}: serving {task_id} on {server.url} (commit {commit_window}s, reveal {reveal_window}s)")
        _wait_until(manager.round.reveal_deadline + 0.05)

    grades = {}
    scores_by_hotkey = {}
    audit_scores: dict[str, dict] = {}
    active_seed = sequence_seed if sequence_seed is not None else getattr(original, "sequence_seed", None)
    for hotkey, reveal in manager.accepted_reveals().items():
        result = grade_source(task_id, reveal["source"], original, sequence_seed=active_seed)
        grades[hotkey] = result
        b = result.breakdown
        scores_by_hotkey[hotkey] = b.total
        audit_scores[hotkey] = {
            "score": b.total,
            "behaviour": b.behaviour,
            "abi_f1": b.abi_f1,
            "readability": b.readability,
            "backdoor_ok": b.backdoor_ok,
            "backdoor_cap_applied": b.backdoor_cap_applied,
            "gates_passed": b.gates_passed,
            "violations": list(b.violations),
            "emission_weight": b.emission_weight,
        }
    weights = normalise_scores(scores_by_hotkey)
    manager.record_audit_scores(audit_scores)
    audit_code, audit_bundle = manager.audit_bundle(round_id)
    if audit_code != 200:  # pragma: no cover - defensive
        audit_bundle = {"ok": False, "error": audit_bundle.get("error", "audit unavailable"), "audit": audit_meta or {}, "reveals": []}
    if audit_out:
        save_audit_bundle(audit_bundle, str(audit_out))
    return {
        "round_id": round_id,
        "manager": manager,
        "grades": grades,
        "scores": scores_by_hotkey,
        "weights": weights,
        "sequence_seed": active_seed,
        "generator_seed": getattr(original, "generator_seed", None),
        "audit_bundle": audit_bundle,
        "audit_out": str(audit_out) if audit_out else None,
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


def live_round_bundles(args, *, rounds: int):
    """Yield one (original, task_public, task_id, audit_meta) bundle per live round.

    Freshness rules for live rounds:

    * when ``--sequence-seed`` is not supplied, every round draws a fresh
      cryptographically random secret sequence seed;
    * with ``--task generated`` and no pinned generator seed
      (``--seed`` / ``--seed-file``), every round also gets a freshly
      generated contract;
    * when both seeds are pinned, the (deterministic) bundle is computed once
      and reused across rounds.
    """
    task_name = (getattr(args, "task", "creation") or "creation").lower()
    fixed_sequence_seed = getattr(args, "sequence_seed", None)
    fixed_generator_seed = None
    if task_name == "generated":
        seed_file = getattr(args, "seed_file", None)
        if seed_file:
            fixed_generator_seed = Path(seed_file).read_text(encoding="utf-8").strip()
        elif getattr(args, "seed", None):
            fixed_generator_seed = str(args.seed)
    fixed_bundle = fixed_sequence_seed is not None and (
        task_name != "generated" or fixed_generator_seed is not None
    )

    bundle = None
    completed = 0
    while rounds == 0 or completed < rounds:
        if bundle is None:
            bundle = load_task_bundle(
                task_name,
                getattr(args, "runtime_task_path", None),
                seed=fixed_generator_seed,
                seed_file=None,
                sequence_seed=fixed_sequence_seed,
            )
        yield bundle
        completed += 1
        if not fixed_bundle:
            # Force a fresh secret sequence seed (and, for unpinned generated
            # tasks, a fresh contract) on the next round.
            bundle = None


def run_validator_cli(args) -> int:
    if getattr(args, "local_sim", False):
        mode = getattr(args, "sim_mode", "creation") or "creation"
        result = run_simulation(
            mode=mode,
            commit_window=float(getattr(args, "sim_commit_window", 0.5)),
            reveal_window=float(getattr(args, "sim_reveal_window", 0.7)),
            seed=getattr(args, "seed", None),
            sequence_seed=getattr(args, "sequence_seed", None),
            audit_out=getattr(args, "audit_out", None),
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

    rounds = int(getattr(args, "rounds", 1) or 0)
    interval = float(getattr(args, "round_interval", 1.0))
    completed = 0
    for original, task_public, task_id, audit_meta in live_round_bundles(args, rounds=rounds):
        if getattr(original, "generator_seed", None):
            print(
                f"generated private task seed: {original.generator_seed} "
                "(published in the post-reveal audit bundle)"
            )
        print(f"sequence seed (secret until the reveal deadline): {original.sequence_seed}")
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
            audit_meta=audit_meta,
            sequence_seed=original.sequence_seed,
            audit_out=getattr(args, "audit_out", None),
        )
        print("")
        print(_render_live_table(result, hotkey_to_uid))
        print("")
        print(f"sequence_seed: {result.get('sequence_seed')}")
        if result.get("generator_seed"):
            print(f"generator_seed: {result['generator_seed']}")
        bundle = result.get("audit_bundle") or {}
        print(
            "post-reveal audit bundle: task source + ABI + bytecode + seeds + "
            f"{len(bundle.get('reveals') or [])} revealed source(s) with scores"
        )
        if result.get("audit_out"):
            print(f"audit bundle exported to: {result['audit_out']}")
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
