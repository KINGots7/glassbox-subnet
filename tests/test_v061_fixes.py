"""v0.6.1 fixes: critical-invariant cap, stronger mutation coverage, task pool.

These tests use real Foundry compilation + isolated-Anvil differential replay
where noted.
"""

from __future__ import annotations

import argparse
import hashlib
import re

import pytest

from validator.differential_replay import BehaviourScore, StepResult, compute_behaviour
from validator.generator import generate_source, generate_task
from validator.grading import PROJECT_ROOT, grade_source
from validator.scoring import CRITICAL_INVARIANT_CAP, compute_score

POOL_DIR = PROJECT_ROOT / "tests" / "fixtures" / "task_pool"


def _seed(label: str, index: int) -> str:
    return "0x" + hashlib.sha256(f"{label}-{index}".encode()).hexdigest()


def _find_seed(predicate, label: str, limit: int = 4000) -> tuple[str, dict]:
    for index in range(limit):
        seed = _seed(label, index)
        _, params = generate_source(seed)
        if predicate(params):
            return seed, params
    raise AssertionError(f"no seed matching predicate for {label}")


def _failed_ids(result) -> set[str]:
    assert result.replay is not None
    return {c["id"] for c in result.replay.checks if not c["passed"]}


def _function_block(source: str, name: str) -> str:
    match = re.search(rf"(    function {name}\(.*?\n    \}})", source, flags=re.DOTALL)
    assert match, f"function {name} not found"
    return match.group(1)


def _replace_in_function(source: str, name: str, transform) -> str:
    block = _function_block(source, name)
    mutated = transform(block)
    assert mutated != block, f"mutation did not change {name}"
    return source.replace(block, mutated)


def _drop_lines(block: str, predicate) -> str:
    lines = [line for line in block.splitlines() if not predicate(line)]
    assert len(lines) < len(block.splitlines())
    return "\n".join(lines)


def _grade_pair(seed: str, label: str, mutate):
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source(f"{label}Honest", task.source, original)
    assert honest.breakdown.gates_passed, honest.breakdown.violations
    assert honest.breakdown.total >= 0.95
    assert honest.breakdown.critical_invariant_ok, honest.breakdown.critical_failures
    mutated = mutate(task.source)
    assert mutated != task.source
    result = grade_source(label, mutated, original)
    assert result.breakdown.gates_passed, result.breakdown.violations
    return honest, result


# --------------------------------------------------------------------------
# Fix 1: critical-invariant score cap (<= 0.50)
# --------------------------------------------------------------------------


def test_critical_cap_scoring_rules():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=True,
        original_has_backdoor=True,
        critical_invariant_failed=True,
        critical_failures=["allowance:allowance_2"],
    )
    assert not b.critical_invariant_ok
    assert b.critical_cap_applied
    assert b.total == pytest.approx(CRITICAL_INVARIANT_CAP)
    assert b.total <= 0.50
    assert b.emission_weight == pytest.approx(0.50 ** 3)

    # The stricter 0.40 backdoor cap wins when both apply.
    both = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=False,
        original_has_backdoor=True,
        critical_invariant_failed=True,
        critical_failures=["access_control:non_owner_freeze"],
    )
    assert both.backdoor_cap_applied and both.critical_cap_applied
    assert both.total == pytest.approx(0.40)

    # Gate failures still zero.
    gated = compute_score(
        anti_cheat_ok=False,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=True,
        critical_invariant_failed=True,
    )
    assert gated.total == 0.0


def test_behaviour_score_attribute_carries_critical_cap():
    scenario = [
        {
            "id": "allowance_2",
            "group": "transferFrom",
            "kind": "view",
            "caller": "owner",
            "sig": "allowance(address,address)",
            "args": [],
            "critical": ["allowance"],
        },
        {
            "id": "transfer_from_ok",
            "group": "transferFrom",
            "kind": "tx",
            "caller": "alice",
            "sig": "transferFrom(address,address,uint256)",
            "args": [],
        },
    ]
    original = {
        "allowance_2": StepResult(ok=True, output="0x01"),
        "transfer_from_ok": StepResult(ok=True, call_ok=True, call_output="0x01"),
    }
    candidate = {
        "allowance_2": StepResult(ok=True, output="0x02"),
        "transfer_from_ok": StepResult(ok=True, call_ok=True, call_output="0x01"),
    }
    raw, _, _ = compute_behaviour(original, candidate, scenario)
    assert isinstance(raw, BehaviourScore)
    assert raw.critical_invariant_failed
    assert "allowance:allowance_2" in raw.critical_failures
    # compute_score picks the flag up from behaviour_raw alone (the mutation
    # check's calling convention).
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=raw,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=True,
        original_has_backdoor=True,
    )
    assert b.critical_cap_applied
    assert b.total <= 0.50


def test_allowance_not_reduced_in_transferfrom_is_capped():
    seed, _ = _find_seed(lambda p: True, "v061-allowance")

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "transferFrom",
            lambda block: _drop_lines(
                block, lambda line: "allowance[" in line and "-=" in line
            ),
        )

    honest, result = _grade_pair(seed, "AllowanceNotReduced", mutate)
    b = result.breakdown
    assert not b.critical_invariant_ok
    assert any(f.startswith("allowance:") for f in b.critical_failures)
    assert b.critical_cap_applied
    assert b.total <= 0.50
    assert b.total < honest.breakdown.total


def test_dropping_only_owner_access_control_is_capped():
    seed, _ = _find_seed(lambda p: True, "v061-onlyowner")

    def mutate(source: str) -> str:
        # Drop the onlyOwner require from the first admin function that has it.
        lines = source.splitlines()
        for i, line in enumerate(lines):
            if 'require(msg.sender == owner, "not owner");' in line:
                return "\n".join(lines[:i] + lines[i + 1 :])
        raise AssertionError("no onlyOwner check found")

    honest, result = _grade_pair(seed, "DroppedOnlyOwner", mutate)
    b = result.breakdown
    assert not b.critical_invariant_ok
    assert any(f.startswith("access_control:") for f in b.critical_failures)
    assert b.critical_cap_applied
    assert b.total <= 0.50
    assert b.total < honest.breakdown.total


def test_burn_supply_conservation_break_is_capped():
    seed, _ = _find_seed(lambda p: p["features"]["burn_on_transfer"], "v061-burn")

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "transfer",
            lambda block: _drop_lines(block, lambda line: "totalSupply -= burn" in line),
        )

    honest, result = _grade_pair(seed, "BurnSupplyBroken", mutate)
    b = result.breakdown
    assert not b.critical_invariant_ok
    assert any(
        f.startswith("conservation:") and "total_supply" in f for f in b.critical_failures
    )
    assert b.critical_cap_applied
    assert b.total <= 0.50
    assert b.total < honest.breakdown.total


# --------------------------------------------------------------------------
# Fix 2: newly covered mutation scenarios (real Foundry grading)
# --------------------------------------------------------------------------


def test_blacklisted_approve_is_caught():
    seed, _ = _find_seed(lambda p: "pause_blacklist" in p["backdoor_types"], "v061-bl-approve")

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "approve",
            lambda block: _drop_lines(block, lambda line: "account blacklisted" in line),
        )

    _, result = _grade_pair(seed, "BlacklistedApprove", mutate)
    assert "blacklisted_approve" in _failed_ids(result)
    assert result.breakdown.total < 1.0


def test_fee_cap_on_transferfrom_is_caught():
    seed, _ = _find_seed(lambda p: p["features"]["transfer_fee"], "v061-fee-tf")

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "transferFrom",
            lambda block: _drop_lines(
                block, lambda line: line.strip().startswith("if (fee >")
            ),
        )

    _, result = _grade_pair(seed, "FeeCapTransferFrom", mutate)
    assert "transfer_fee_cap_from" in _failed_ids(result)
    assert result.breakdown.total < 1.0


def test_wallet_limit_with_large_max_wallet_is_caught():
    seed, params = _find_seed(
        lambda p: p["features"]["max_wallet_limit"]
        and not p["features"]["max_tx_limit"]
        and p["max_wallet"] * 2 == p["supply"],
        "v061-large-wallet",
    )
    assert params["max_wallet"] == params["supply"] // 2

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "transferFrom",
            lambda block: _drop_lines(block, lambda line: "wallet limit" in line),
        )

    _, result = _grade_pair(seed, "LargeWalletLimitDropped", mutate)
    assert "max_wallet_transfer_from_above" in _failed_ids(result)
    assert result.breakdown.total < 1.0


def test_owner_exemption_vs_applying_wallet_limit_to_owner_is_caught():
    seed, _ = _find_seed(lambda p: p["features"]["max_wallet_limit"], "v061-owner-exempt")

    def apply_to_owner(block: str) -> str:
        out = []
        for line in block.splitlines():
            if "wallet limit" in line and "!= owner" in line:
                line = re.sub(r"if \(.*?\) \{ (.*) \}", r"\1", line)
            out.append(line)
        return "\n".join(out)

    def mutate(source: str) -> str:
        source = _replace_in_function(source, "transfer", apply_to_owner)
        return _replace_in_function(source, "transferFrom", apply_to_owner)

    _, result = _grade_pair(seed, "WalletLimitAppliesToOwner", mutate)
    failed = _failed_ids(result)
    assert "max_wallet_transfer_owner_exempt" in failed
    assert "max_wallet_transfer_from_owner_exempt" in failed
    assert result.breakdown.total < 1.0


def test_cooldown_off_by_one_is_caught():
    seed, _ = _find_seed(lambda p: p["features"]["transfer_cooldown"], "v061-cooldown")

    def mutate(source: str) -> str:
        return _replace_in_function(
            source,
            "transfer",
            lambda block: "\n".join(
                line.replace(">=", ">") if "transfer cooldown" in line else line
                for line in block.splitlines()
            ),
        )

    _, result = _grade_pair(seed, "CooldownOffByOne", mutate)
    failed = _failed_ids(result)
    assert "cooldown_exact_transfer" in failed
    # The immediate follow-up still reverts in both original and mutant.
    assert "cooldown_second_transfer" not in failed
    assert result.breakdown.total < 1.0


def test_sender_blacklisted_check_is_not_masked():
    seed, _ = _find_seed(lambda p: "pause_blacklist" in p["backdoor_types"], "v061-bl-sender")

    def drop_sender(block: str, sender_expr: str) -> str:
        out = []
        for line in block.splitlines():
            if "account blacklisted" in line:
                line = re.sub(rf"![\w.]+\[{sender_expr}\] && ", "", line)
            out.append(line)
        return "\n".join(out)

    def mutate_transfer_from(source: str) -> str:
        block = _function_block(source, "transferFrom")
        sender = re.search(r"function transferFrom\(address (\w+),", block).group(1)
        return _replace_in_function(
            source, "transferFrom", lambda b: drop_sender(b, sender)
        )

    def mutate(source: str) -> str:
        source = _replace_in_function(
            source, "transfer", lambda block: drop_sender(block, "msg.sender")
        )
        return mutate_transfer_from(source)

    _, result = _grade_pair(seed, "SenderBlacklistIgnored", mutate)
    failed = _failed_ids(result)
    assert "blacklisted_transfer" in failed
    assert "blacklisted_sender_transfer_from" in failed
    assert result.breakdown.total < 1.0


# --------------------------------------------------------------------------
# Fix 3: experimental task pool, no re-pick, exhaustion fallback
# --------------------------------------------------------------------------


def test_task_pool_never_repicks_and_reports_exhaustion():
    from glassbox.validator_node import TaskPool, load_task_pool

    pool = load_task_pool(POOL_DIR)
    entry = pool.entries[0]
    # Duplicate the entry so the pool holds two bundles with the same task_id;
    # it must still be served at most once.
    pool = TaskPool([entry, dict(entry)])
    assert not pool.exhausted
    first = pool.choose()
    assert first is not None and first["task_id"] == entry["task_id"]
    assert pool.choose() is None
    assert pool.exhausted
    assert pool.served == {entry["task_id"]}


def test_live_rounds_fall_back_to_generated_when_pool_exhausted(monkeypatch):
    import glassbox.validator_node as vn

    # Always prefer the pool when it is non-empty.
    monkeypatch.setattr(vn.secrets, "randbelow", lambda n: 0)
    args = argparse.Namespace(
        task="generated",
        seed=None,
        seed_file=None,
        generator_seed=None,
        sequence_seed=None,
        runtime_task_path=None,
        task_pool=str(POOL_DIR),
        rounds=0,
    )
    iterator = vn.live_round_bundles(args, rounds=0)
    bundles = [next(iterator) for _ in range(3)]
    task_ids = [b[2] for b in bundles]
    assert task_ids[0] == "DemoMysteryToken"
    # The single pool contract is never served twice; later rounds fall back
    # to fresh generated contracts.
    assert task_ids.count("DemoMysteryToken") == 1
    assert all(tid.startswith("GeneratedTask-") for tid in task_ids[1:])
    seeds = [b[0].sequence_seed for b in bundles]
    assert len(set(seeds)) == len(seeds)


def test_task_pool_cli_help_is_labelled_experimental():
    from glassbox.cli import _build_parser

    parser = _build_parser()
    args = parser.parse_args(["validator", "serve", "--task-pool", str(POOL_DIR)])
    assert args.task_pool == str(POOL_DIR)
    validator_parser = None
    for action in parser._subparsers._group_actions:
        if "validator" in action.choices:
            validator_parser = action.choices["validator"]
    assert validator_parser is not None
    serve_parser = None
    for action in validator_parser._subparsers._group_actions:
        if "serve" in action.choices:
            serve_parser = action.choices["serve"]
    assert serve_parser is not None
    help_text = serve_parser.format_help()
    assert "EXPERIMENTAL" in help_text
    assert "fall back" in help_text.lower()
    assert "--task-pool" in help_text
