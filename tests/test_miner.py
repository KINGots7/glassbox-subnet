from __future__ import annotations

import time

import pytest

from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from glassbox.miner import FixtureSolver, LLMSolver, MinerRunner, SolverError
from glassbox.protocol import RoundManager, make_creation_task
from glassbox.server import RoundServer
from validator.grading import PROJECT_ROOT, load_or_export_original


def test_fixture_solver_maps_task_id_to_local_source():
    source = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text()
    solver = FixtureSolver(fixture_map={"MysteryToken": str(PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol")})
    assert solver.solve({"task_id": "MysteryToken"}) == source
    with pytest.raises(SolverError):
        solver.solve({"task_id": "Unknown"})


def test_llm_solver_fails_clearly_without_api_key(monkeypatch):
    monkeypatch.delenv("GLASSBOX_LLM_API_KEY", raising=False)
    with pytest.raises(SolverError) as exc:
        LLMSolver()
    assert "GLASSBOX_LLM_API_KEY" in str(exc.value)


def test_miner_runner_fixture_solver_commit_reveal_end_to_end():
    original = load_or_export_original()
    validator = generate_keypair()
    miner = generate_keypair()
    registered = {miner.ss58_address}
    manager = RoundManager(
        validator.ss58_address,
        registered,
        sender_crypto_types={miner.ss58_address: DEFAULT_CRYPTO_TYPE},
        clock=time.time,
    )
    manager.start_round(
        round_id=3,
        task_id="MysteryToken",
        task=make_creation_task("MysteryToken", original.creation_bytecode),
        commit_window=0.15,
        reveal_window=1.0,
    )
    solver = FixtureSolver(
        fixture_map={
            "MysteryToken": str(PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol")
        }
    )
    with RoundServer(manager) as server:
        runner = MinerRunner(server.url, miner, solver)
        result = runner.run_round()
    assert result["commit_status"] == "accepted"
    assert result["reveal_status"] == "accepted"
    accepted = manager.accepted_reveals()
    assert miner.ss58_address in accepted
    assert "contract HonestRebuild" in accepted[miner.ss58_address]["source"]


def _llm_with_script(responses, **kwargs):
    solver = LLMSolver(api_key="sk-test-secret-key", max_attempts=kwargs.pop("max_attempts", 4), **kwargs)
    calls = {"messages": []}

    def fake_complete(messages):
        calls["messages"].append([dict(m) for m in messages])
        index = len(calls["messages"]) - 1
        return responses[min(index, len(responses) - 1)]

    solver._complete = fake_complete
    return solver, calls


def test_llm_solver_repairs_broken_draft_then_succeeds():
    broken = "```solidity\n// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\ncontract Broken { this is not solidity }\n```"
    honest = "```solidity\n" + (
        PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol"
    ).read_text() + "\n```"
    solver, calls = _llm_with_script([broken, honest])
    source = solver.solve({"task_id": "RepairTask", "type": "creation", "creation_bytecode": "0x6000"})
    assert "contract HonestRebuild" in source
    assert len(calls["messages"]) == 2
    # Attempt 2 received the exact solc error as repair feedback.
    second_prompt = calls["messages"][1][-1]["content"]
    assert "failed validation on attempt 1" in second_prompt
    assert "Expected" in second_prompt or "ParserError" in second_prompt or "Error" in second_prompt
    assert solver.last_repair_feedback == ""
    # The API key never appears in solver state or messages.
    assert "sk-test-secret-key" not in repr(solver)
    assert "sk-test-secret-key" not in str(calls["messages"])


def test_llm_solver_feeds_back_anti_cheat_failure():
    assembly = "```solidity\n" + (
        PROJECT_ROOT / "contracts" / "fixtures" / "AssemblyCheater.sol"
    ).read_text() + "\n```"
    honest = "```solidity\n" + (
        PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol"
    ).read_text() + "\n```"
    solver, calls = _llm_with_script([assembly, honest])
    source = solver.solve({"task_id": "RepairAntiCheat", "type": "creation", "creation_bytecode": "0x6000"})
    assert "contract HonestRebuild" in source
    assert len(calls["messages"]) == 2
    assert "anti-cheat gate failed" in calls["messages"][1][-1]["content"]
    assert "inline assembly" in calls["messages"][1][-1]["content"]


def test_llm_solver_gives_up_after_max_attempts_without_leaking_key():
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract StillBroken { nope nope }\n```"
    solver, calls = _llm_with_script([broken], max_attempts=2)
    with pytest.raises(SolverError) as exc:
        solver.solve({"task_id": "GiveUp", "type": "creation", "creation_bytecode": "0x6000"})
    assert len(calls["messages"]) == 2
    message = str(exc.value)
    assert "after 2 attempt" in message
    assert "sk-test-secret-key" not in message
    assert "sk-test-secret-key" not in solver.last_repair_feedback
