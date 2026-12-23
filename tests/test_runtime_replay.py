from __future__ import annotations

import json

import pytest

from validator.differential_replay import Anvil, run_replay
from validator.grading import (
    PROJECT_ROOT,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
)
from validator.state_snapshot import (
    RuntimeTask,
    load_runtime_task,
    materialise_runtime_task,
    snapshot_from_anvil_deployment,
    snapshot_from_fork,
)


def _source(name: str) -> str:
    return (PROJECT_ROOT / "contracts" / "fixtures" / f"{name}.sol").read_text(encoding="utf-8")


def test_runtime_task_artifact_has_code_and_constructor_storage():
    task = load_runtime_task(RUNTIME_TASK_PATH)
    assert task.type == "runtime"
    assert task.task_id == "MysteryToken"
    assert task.runtime_bytecode.startswith("0x")
    assert len(task.runtime_bytecode) > 100
    assert task.address is not None
    assert task.deployer is not None
    # owner (slot 4) was set by the constructor to the deployer address.
    owner_slot = "0x" + format(4, "064x")
    assert task.storage[owner_slot].endswith(task.deployer[2:])
    # totalSupply (slot 3) and balanceOf[owner] are preserved.
    total_supply_slot = "0x" + format(3, "064x")
    assert int(task.storage[total_supply_slot], 16) == 1_000_000 * 10**18
    assert len(task.storage) >= 6
    assert task.abi


def test_snapshot_from_local_anvil_matches_artifact():
    original = load_or_export_original()
    artifact = load_runtime_task(RUNTIME_TASK_PATH)
    snap = snapshot_from_anvil_deployment(
        original.creation_bytecode, task_id="MysteryToken", abi=original.abi
    )
    assert snap.runtime_bytecode == artifact.runtime_bytecode
    assert snap.storage == artifact.storage
    assert snap.address == artifact.address
    assert snap.deployer == artifact.deployer
    assert snap.abi == artifact.abi


def test_materialise_runtime_task_preserves_constructor_storage():
    task = load_runtime_task(RUNTIME_TASK_PATH)
    with Anvil() as chain:
        address = materialise_runtime_task(chain, task)
        code, err = chain.rpc("eth_getCode", [address, "latest"])
        assert err is None and code == task.runtime_bytecode
        owner_out, err = chain.rpc(
            "eth_call",
            [{"to": address, "data": "0x8da5cb5b"}, "latest"],  # owner()
        )
        assert err is None
        assert owner_out.lower().endswith(task.deployer[2:])
        supply_out, err = chain.rpc(
            "eth_call",
            [{"to": address, "data": "0x18160ddd"}, "latest"],  # totalSupply()
        )
        assert err is None
        assert int(supply_out, 16) == 1_000_000 * 10**18


def test_runtime_grading_matches_creation_grading(graded):
    runtime_original = load_runtime_original()
    for name in ["HonestRebuild", "SubtleBugRebuild", "MissingBackdoorRebuild", "ProxyCheater"]:
        creation = graded[name].breakdown
        runtime = grade_source(name, _source(name), runtime_original).breakdown
        assert runtime.total == pytest.approx(creation.total, abs=1e-9)
        assert runtime.behaviour == pytest.approx(creation.behaviour, abs=1e-9)
        assert runtime.abi_f1 == pytest.approx(creation.abi_f1, abs=1e-9)
        assert runtime.backdoor_ok == creation.backdoor_ok
        assert runtime.backdoor_cap_applied == creation.backdoor_cap_applied
        assert runtime.emission_weight == pytest.approx(creation.emission_weight, abs=1e-9)


def test_runtime_honest_high_and_missing_backdoor_capped():
    runtime_original = load_runtime_original()
    honest = grade_source("HonestRebuild", _source("HonestRebuild"), runtime_original)
    missing = grade_source("MissingBackdoorRebuild", _source("MissingBackdoorRebuild"), runtime_original)
    assert honest.breakdown.gates_passed
    assert honest.breakdown.total >= 0.95
    assert honest.replay is not None
    assert honest.replay.original_code_on_candidate == "0x"
    assert honest.replay.original_address == load_runtime_task(RUNTIME_TASK_PATH).address
    assert missing.breakdown.gates_passed
    assert missing.breakdown.backdoor_cap_applied
    assert missing.breakdown.total <= 0.40
    assert missing.breakdown.total == pytest.approx(0.40)


def test_runtime_isolation_blocks_proxy_cheater():
    task = load_runtime_task(RUNTIME_TASK_PATH)
    proxy = grade_source("ProxyCheater", _source("ProxyCheater"), load_runtime_original())
    assert proxy.compile.ok
    assert proxy.breakdown.total == 0.0
    # Even bypassing the anti-cheat gate, the candidate chain has no code at
    # the original's captured address.
    replay = run_replay(
        original_runtime_task=task,
        candidate_creation_hex=proxy.compile.creation_bytecode,
    )
    assert replay.original_address == task.address
    assert replay.original_code_on_candidate == "0x"
    assert replay.candidate_code_on_original == "0x"
    assert replay.raw_score == pytest.approx(0.0)
    assert replay.normalised_behaviour == pytest.approx(0.0)
    assert not replay.backdoor_ok

    with Anvil() as fresh_candidate_chain:
        code, err = fresh_candidate_chain.rpc("eth_getCode", [task.address, "latest"])
        assert err is None and code == "0x"


def test_candidate_runtime_task_is_supported():
    task = load_runtime_task(RUNTIME_TASK_PATH)
    candidate_task = RuntimeTask.from_dict(
        {**task.to_dict(), "address": "0x000000000000000000000000000000000000c0de"}
    )
    replay = run_replay(original_runtime_task=task, candidate_runtime_task=candidate_task)
    assert replay.raw_score == pytest.approx(1.0)
    assert replay.original_code_on_candidate == "0x"
    assert replay.candidate_address == "0x000000000000000000000000000000000000c0de"


def test_snapshot_from_fork_against_local_anvil_as_remote():
    original = load_or_export_original()
    with Anvil() as remote:
        from validator.differential_replay import deploy_raw

        address = deploy_raw(remote, remote.accounts[0], original.creation_bytecode)
        block, err = remote.rpc("eth_blockNumber", [])
        assert err is None
        block_number = int(block, 16)
        fork_task = snapshot_from_fork(
            f"http://127.0.0.1:{remote.port}",
            address,
            block_number=block_number,
            task_id="MysteryToken",
            abi=original.abi,
        )
    artifact = load_runtime_task(RUNTIME_TASK_PATH)
    assert fork_task.runtime_bytecode == artifact.runtime_bytecode
    assert fork_task.storage == artifact.storage
    assert fork_task.address == artifact.address
    assert fork_task.abi == original.abi

    # The forked snapshot grades identically to the creation-bytecode original.
    from validator.grading import original_from_runtime_task

    fork_original = original_from_runtime_task(fork_task)
    honest = grade_source("HonestRebuild", _source("HonestRebuild"), fork_original)
    assert honest.breakdown.total >= 0.95
