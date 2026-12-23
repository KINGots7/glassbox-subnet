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
