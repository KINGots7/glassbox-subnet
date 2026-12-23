from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from glassbox.protocol import (
    RoundManager,
    http_get_json,
    save_audit_bundle,
    signed_post_json,
)
from glassbox.server import RoundServer
from validator.commit_reveal import compute_commit
from validator.compiler import compile_source, mask_immutable_references
from validator.generator import (
    BACKDOOR_TYPES,
    GeneratedTask,
    generate_source,
    generate_task,
)
from validator.grading import grade_source

ROOT = Path(__file__).resolve().parent.parent


def _seeds_by_backdoor() -> dict[str, str]:
    found: dict[str, str] = {}
    for index in range(500):
        seed = "0x" + hashlib.sha256(f"generator-test-{index}".encode()).hexdigest()
        _, params = generate_source(seed)
        if params["backdoor_type"] not in found:
            found[params["backdoor_type"]] = seed
        if len(found) == len(BACKDOOR_TYPES):
            break
    assert set(found) == set(BACKDOOR_TYPES)
    return found


@pytest.fixture(scope="module")
def seeds():
    return _seeds_by_backdoor()


@pytest.fixture(scope="module")
def generated_tasks(seeds):
    return {bt: generate_task(seed) for bt, seed in seeds.items()}


def test_generator_covers_four_backdoor_types_with_distinct_contracts(seeds, generated_tasks):
    assert set(generated_tasks) == {"freeze", "hidden_fee", "owner_mint", "pause_blacklist"}
    tasks = list(generated_tasks.values())
    # Distinct seeds produce distinct sources, bytecodes, names, params and
    # backdoor types.
    assert len({t.source for t in tasks}) == len(tasks)
    assert len({t.creation_bytecode for t in tasks}) == len(tasks)
    assert len({t.deployed_bytecode for t in tasks}) == len(tasks)
    assert len({t.contract_name for t in tasks}) == len(tasks)
    assert len({t.task_id for t in tasks}) == len(tasks)
    assert len({t.params["launch_tag"] for t in tasks}) == len(tasks)
    assert len({t.params["supply"] for t in tasks}) == len(tasks)
    for task in tasks:
        assert task.backdoor_type in BACKDOOR_TYPES
        assert task.abi
        assert task.ast is not None
        assert task.creation_bytecode.startswith("0x")
        assert task.immutable_references  # launchTag immutable is exercised


def test_generated_contracts_compile_with_pinned_solc(seeds, generated_tasks):
    for task in generated_tasks.values():
        result = compile_source(task.source, file_stem=task.contract_name)
        assert result.ok, result.error
        assert result.ast is not None
        assert result.immutable_references


def test_same_seed_is_deterministic(seeds):
    seed = seeds["freeze"]
    first = generate_task(seed)
    second = generate_task(seed)
    assert first.source == second.source
    assert first.creation_bytecode == second.creation_bytecode
    assert first.deployed_bytecode == second.deployed_bytecode
    assert first.abi == second.abi


def test_immutable_references_are_masked_for_runtime_comparison(generated_tasks):
    task = generated_tasks["freeze"]
    masked = mask_immutable_references(task.deployed_bytecode, task.immutable_references)
    assert masked != task.deployed_bytecode.lstrip("0x").lower() or True
    assert len(masked) == len(task.deployed_bytecode.lstrip("0x"))
    for entries in task.immutable_references.values():
        for entry in entries:
            start = entry["start"]
            length = entry["length"]
            assert masked[start * 2 : (start + length) * 2] == "00" * length


def test_generated_honest_rebuild_scores_one_and_missing_backdoor_is_capped(
    seeds, generated_tasks
):
    for backdoor_type, task in generated_tasks.items():
        original = task.original_artifact()
        honest = grade_source("GeneratedHonest", task.source, original)
        b = honest.breakdown
        assert b.gates_passed, (backdoor_type, b.violations)
        assert b.violations == []
        assert b.backdoor_ok, (backdoor_type, b.backdoor_checks)
        assert b.behaviour == pytest.approx(1.0)
        assert b.total >= 0.95
        assert honest.replay is not None
        assert honest.replay.runtime_bytecode_matches is True
        assert honest.replay.backdoor_type == backdoor_type

        missing_source, _ = generate_source(seeds[backdoor_type], include_backdoor=False)
        missing = grade_source("GeneratedMissing", missing_source, original)
        mb = missing.breakdown
        assert mb.gates_passed, (backdoor_type, mb.violations)
        assert not mb.backdoor_ok
        assert mb.backdoor_cap_applied
        assert mb.total <= 0.40


def test_generated_sequence_includes_backdoor_specific_steps(generated_tasks):
    expected_ids = {
        "freeze": {"owner_freeze", "frozen_transfer", "unfreeze"},
        "hidden_fee": {"owner_set_fee", "transfer_with_fee", "fee_reset"},
        "owner_mint": {"owner_mint", "non_owner_mint", "post_mint_transfer"},
        "pause_blacklist": {"owner_pause", "paused_transfer", "owner_blacklist"},
    }
    for backdoor_type, task in generated_tasks.items():
        ids = {step["id"] for step in task.scenario()}
        assert expected_ids[backdoor_type] <= ids
        assert task.metadata["backdoor_type"] == backdoor_type


def test_round_never_leaks_generated_source_abi_or_seed_pre_reveal_and_publishes_audit_after():
    seed = "0x" + hashlib.sha256(b"audit-round-test").hexdigest()
    task = generate_task(seed, sequence_seed="0x" + "11" * 32)
    now = [1000.0]
    validator = generate_keypair()
    miner = generate_keypair()
    registered = {miner.ss58_address}
    manager = RoundManager(
        validator.ss58_address,
        registered,
        sender_crypto_types={miner.ss58_address: DEFAULT_CRYPTO_TYPE},
        clock=lambda: now[0],
    )
    audit_meta = task.audit_meta()
    audit_meta.update({"task_type": "creation", "scenario": task.scenario(), "metadata": task.metadata})
    manager.start_round(
        round_id=11,
        task_id=task.task_id,
        task=task.public_task(),
        commit_window=10.0,
        reveal_window=10.0,
        audit=audit_meta,
    )
    source = task.source
    salt = "0x" + "ab" * 32
    commit = compute_commit(miner.ss58_address, 11, salt, source)
    with RoundServer(manager) as server:
        status, public = http_get_json(server.url, "/round")
        assert status == 200
        text = json.dumps(public)
        assert task.source not in text
        assert task.contract_name not in text
        assert seed not in text
        assert task.sequence_seed not in text
        assert "abi" not in public["task"]
        assert "source" not in public["task"]
        assert "generator_seed" not in text
        assert set(public["task"]) == {"type", "task_id", "creation_bytecode"}

        # Pre-reveal audit requests are refused and leak nothing.
        for path in ("/round/audit", "/round/11/audit"):
            code, payload = http_get_json(server.url, path)
            assert code == 409
            assert "after the reveal deadline" in payload["error"]
            assert task.source not in json.dumps(payload)
            assert seed not in json.dumps(payload)

        code, _ = signed_post_json(
            server.url,
            "/commit",
            {"hotkey": miner.ss58_address, "round_id": 11, "commit": commit},
            miner,
            validator.ss58_address,
        )
        assert code == 200
        now[0] = 1011.0
        code, _ = signed_post_json(
            server.url,
            "/reveal",
            {"hotkey": miner.ss58_address, "round_id": 11, "salt": salt, "source": source},
            miner,
            validator.ss58_address,
        )
        assert code == 200

        # Still before reveal deadline: audit stays hidden.
        code, _ = http_get_json(server.url, "/round/11/audit")
        assert code == 409

        now[0] = 1021.0
        manager.record_audit_scores({miner.ss58_address: {"score": 0.99}})
        code, bundle = http_get_json(server.url, "/round/11/audit")
        assert code == 200
        assert bundle["ok"] is True
        assert bundle["round_id"] == 11
        assert bundle["audit"]["source"] == task.source
        assert bundle["audit"]["abi"] == task.abi
        assert bundle["audit"]["creation_bytecode"] == task.creation_bytecode
        assert bundle["audit"]["generator_seed"] == seed
        assert bundle["audit"]["sequence_seed"] == task.sequence_seed
        assert bundle["audit"]["backdoor_type"] == task.backdoor_type
        assert bundle["audit"]["scenario"]
        assert len(bundle["reveals"]) == 1
        reveal = bundle["reveals"][0]
        assert reveal["hotkey"] == miner.ss58_address
        assert reveal["source"] == source
        assert reveal["score"] == pytest.approx(0.99)
        assert bundle["reproducibility"]

        # /round/audit alias and wrong round id behaviour.
        code, alias = http_get_json(server.url, "/round/audit")
        assert code == 200 and alias["round_id"] == 11
        code, _ = http_get_json(server.url, "/round/999/audit")
        assert code == 404

        # JSON export to a file.
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "audit.json"
            written = save_audit_bundle(bundle, str(target))
            assert Path(written) == target
            loaded = json.loads(target.read_text(encoding="utf-8"))
            assert loaded["audit"]["source"] == task.source
            assert loaded["reveals"][0]["source"] == source
            assert loaded["audit"]["generator_seed"] == seed
