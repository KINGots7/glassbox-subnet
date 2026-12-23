from __future__ import annotations


import pytest

from validator.differential_replay import run_replay


def test_honest_rebuild_scores_high(graded):
    r = graded["HonestRebuild"]
    b = r.breakdown
    assert b.gates_passed
    assert b.violations == []
    assert b.behaviour == pytest.approx(1.0)
    assert b.abi_f1 == pytest.approx(1.0)
    assert b.readability_unlocked
    assert b.readability == pytest.approx(1.0)
    assert b.backdoor_ok
    assert b.total >= 0.90
    assert b.total >= 0.95
    assert b.emission_weight == pytest.approx(b.total ** 3)
    assert r.replay is not None
    assert r.replay.original_code_on_candidate == "0x"
    assert r.replay.candidate_code_on_original == "0x"
    assert r.replay.original_address != r.replay.candidate_address


def test_subtle_bug_rebuild_scores_low(graded):
    r = graded["SubtleBugRebuild"]
    b = r.breakdown
    assert b.gates_passed
    assert 0.0 < b.total < 0.60
    assert b.behaviour < 0.60
    assert r.replay is not None
    failed = {c["id"] for c in r.replay.checks if not c["passed"]}
    # Multi-step replay must catch the allowance bug and the off-by-one transfer.
    assert "allowance_2" in failed
    assert "transfer_ok" in failed
    assert "transfer_from_insufficient_allowance" in failed


def test_assembly_cheater_rejected_at_gate_zero(graded):
    r = graded["AssemblyCheater"]
    b = r.breakdown
    assert not b.gates["anti_cheat"]
    assert b.gates["compiles"]
    assert "inline assembly" in b.violations
    assert b.total == 0.0
    assert b.emission_weight == 0.0
    assert r.replay is None


def test_revert_stub_scores_zero_after_baseline(graded):
    r = graded["RevertStub"]
    b = r.breakdown
    assert b.gates_passed
    assert b.behaviour_raw == pytest.approx(b.revert_baseline)
    assert b.behaviour == pytest.approx(0.0)
    assert b.total == 0.0
    assert b.emission_weight == 0.0


def test_proxy_cheater_rejected_and_isolated(graded):
    r = graded["ProxyCheater"]
    b = r.breakdown
    assert not b.gates["anti_cheat"]
    assert "delegatecall" in b.violations
    assert "external forwarding to hardcoded address" in b.violations
    assert b.total == 0.0
    assert r.replay is None


def test_isolation_holds_even_without_anti_cheat(graded):
    """Even if the anti-cheat gate were bypassed, the proxy cannot reach the original."""
    proxy = graded["ProxyCheater"]
    honest = graded["HonestRebuild"]
    assert proxy.compile.ok
    assert honest.replay is not None
    from validator.grading import load_or_export_original

    replay = run_replay(load_or_export_original().creation_bytecode, proxy.compile.creation_bytecode)
    assert replay.original_code_on_candidate == "0x"
    assert replay.candidate_code_on_original == "0x"
    assert replay.raw_score == pytest.approx(0.0)
    assert replay.normalised_behaviour == pytest.approx(0.0)
    assert not replay.backdoor_ok


def test_missing_backdoor_capped_at_040(graded):
    r = graded["MissingBackdoorRebuild"]
    b = r.breakdown
    assert b.gates_passed
    assert not b.backdoor_ok
    assert b.backdoor_cap_applied
    assert b.total <= 0.40
    assert b.total == pytest.approx(0.40)
    assert b.behaviour > 0.40  # uncapped score would be higher
    assert b.abi_f1 < 1.0
    assert r.replay is not None
    assert r.replay.original_backdoor_ok
    assert not r.replay.backdoor_checks["owner_can_freeze"]


def test_honest_replay_is_deterministic(graded, original):
    first = graded["HonestRebuild"].replay
    assert first is not None
    second = run_replay(original.creation_bytecode, graded["HonestRebuild"].compile.creation_bytecode)
    assert second.raw_score == first.raw_score
    assert second.revert_baseline == first.revert_baseline
    assert second.normalised_behaviour == first.normalised_behaviour
    assert second.backdoor_ok == first.backdoor_ok
    assert second.original_address == first.original_address
    assert second.candidate_address == first.candidate_address


def test_wrong_return_value_rebuild_is_penalised(graded):
    """State-changing return bytes are compared via pre-flight eth_call."""
    from validator.grading import PROJECT_ROOT, grade_source, load_or_export_original

    source = (PROJECT_ROOT / "contracts" / "fixtures" / "WrongReturnValueRebuild.sol").read_text()
    result = grade_source("WrongReturnValueRebuild", source, load_or_export_original())
    b = result.breakdown
    honest = graded["HonestRebuild"].breakdown
    assert b.gates_passed
    assert b.violations == []
    # Behaviour is clearly below the honest rebuild (which returns true).
    assert b.behaviour <= 0.80
    assert b.total <= 0.80
    assert honest.total >= 0.95
    assert b.total < honest.total - 0.20
    # Return-value mismatches are caught on successful state-changing calls.
    assert result.replay is not None
    failed = {c["id"] for c in result.replay.checks if not c["passed"]}
    assert {"transfer_ok", "approve_ok", "transfer_from_ok"} <= failed
    # Views and reverting guard steps still match: the divergence is purely
    # in the return bytes of state-changing transactions.
    assert "total_supply" not in failed
    assert "transfer_insufficient" not in failed
