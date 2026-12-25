"""End-to-end local multi-miner commit-reveal + grading + weight simulation.

Starts a real local HTTP server on an ephemeral port, generates ephemeral
sr25519 keypairs in memory (never touching any wallet directory), runs miners
through signed HTTP commit/reveal, grades accepted reveals with the v2 grader,
and prints the resulting score^3 normalised weights.

Miners simulated (creation/runtime MysteryToken modes):

* HonestRebuild           — faithful rebuild including the planted backdoor
* SubtleBugRebuild        — subtle behavioural bugs
* MissingBackdoorRebuild  — faithful ERC-20 that omits the freeze backdoor
* ProxyCheater            — delegatecall forwarding (anti-cheat gate fails)
* CopycatCheater          — copies HonestRebuild's commit hash under its own
                            hotkey; commit is accepted but reveal is rejected
                            (commitment mismatch)
* LateRevealer            — valid commit, reveals after the reveal deadline
                            (rejected)

Generated mode (``mode="generated"``) creates a fresh private contract from a
secret seed and simulates honest, missing-backdoor and proxy-cheater miners
against it. After grading, the post-reveal audit bundle (task source, ABI,
bytecode, generator seed, sequence seed, revealed sources and scores) is
included in the result and can be exported to JSON.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from validator.commit_reveal import compute_commit
from validator.compiler import DEFAULT_DIFFICULTY, DIFFICULTY_STANDARD, normalise_difficulty
from validator.generator import generate_source, generate_task, new_secret_seed
from validator.grading import (
    PROJECT_ROOT,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
    task_audit_metadata,
)
from validator.state_snapshot import load_runtime_task

from .auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from .protocol import (
    RoundManager,
    http_get_json,
    make_creation_task,
    save_audit_bundle,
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

GENERATED_MINERS = [
    MinerSpec("HonestRebuild", "generated-honest"),
    MinerSpec("MissingBackdoorRebuild", "generated-missing"),
    MinerSpec("ProxyCheater", "ProxyCheater"),
    MinerSpec("CopycatCheater", "generated-honest", "copycat"),
    MinerSpec("LateRevealer", "generated-honest", "late_reveal"),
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
    seed: str | None = None,
    sequence_seed: str | None = None,
    audit_out: str | Path | None = None,
    difficulty: str | None = DEFAULT_DIFFICULTY,
) -> dict:
    """Run one full local round; returns rows, weights, grades, audit bundle and table text.

    ``difficulty`` (v0.7.0, default ``standard``) applies to ``generated``
    mode only: ``hard`` compiles the generated original with via_ir and
    stripped revert strings.
    """
    if mode not in ("creation", "runtime", "generated"):
        raise ValueError(f"unknown simulation mode: {mode!r}")
    difficulty = normalise_difficulty(difficulty)
    if difficulty != DIFFICULTY_STANDARD and mode != "generated":
        raise ValueError(f"difficulty {difficulty!r} requires generated mode")

    fixture_dir = Path(fixture_dir) if fixture_dir else PROJECT_ROOT / "contracts" / "fixtures"
    generated_task = None
    generator_seed = None
    sources: dict[str, str] = {}
    miner_specs = MINERS

    if mode == "generated":
        generator_seed = str(seed) if seed is not None else new_secret_seed()
        generated_task = generate_task(
            generator_seed, sequence_seed=sequence_seed, difficulty=difficulty
        )
        original = generated_task.original_artifact()
        task_id = generated_task.task_id
        task_public = generated_task.public_task()
        audit_meta = generated_task.audit_meta()
        audit_meta.update(
            {
                "task_type": "creation",
                "scenario": generated_task.scenario(),
                "metadata": dict(generated_task.metadata),
            }
        )
        miner_specs = GENERATED_MINERS
        # v0.7.1: same difficulty => same transfer rules, so this rebuild
        # differs from the original only by the missing backdoor.
        missing_source, _ = generate_source(
            generator_seed, include_backdoor=False, difficulty=difficulty
        )
        sources = {
            "HonestRebuild": generated_task.source,
            "MissingBackdoorRebuild": missing_source,
            "ProxyCheater": (fixture_dir / "ProxyCheater.sol").read_text(encoding="utf-8"),
            "CopycatCheater": generated_task.source,
            "LateRevealer": generated_task.source,
        }
    elif mode == "runtime":
        runtime_task = load_runtime_task(runtime_task_path or RUNTIME_TASK_PATH)
        if original is None:
            original = load_runtime_original(runtime_task_path or RUNTIME_TASK_PATH)
        task_public = runtime_task.public_dict()
        task_id = runtime_task.task_id
        audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)
    else:
        if original is None:
            original = load_or_export_original()
        task_id = original.task_id
        task_public = make_creation_task(task_id, original.creation_bytecode)
        audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)

    if sequence_seed is not None:
        original.sequence_seed = sequence_seed
        audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)

    if mode != "generated":
        sources = {
            spec.name: (fixture_dir / f"{spec.fixture}.sol").read_text(encoding="utf-8")
            for spec in miner_specs
        }

    validator_keypair = generate_keypair()
    validator_hotkey = validator_keypair.ss58_address
    miner_keys = {spec.name: generate_keypair() for spec in miner_specs}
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
        audit=audit_meta,
    )

    commit_status: dict[str, str] = {}
    reveal_status: dict[str, str] = {}
    commit_hashes: dict[str, str] = {}

    with RoundServer(manager) as server:
        status, round_info = http_get_json(server.url, "/round")
        if status != 200:
            raise RuntimeError(f"GET /round failed: {status} {round_info}")

        salts = {spec.name: "0x" + secrets.token_hex(32) for spec in miner_specs}
        commits = {
            spec.name: compute_commit(
                miner_keys[spec.name].ss58_address, round_id, salts[spec.name], sources[spec.name]
            )
            for spec in miner_specs
        }

        # --- commit phase ---
        for spec in miner_specs:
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
        for spec in miner_specs:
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
    audit_scores: dict[str, dict] = {}
    for hotkey, reveal in accepted.items():
        name = hotkey_to_name[hotkey]
        spec = next(s for s in miner_specs if s.name == name)
        grade = grade_source(
            spec.fixture,
            reveal["source"],
            original,
            sequence_seed=original.sequence_seed,
        )
        grades[name] = grade
        b = grade.breakdown
        audit_scores[hotkey] = {
            "score": b.total,
            "behaviour": b.behaviour,
            "abi_f1": b.abi_f1,
            "readability": b.readability,
            "backdoor_ok": b.backdoor_ok,
            "backdoor_cap_applied": b.backdoor_cap_applied,
            "critical_invariant_ok": b.critical_invariant_ok,
            "critical_cap_applied": b.critical_cap_applied,
            "critical_failures": list(b.critical_failures),
            "gates_passed": b.gates_passed,
            "violations": list(b.violations),
            "emission_weight": b.emission_weight,
        }

    scores_by_name = {
        spec.name: (grades[spec.name].breakdown.total if spec.name in grades else 0.0)
        for spec in miner_specs
    }
    sources_by_name = {
        hotkey_to_name[hotkey]: reveal["source"] for hotkey, reveal in accepted.items()
    }
    weights = normalise_scores(scores_by_name, sources=sources_by_name)

    rows = []
    for spec in miner_specs:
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

    manager.record_audit_scores(audit_scores)
    audit_code, audit_bundle = manager.audit_bundle(round_id)
    if audit_code != 200:  # pragma: no cover - defensive (clock must pass deadline)
        audit_bundle = {
            "ok": False,
            "error": audit_bundle.get("error", "audit bundle unavailable"),
            "audit": audit_meta,
            "reveals": [],
        }
    if audit_out:
        save_audit_bundle(audit_bundle, str(audit_out))

    return {
        "mode": mode,
        "task_id": task_id,
        "validator_hotkey": validator_hotkey,
        "rows": rows,
        "weights": weights,
        "grades": grades,
        "events": manager.events,
        "table": render_sim_table(rows),
        "sequence_seed": original.sequence_seed,
        "generator_seed": original.generator_seed,
        "difficulty": difficulty,
        "backdoor_type": audit_meta.get("backdoor_type"),
        "audit_bundle": audit_bundle,
        "audit_out": str(audit_out) if audit_out else None,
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
    lines.append("")
    lines.append(f"backdoor_type: {result.get('backdoor_type')}")
    lines.append(f"sequence_seed: {result.get('sequence_seed')}")
    if result.get("generator_seed"):
        lines.append(f"generator_seed: {result['generator_seed']}")
    bundle = result.get("audit_bundle") or {}
    reveals = bundle.get("reveals") or []
    lines.append(
        "post-reveal audit bundle: task source + ABI + bytecode + seeds + "
        f"{len(reveals)} revealed source(s) with scores"
    )
    if result.get("audit_out"):
        lines.append(f"audit bundle exported to: {result['audit_out']}")
    return "\n".join(lines)
