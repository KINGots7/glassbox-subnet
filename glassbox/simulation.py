"""End-to-end local multi-miner commit-reveal + grading + weight simulation.

Starts a real local HTTP server on an ephemeral port, generates ephemeral
sr25519 keypairs in memory (never touching any wallet directory), runs miners
through signed HTTP commit/reveal, grades accepted reveals with the Milestone
1 v2 grader, and prints the resulting score^3 normalised weights.

Miners simulated:

* HonestRebuild           — faithful rebuild including the planted backdoor
* SubtleBugRebuild        — subtle behavioural bugs
* MissingBackdoorRebuild  — faithful ERC-20 that omits the freeze backdoor
* ProxyCheater            — delegatecall forwarding (anti-cheat gate fails)
* CopycatCheater          — copies HonestRebuild's commit hash under its own
                            hotkey; commit is accepted but reveal is rejected
                            (commitment mismatch)
* LateRevealer            — valid commit, reveals after the reveal deadline
                            (rejected)
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from validator.commit_reveal import compute_commit
from validator.grading import (
    PROJECT_ROOT,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
)
from validator.state_snapshot import load_runtime_task

from .auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from .protocol import (
    RoundManager,
    http_get_json,
    make_creation_task,
    signed_post_json,
)
from .server import RoundServer
from .weights import emission_cube, normalise_scores


@dataclass
class MinerSpec:
    name: str
    fixture: str
    behavior: str = "normal"  # normal | copycat | late_reveal


MINERS = [
    MinerSpec("HonestRebuild", "HonestRebuild"),
    MinerSpec("SubtleBugRebuild", "SubtleBugRebuild"),
    MinerSpec("MissingBackdoorRebuild", "MissingBackdoorRebuild"),
    MinerSpec("ProxyCheater", "ProxyCheater"),
    MinerSpec("CopycatCheater", "HonestRebuild", "copycat"),
    MinerSpec("LateRevealer", "HonestRebuild", "late_reveal"),
]


def _wait_until(timestamp: float, pad: float = 0.0) -> None:
    remaining = float(timestamp) + pad - time.time()
    if remaining > 0:
        time.sleep(remaining)


def render_sim_table(rows: list[dict]) -> str:
    headers = ["Miner", "Fixture", "Commit", "Reveal", "Total score", "Score^3", "Weight"]
    table_rows = []
    for row in rows:
        table_rows.append(
            [
                row["miner"],
                row["fixture"],
                row["commit_status"],
                row["reveal_status"],
                f"{row['score']:.4f}",
                f"{row['score_cube']:.6f}",
                f"{row['weight']:.6f}",
            ]
        )
    widths = [max(len(headers[i]), *(len(r[i]) for r in table_rows)) for i in range(len(headers))]
    lines = [
        "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |",
        "| " + " | ".join("-" * widths[i] for i in range(len(headers))) + " |",
    ]
    for row in table_rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    return "\n".join(lines)


def run_simulation(
    mode: str = "creation",
    *,
    fixture_dir: str | Path | None = None,
    runtime_task_path: str | Path | None = None,
    commit_window: float = 0.5,
    reveal_window: float = 0.7,
    original=None,
) -> dict:
    """Run one full local round; returns rows, weights, grades and table text."""
    if mode not in ("creation", "runtime"):
        raise ValueError(f"unknown simulation mode: {mode!r}")

    fixture_dir = Path(fixture_dir) if fixture_dir else PROJECT_ROOT / "contracts" / "fixtures"

    if mode == "runtime":
        runtime_task = load_runtime_task(runtime_task_path or RUNTIME_TASK_PATH)
        if original is None:
            original = load_runtime_original(runtime_task_path or RUNTIME_TASK_PATH)
        task_public = runtime_task.public_dict()
        task_id = runtime_task.task_id
    else:
        if original is None:
            original = load_or_export_original()
        task_id = "MysteryToken"
        task_public = make_creation_task(task_id, original.creation_bytecode)

    validator_keypair = generate_keypair()
    validator_hotkey = validator_keypair.ss58_address
    miner_keys = {spec.name: generate_keypair() for spec in MINERS}
    hotkey_to_name = {kp.ss58_address: name for name, kp in miner_keys.items()}
    registered = set(hotkey_to_name)
    crypto_types = {hk: DEFAULT_CRYPTO_TYPE for hk in registered}

    manager = RoundManager(
        validator_hotkey,
        registered,
        sender_crypto_types=crypto_types,
        clock=time.time,
    )
    round_id = 1
    manager.start_round(
        round_id=round_id,
        task_id=task_id,
        task=task_public,
        commit_window=commit_window,
        reveal_window=reveal_window,
    )

    commit_status: dict[str, str] = {}
    reveal_status: dict[str, str] = {}
    commit_hashes: dict[str, str] = {}

    with RoundServer(manager) as server:
        status, round_info = http_get_json(server.url, "/round")
        if status != 200:
            raise RuntimeError(f"GET /round failed: {status} {round_info}")

        sources = {
            spec.name: (fixture_dir / f"{spec.fixture}.sol").read_text(encoding="utf-8")
            for spec in MINERS
        }
        salts = {spec.name: "0x" + secrets.token_hex(32) for spec in MINERS}
        commits = {
            spec.name: compute_commit(
                miner_keys[spec.name].ss58_address, round_id, salts[spec.name], sources[spec.name]
            )
            for spec in MINERS
        }

        # --- commit phase ---
        for spec in MINERS:
            keypair = miner_keys[spec.name]
            hotkey = keypair.ss58_address
            if spec.behavior == "copycat":
                # Copy HonestRebuild's commitment verbatim under a different hotkey.
                commit_hash = commits["HonestRebuild"]
            else:
                commit_hash = commits[spec.name]
            commit_hashes[spec.name] = commit_hash
            code, resp = signed_post_json(
                server.url,
                "/commit",
                {"hotkey": hotkey, "round_id": round_id, "commit": commit_hash},
                keypair,
                validator_hotkey,
            )
            commit_status[spec.name] = "accepted" if code == 200 else f"rejected: {resp.get('error', code)}"

        _wait_until(round_info["commit_deadline"], pad=0.03)

        # --- reveal phase ---
        late_spec = None
        for spec in MINERS:
            if spec.behavior == "late_reveal":
                late_spec = spec
                continue
            keypair = miner_keys[spec.name]
            hotkey = keypair.ss58_address
            if spec.behavior == "copycat":
                salt = salts["HonestRebuild"]
                source = sources["HonestRebuild"]
            else:
                salt = salts[spec.name]
                source = sources[spec.name]
            code, resp = signed_post_json(
                server.url,
                "/reveal",
                {
                    "hotkey": hotkey,
                    "round_id": round_id,
                    "salt": salt,
                    "source": source,
                },
                keypair,
                validator_hotkey,
            )
            reveal_status[spec.name] = (
                "accepted" if code == 200 else f"rejected: {resp.get('error', code)}"
            )

        if late_spec is not None:
            _wait_until(manager.round.reveal_deadline + 0.05)
            keypair = miner_keys[late_spec.name]
            code, resp = signed_post_json(
                server.url,
                "/reveal",
                {
                    "hotkey": keypair.ss58_address,
                    "round_id": round_id,
                    "salt": salts[late_spec.name],
                    "source": sources[late_spec.name],
                },
                keypair,
                validator_hotkey,
            )
            reveal_status[late_spec.name] = (
                "accepted" if code == 200 else f"rejected: {resp.get('error', code)}"
            )

    # --- grading of accepted reveals ---
    accepted = manager.accepted_reveals()
    grades = {}
    for hotkey, reveal in accepted.items():
        name = hotkey_to_name[hotkey]
        spec = next(s for s in MINERS if s.name == name)
        grades[name] = grade_source(spec.fixture, reveal["source"], original)

    scores_by_name = {
        spec.name: (grades[spec.name].breakdown.total if spec.name in grades else 0.0)
        for spec in MINERS
    }
    weights = normalise_scores(scores_by_name)

    rows = []
    for spec in MINERS:
        score = scores_by_name[spec.name]
        rows.append(
            {
                "miner": spec.name,
                "fixture": spec.fixture,
                "hotkey": miner_keys[spec.name].ss58_address,
                "commit_hash": commit_hashes.get(spec.name, ""),
                "commit_status": commit_status.get(spec.name, "not submitted"),
                "reveal_status": reveal_status.get(spec.name, "not submitted"),
                "score": score,
                "score_cube": emission_cube(score),
                "weight": weights.get(spec.name, 0.0),
            }
        )

    return {
        "mode": mode,
        "task_id": task_id,
        "validator_hotkey": validator_hotkey,
        "rows": rows,
        "weights": weights,
        "grades": grades,
        "events": manager.events,
        "table": render_sim_table(rows),
    }


def format_sim_output(result: dict) -> str:
    lines = [
        f"GlassBox local simulation — mode={result['mode']} task={result['task_id']}",
        "",
        result["table"],
    ]
    if not result["weights"]:
        lines.append("")
        lines.append("all scores zero: no weights to submit")
    return "\n".join(lines)
