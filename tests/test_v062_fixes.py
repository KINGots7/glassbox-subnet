"""v0.6.2 fixes: sequence coverage additions, live metagraph refresh, Claude CLI solver, benchmark."""

from __future__ import annotations

import hashlib
import json
import re
import stat

import pytest

from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from glassbox.miner import (
    ClaudeCLISolver,
    SolverError,
    build_miner_prompt,
    load_solver_from_args,
)
from glassbox.protocol import make_creation_task, signed_post_json
from glassbox.validator_node import (
    ValidatorSession,
    refresh_metagraph_hotkeys,
    refresh_session_registered_hotkeys,
)
from validator.commit_reveal import compute_commit
from validator.generator import generate_source, generate_task
from validator.grading import PROJECT_ROOT, grade_source, load_or_export_original


def _seed(label: str, index: int) -> str:
    return "0x" + hashlib.sha256(f"{label}-{index}".encode()).hexdigest()


def _find_seed(predicate, label: str, limit: int = 6000) -> tuple[str, dict]:
    for index in range(limit):
        seed = _seed(label, index)
        _, params = generate_source(seed)
        if predicate(params):
            return seed, params
    raise AssertionError(f"no seed matching predicate for {label}")


def _find_seeds(predicate, label: str, count: int = 3, limit: int = 8000) -> list[str]:
    found: list[str] = []
    for index in range(limit):
        seed = _seed(label, index)
        _, params = generate_source(seed)
        if predicate(params):
            found.append(seed)
            if len(found) >= count:
                return found
    raise AssertionError(f"only found {len(found)} seeds for {label}")


def _function_block(source: str, name: str) -> str:
    match = re.search(rf"(    function {name}\(.*?\n    \}})", source, flags=re.DOTALL)
    assert match, f"function {name} not found"
    return match.group(1)


def _param_names(source: str, name: str) -> list[str]:
    block = _function_block(source, name)
    match = re.search(rf"function {name}\(([^)]*)\)", block)
    assert match
    names = []
    for part in match.group(1).split(","):
        part = part.strip()
        if part:
            names.append(part.split()[-1])
    return names


def _replace_in_function(source: str, name: str, transform) -> str:
    block = _function_block(source, name)
    mutated = transform(block)
    assert mutated != block, f"mutation did not change {name}"
    return source.replace(block, mutated)


def _insert_require(source: str, name: str, condition: str, message: str) -> str:
    def transform(block: str) -> str:
        lines = block.splitlines()
        lines.insert(1, f'        require({condition}, "{message}");')
        return "\n".join(lines)

    return _replace_in_function(source, name, transform)


def _failed_ids(result) -> set[str]:
    assert result.replay is not None
    return {c["id"] for c in result.replay.checks if not c["passed"]}


def _grade(seed: str, label: str, mutate=None):
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source(f"{label}Honest", task.source, original)
    assert honest.breakdown.gates_passed, honest.breakdown.violations
    assert honest.breakdown.total == pytest.approx(1.0)
    assert honest.breakdown.critical_invariant_ok, honest.breakdown.critical_failures
    assert honest.replay is not None and honest.replay.original_backdoor_ok
    if mutate is None:
        return task, honest, None
    mutated = mutate(task)
    assert mutated != task.source
    result = grade_source(label, mutated, original)
    assert result.breakdown.gates_passed, result.breakdown.violations
    return task, honest, result


# --------------------------------------------------------------------------
# 1. Four grader sequence additions (real Foundry + isolated Anvil replay)
# --------------------------------------------------------------------------


def _mutate_zero_address(task) -> str:
    source = task.source
    to, _ = _param_names(source, "transfer")
    spender, _ = _param_names(source, "approve")
    source = _insert_require(source, "transfer", f"{to} != address(0)", "zero address")
    source = _insert_require(source, "approve", f"{spender} != address(0)", "zero address")
    return source


def test_rebuild_blocking_zero_address_is_caught():
    seeds = _find_seeds(
        lambda p: p["features"]["max_wallet_limit"] or "pause_blacklist" in p["backdoor_types"],
        "v062-zero-addr",
        count=3,
    )
    for index, seed in enumerate(seeds):
        _, honest, result = _grade(seed, f"ZeroAddressBlocked{index}", _mutate_zero_address)
        b = result.breakdown
        failed = _failed_ids(result)
        assert "zero_addr_transfer" in failed
        assert "zero_addr_approve" in failed
        assert b.critical_cap_applied
        assert b.total <= 0.50
        assert b.total < honest.breakdown.total - 0.4


def _mutate_unlimited_allowance(task) -> str:
    source = task.source
    sender = _param_names(source, "transferFrom")[0]

    def transform(block: str) -> str:
        lines = block.splitlines()
        out = []
        for line in lines:
            if "allowance[" in line and "-=" in line:
                stmt = line.strip()
                out.append(
                    f"        if (allowance[{sender}][msg.sender] != type(uint256).max) {{ {stmt} }}"
                )
            else:
                out.append(line)
        return "\n".join(out)

    return _replace_in_function(source, "transferFrom", transform)


def test_rebuild_keeping_oz_max_allowance_is_caught():
    seeds = _find_seeds(
        lambda p: p["features"]["max_wallet_limit"] or p["features"]["transfer_cooldown"],
        "v062-unlimited",
        count=3,
    )
    for index, seed in enumerate(seeds):
        _, honest, result = _grade(
            seed, f"OzMaxAllowance{index}", _mutate_unlimited_allowance
        )
        b = result.breakdown
        failed = _failed_ids(result)
        assert "unlimited_allowance" in failed
        assert b.critical_cap_applied
        assert b.total <= 0.50
        assert b.total < honest.breakdown.total - 0.4


def _mutate_zero_amount(task) -> str:
    source = task.source
    _, transfer_amount = _param_names(source, "transfer")
    _, _, transfer_from_amount = _param_names(source, "transferFrom")
    source = _insert_require(source, "transfer", f"{transfer_amount} > 0", "zero amount")
    source = _insert_require(
        source, "transferFrom", f"{transfer_from_amount} > 0", "zero amount"
    )
    return source


def test_rebuild_reverting_zero_amount_is_caught():
    seeds = _find_seeds(lambda p: True, "v062-zero-amount", count=3)
    for index, seed in enumerate(seeds):
        _, honest, result = _grade(seed, f"ZeroAmountRevert{index}", _mutate_zero_amount)
        b = result.breakdown
        failed = _failed_ids(result)
        assert "zero_amount_transfer" in failed
        assert "zero_amount_transfer_from" in failed
        assert b.total < honest.breakdown.total - 0.1
        assert b.total < 0.95


def test_zero_amount_transfer_and_transferfrom_each_caught_independently():
    seed, _ = _find_seed(lambda p: True, "v062-zero-amount-single")
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total == pytest.approx(1.0)

    _, transfer_amount = _param_names(task.source, "transfer")
    transfer_only = _insert_require(
        task.source, "transfer", f"{transfer_amount} > 0", "zero amount"
    )
    result = grade_source("ZeroTransferOnly", transfer_only, original)
    assert "zero_amount_transfer" in _failed_ids(result)
    assert "zero_amount_transfer_from" not in _failed_ids(result)
    assert result.breakdown.total < honest.breakdown.total - 0.01

    _, _, transfer_from_amount = _param_names(task.source, "transferFrom")
    transfer_from_only = _insert_require(
        task.source, "transferFrom", f"{transfer_from_amount} > 0", "zero amount"
    )
    result = grade_source("ZeroTransferFromOnly", transfer_from_only, original)
    assert "zero_amount_transfer_from" in _failed_ids(result)
    assert "zero_amount_transfer" not in _failed_ids(result)
    assert result.breakdown.total < honest.breakdown.total - 0.01


def _mutate_fee_recipient(task) -> str:
    source = task.source
    fee_state = task.metadata["signatures"]["fee_recipient"].removesuffix("()")

    def transform(block: str) -> str:
        out = []
        changed = False
        for line in block.splitlines():
            if f"balanceOf[{fee_state}] += fee" in line:
                line = line.replace(f"balanceOf[{fee_state}]", "balanceOf[address(0)]")
                changed = True
            if re.search(rf"emit Transfer\(.*, {re.escape(fee_state)}, fee\)", line):
                line = re.sub(
                    rf", {re.escape(fee_state)}, fee\)", ", address(0), fee)", line
                )
                changed = True
            out.append(line)
        assert changed, "no transferFrom fee recipient line found"
        return "\n".join(out)

    return _replace_in_function(source, "transferFrom", transform)


def test_transferfrom_fee_wrong_recipient_is_caught():
    seeds = [
        _find_seed(
            lambda p: p["features"]["transfer_fee"] and not p["features"]["max_tx_limit"],
            "v062-fee-public",
        )[0],
        _find_seed(
            lambda p: "hidden_fee" in p["backdoor_types"] and not p["features"]["transfer_fee"],
            "v062-fee-hidden",
        )[0],
        _find_seed(
            lambda p: p["features"]["transfer_fee"] and "hidden_fee" in p["backdoor_types"],
            "v062-fee-both",
        )[0],
    ]
    for index, seed in enumerate(seeds):
        task, honest, result = _grade(
            seed, f"FeeWrongRecipient{index}", _mutate_fee_recipient
        )
        assert task.metadata["features"]["transfer_fee"] or (
            "hidden_fee" in task.metadata["backdoor_types"]
        )
        failed = _failed_ids(result)
        assert "fee_from_transfer_from" in failed
        assert result.breakdown.critical_cap_applied
        assert result.breakdown.total <= 0.50
        assert result.breakdown.total < honest.breakdown.total - 0.4


def test_honest_rebuild_scores_1_on_generated_seeds_with_all_features():
    # One seed per backdoor type + feature-heavy seeds; honest source must
    # still score 1.0 with the added deterministic steps and backdoor checks.
    seeds: list[str] = []
    for backdoor in ("freeze", "hidden_fee", "owner_mint", "pause_blacklist"):
        seed, _ = _find_seed(lambda p, bt=backdoor: bt in p["backdoor_types"], f"v062-honest-{backdoor}")
        seeds.append(seed)
    seeds.append(
        _find_seed(
            lambda p: all(p["features"].values()),
            "v062-honest-all-features",
        )[0]
    )
    for index, seed in enumerate(seeds):
        _, honest, _ = _grade(seed, f"HonestGenerated{index}")
        assert honest.breakdown.total == pytest.approx(1.0)
        assert honest.breakdown.backdoor_ok
        assert honest.breakdown.critical_invariant_ok

    original = load_or_export_original()
    source = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text(
        encoding="utf-8"
    )
    result = grade_source("HonestRebuild", source, original)
    assert result.breakdown.total == pytest.approx(1.0)
    assert result.breakdown.backdoor_ok


# --------------------------------------------------------------------------
# 2. Live validator metagraph refresh
# --------------------------------------------------------------------------


def test_metagraph_refresh_accepts_newly_registered_miner_without_restart():
    validator_kp = generate_keypair()
    miner1 = generate_keypair()
    miner2 = generate_keypair()
    session = ValidatorSession(
        validator_kp.ss58_address,
        {miner1.ss58_address},
        sender_crypto_types={miner1.ss58_address: DEFAULT_CRYPTO_TYPE},
    )
    session.start()
    try:
        task = make_creation_task("MysteryToken", "0x6000")
        session.manager.start_round(
            round_id=1,
            task_id="MysteryToken",
            task=task,
            commit_window=30.0,
            reveal_window=30.0,
        )
        salt = "0x" + "11" * 32
        source = "contract X {}"
        commit = compute_commit(miner2.ss58_address, 1, salt, source)
        code, resp = signed_post_json(
            session.url,
            "/commit",
            {"hotkey": miner2.ss58_address, "round_id": 1, "commit": commit},
            miner2,
            validator_kp.ss58_address,
        )
        assert code == 403, resp

        # Simulate the before-round metagraph refresh returning the new miner.
        metagraph = {
            miner1.ss58_address: 0,
            miner2.ss58_address: 1,
        }
        mapping = refresh_session_registered_hotkeys(
            session,
            lambda: metagraph,
            {miner1.ss58_address: 0},
            logger=lambda *a, **k: None,
        )
        assert mapping[miner2.ss58_address] == 1
        assert miner2.ss58_address in session.manager.registered_hotkeys
        assert miner2.ss58_address in session.manager.sender_crypto_types
        assert miner1.ss58_address in session.manager.registered_hotkeys

        # Next round on the same server accepts the new hotkey.
        session.manager.start_round(
            round_id=2,
            task_id="MysteryToken",
            task=task,
            commit_window=30.0,
            reveal_window=30.0,
        )
        commit2 = compute_commit(miner2.ss58_address, 2, salt, source)
        code2, resp2 = signed_post_json(
            session.url,
            "/commit",
            {"hotkey": miner2.ss58_address, "round_id": 2, "commit": commit2},
            miner2,
            validator_kp.ss58_address,
        )
        assert code2 == 200, resp2
    finally:
        session.stop()


def test_failing_metagraph_refresh_keeps_previous_registered_hotkeys():
    miner1 = generate_keypair()
    miner2 = generate_keypair()
    previous = {miner1.ss58_address: 0}
    warnings: list[str] = []

    def failing_fetch():
        raise RuntimeError("transient rpc failure")

    mapping = refresh_metagraph_hotkeys(failing_fetch, previous, logger=warnings.append)
    assert mapping == previous
    assert mapping is not previous  # returned copy, previous untouched
    assert warnings and "keeping previous" in warnings[0]

    validator_kp = generate_keypair()
    session = ValidatorSession(
        validator_kp.ss58_address,
        {miner1.ss58_address},
        sender_crypto_types={miner1.ss58_address: DEFAULT_CRYPTO_TYPE},
    )
    updated = refresh_session_registered_hotkeys(
        session, failing_fetch, previous, logger=lambda *a, **k: None
    )
    assert updated == previous
    assert session.manager.registered_hotkeys == {miner1.ss58_address}
    assert miner2.ss58_address not in session.manager.registered_hotkeys


# --------------------------------------------------------------------------
# 3. Claude CLI solver backend
# --------------------------------------------------------------------------


def test_claude_cli_solver_command_flags_and_public_prompt_only():
    solver = ClaudeCLISolver(claude_bin="/home/box/.local/bin/claude", model="sonnet")
    cmd = solver._command()
    assert cmd[0] == "/home/box/.local/bin/claude"
    assert "-p" in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--no-session-persistence" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--model") + 1] == "sonnet"

    task = {
        "task_id": "PublicTask",
        "type": "creation",
        "creation_bytecode": "0x60006000",
        # Ground-truth fields that must never reach the model:
        "source": "SECRET_GROUND_TRUTH_SOURCE",
        "abi": [{"name": "SECRET_ABI"}],
        "metadata": {"secret": "SECRET_METADATA"},
        "generator_seed": "0xSECRET_GEN_SEED",
        "sequence_seed": "0xSECRET_SEQ_SEED",
        "answer": "SECRET_ANSWER",
    }
    prompt = build_miner_prompt(task)
    assert "PublicTask" in prompt and "0x60006000" in prompt
    for secret in (
        "SECRET_GROUND_TRUTH_SOURCE",
        "SECRET_ABI",
        "SECRET_METADATA",
        "SECRET_GEN_SEED",
        "SECRET_SEQ_SEED",
        "SECRET_ANSWER",
    ):
        assert secret not in prompt

    runtime_prompt = build_miner_prompt(
        {
            "task_id": "RuntimeTask",
            "type": "runtime",
            "runtime_bytecode": "0xdeadbeef",
            "storage": {"0x0": "0x1"},
            "address": "0x" + "ab" * 20,
            "deployer": "0x" + "cd" * 20,
            "source": "SECRET_RUNTIME_SOURCE",
        }
    )
    assert "0xdeadbeef" in runtime_prompt and "0x1" in runtime_prompt
    assert "0x" + "ab" * 20 in runtime_prompt
    assert "SECRET_RUNTIME_SOURCE" not in runtime_prompt


def test_claude_cli_solver_runs_in_empty_temp_dir_and_records_metadata(tmp_path, monkeypatch):
    honest = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text(
        encoding="utf-8"
    )
    source_file = tmp_path / "source.txt"
    source_file.write_text(honest, encoding="utf-8")
    log_file = tmp_path / "invocation.json"
    script = tmp_path / "fake_claude.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "record = {\n"
        "  'argv': sys.argv[1:],\n"
        "  'cwd': os.getcwd(),\n"
        "  'cwd_entries': sorted(os.listdir('.')),\n"
        "  'stdin': sys.stdin.read(),\n"
        "}\n"
        "open(os.environ['FAKE_CLAUDE_LOG'], 'w').write(json.dumps(record))\n"
        "src = open(os.environ['FAKE_CLAUDE_SOURCE']).read()\n"
        "print(json.dumps({\n"
        "  'result': '```solidity\\n' + src + '\\n```',\n"
        "  'is_error': False,\n"
        "  'modelUsage': {'sonnet-fake': {'canonicalModel': 'sonnet'}},\n"
        "}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log_file))
    monkeypatch.setenv("FAKE_CLAUDE_SOURCE", str(source_file))

    solver = ClaudeCLISolver(claude_bin=str(script), timeout=30.0)
    source = solver.solve(
        {"task_id": "TempDirTask", "type": "creation", "creation_bytecode": "0x60006000"}
    )
    assert "contract HonestRebuild" in source
    meta = solver.metadata()
    assert meta["backend"] == "claude-cli"
    assert meta["model"] == "sonnet-fake"
    assert meta["attempts"] == 1
    assert meta["elapsed_seconds"] >= 0.0
    assert meta["errors"] == []

    record = json.loads(log_file.read_text(encoding="utf-8"))
    assert record["cwd_entries"] == []  # empty temporary working directory
    assert record["cwd"] != str(PROJECT_ROOT)
    assert not __import__("os").path.exists(record["cwd"])  # cleaned up afterwards
    assert "-p" in record["argv"]
    assert "--tools" in record["argv"] and "" in record["argv"]
    assert "--no-session-persistence" in record["argv"]
    assert "--output-format" in record["argv"]
    assert "TempDirTask" in record["stdin"] and "0x60006000" in record["stdin"]


def _claude_with_script(responses, **kwargs):
    solver = ClaudeCLISolver(claude_bin="claude", max_attempts=kwargs.pop("max_attempts", 4), **kwargs)
    calls: list[str] = []

    def fake_run_cli(prompt, timeout):
        calls.append(prompt)
        index = len(calls) - 1
        item = responses[min(index, len(responses) - 1)]
        if isinstance(item, Exception):
            raise item
        content, model = item
        return content, {"result": content, "is_error": False, "modelUsage": {model: {}}}

    solver._run_cli = fake_run_cli
    return solver, calls


def test_claude_cli_solver_repairs_compile_error_with_feedback():
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract Broken { this is not solidity }\n```"
    honest = "```solidity\n" + (
        PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol"
    ).read_text(encoding="utf-8") + "\n```"
    solver, calls = _claude_with_script(
        [(broken, "sonnet-test"), (honest, "sonnet-test")]
    )
    source = solver.solve(
        {"task_id": "RepairClaude", "type": "creation", "creation_bytecode": "0x6000"}
    )
    assert "contract HonestRebuild" in source
    assert len(calls) == 2
    assert "failed validation" in calls[1]
    assert "Previous draft" in calls[1]
    assert "RepairClaude" in calls[1]
    meta = solver.metadata()
    assert meta["attempts"] == 2
    assert meta["model"] == "sonnet-test"
    assert meta["errors"] and "failed" in meta["errors"][0]


def test_claude_cli_solver_respects_commit_deadline():
    solver, calls = _claude_with_script([(("```solidity\ncontract X {}\n```"), "m")])
    import time as _time

    with pytest.raises(SolverError) as exc:
        solver.solve(
            {"task_id": "Deadline", "type": "creation", "creation_bytecode": "0x6000"},
            commit_deadline=_time.time() - 1.0,
        )
    assert "deadline budget exhausted" in str(exc.value)
    assert calls == []
    assert solver.metadata()["attempts"] == 0


def test_claude_cli_solver_failure_records_errors_and_never_leaks_secret(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-value")
    solver = ClaudeCLISolver(claude_bin="claude", max_attempts=2)
    calls: list[str] = []

    def fake_run_cli(prompt, timeout):
        calls.append(prompt)
        raise SolverError("auth failed for sk-ant-secret-value")

    solver._run_cli = fake_run_cli
    with pytest.raises(SolverError) as exc:
        solver.solve({"task_id": "Fail", "type": "creation", "creation_bytecode": "0x6000"})
    assert len(calls) == 2
    message = str(exc.value)
    assert "sk-ant-secret-value" not in message
    meta = solver.metadata()
    assert meta["attempts"] == 2
    assert meta["errors"] and all("sk-ant-secret-value" not in e for e in meta["errors"])
    assert "sk-ant-secret-value" not in repr(solver)


def test_miner_cli_exposes_claude_cli_solver():
    from glassbox.cli import _build_parser

    parser = _build_parser()
    args = parser.parse_args(
        [
            "miner",
            "run",
            "--validator-url",
            "http://127.0.0.1:1",
            "--solver",
            "claude-cli",
            "--claude-model",
            "sonnet",
        ]
    )
    assert args.solver == "claude-cli"
    solver = load_solver_from_args(args)
    assert isinstance(solver, ClaudeCLISolver)
    assert solver.model == "sonnet"

    bench = parser.parse_args(["benchmark-ai-miner"])
    assert bench.rounds == 10
    assert bench.solver == "claude-cli"
    assert bench.commit_window == 900.0


# --------------------------------------------------------------------------
# 3b. Benchmark command records rounds honestly
# --------------------------------------------------------------------------


class _FailingSolver:
    deadline_buffer_seconds = 25.0

    def __init__(self):
        self._meta = {
            "backend": "fake-failing",
            "model": "none",
            "attempts": 1,
            "elapsed_seconds": 0.01,
            "errors": ["boom"],
        }

    def solve(self, task, **kwargs):
        raise SolverError("boom")

    def metadata(self):
        return dict(self._meta)


def test_benchmark_records_failed_rounds_honestly_without_reroll(tmp_path):
    from glassbox.benchmark import run_benchmark

    summary = run_benchmark(
        rounds=2,
        out_dir=tmp_path,
        commit_window=0.25,
        reveal_window=0.25,
        solver_factory=lambda _i: _FailingSolver(),
        announce=False,
    )
    assert summary["rounds"] == 2
    assert len(summary["per_round"]) == 2
    for record in summary["per_round"]:
        assert record["score"] == 0.0
        assert record["reveal_status"] == "no reveal"
        assert record["compile_status"] == "no_reveal"
        assert record["anti_cheat_status"] == "no_reveal"
        assert record["solver_errors"] == ["boom"]
    # A fresh generated task per round; the failed rounds were not re-rolled.
    assert len({r["task_id"] for r in summary["per_round"]}) == 2
    assert summary["aggregate"]["mean_score"] == 0.0
    assert summary["aggregate"]["count_score_1_0"] == 0
    for name in ("round_01.json", "round_02.json", "summary.json"):
        assert (tmp_path / name).exists()
    bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert bundle["reveals"] == []
    assert bundle["solver_metadata"]["backend"] == "fake-failing"
    assert bundle["audit"]["source"]  # post-reveal audit info is still saved
    on_disk = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert on_disk["aggregate"]["rounds"] == 2


def test_benchmark_success_path_saves_audit_and_solver_metadata(tmp_path):
    from glassbox.benchmark import run_benchmark

    source = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text(
        encoding="utf-8"
    )

    class _HonestFixtureSolver:
        deadline_buffer_seconds = 25.0

        def __init__(self):
            self._meta = {
                "backend": "fake-honest",
                "model": "fixture",
                "attempts": 1,
                "elapsed_seconds": 0.0,
                "errors": [],
            }

        def solve(self, task, **kwargs):
            assert "source" not in task and "abi" not in task  # public payload only
            return source

        def metadata(self):
            return dict(self._meta)

    summary = run_benchmark(
        rounds=1,
        out_dir=tmp_path,
        commit_window=0.3,
        reveal_window=0.3,
        solver_factory=lambda _i: _HonestFixtureSolver(),
        announce=False,
    )
    record = summary["per_round"][0]
    assert record["reveal_status"] == "accepted"
    assert record["compile_ok"] is True
    assert record["anti_cheat_ok"] is True
    assert record["score"] >= 0.0
    assert record["solver_backend"] == "fake-honest"
    assert record["solver_attempts"] == 1
    assert record["solver_time_seconds"] is not None
    bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert len(bundle["reveals"]) == 1
    assert bundle["solver_metadata"]["model"] == "fixture"
    assert bundle["audit"]["generator_seed"] and bundle["audit"]["sequence_seed"]


# --------------------------------------------------------------------------
# 3c. Claude CLI cost/model capture and benchmark provenance
# --------------------------------------------------------------------------


def test_claude_cli_solver_records_reported_cost_models_usage_per_attempt():
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract Broken { this is not solidity }\n```"
    honest = "```solidity\n" + (
        PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol"
    ).read_text(encoding="utf-8") + "\n```"
    payloads = [
        {
            "result": broken,
            "is_error": False,
            "total_cost_usd": 0.0123456,
            "duration_ms": 1500,
            "usage": {"input_tokens": 100, "output_tokens": 50, "service_tier": "standard"},
            "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01}, "claude-haiku-5-5": {}},
        },
        {
            "result": honest,
            "is_error": False,
            "total_cost_usd": 0.02,
            "duration_ms": 2500,
            "usage": {"input_tokens": 200, "output_tokens": 70},
            "modelUsage": {"claude-sonnet-5-5": {}},
        },
    ]
    solver = ClaudeCLISolver(claude_bin="claude", max_attempts=3)
    calls: list[str] = []

    def fake_run_cli(prompt, timeout):
        calls.append(prompt)
        data = payloads[len(calls) - 1]
        return data["result"], data

    solver._run_cli = fake_run_cli
    solver.solve({"task_id": "Cost", "type": "creation", "creation_bytecode": "0x6000"})
    meta = solver.metadata()
    assert meta["cost_usd_per_attempt"] == [0.0123456, 0.02]
    assert meta["cost_usd_total"] == 0.0123456 + 0.02
    assert meta["models"] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert meta["usage"] == {"input_tokens": 300, "output_tokens": 120}
    assert meta["cli_duration_ms_total"] == 4000
    assert [d["duration_ms"] for d in meta["attempt_details"]] == [1500, 2500]
    assert meta["attempt_details"][0]["error"]
    assert meta["attempt_details"][1]["error"] is None


def test_claude_cli_solver_missing_cost_is_null_never_invented():
    solver = ClaudeCLISolver(claude_bin="claude", max_attempts=2)

    def fake_run_cli(prompt, timeout):
        raise SolverError("claude CLI timed out after 1.0s")

    solver._run_cli = fake_run_cli
    with pytest.raises(SolverError):
        solver.solve({"task_id": "NoCost", "type": "creation", "creation_bytecode": "0x6000"})
    meta = solver.metadata()
    assert meta["cost_usd_per_attempt"] == [None, None]
    assert meta["cost_usd_total"] is None
    assert meta["models"] == []
    assert meta["usage"] is None


def test_claude_cli_is_error_payload_still_records_reported_cost(tmp_path):
    script = tmp_path / "fake_claude.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'result': 'rate limited', 'is_error': True,\n"
        "  'total_cost_usd': 0.004, 'modelUsage': {'claude-opus-5-5': {}}}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    solver = ClaudeCLISolver(claude_bin=str(script), timeout=30.0, max_attempts=1)
    with pytest.raises(SolverError):
        solver.solve({"task_id": "Err", "type": "creation", "creation_bytecode": "0x6000"})
    meta = solver.metadata()
    assert meta["cost_usd_total"] == 0.004
    assert meta["models"] == ["claude-opus-5-5"]
    assert meta["model"] == "claude-opus-5-5"


class _CostedFailingSolver(_FailingSolver):
    def __init__(self, cost, model, error="commit deadline budget exhausted after 1 attempt(s)"):
        super().__init__()
        self._meta.update(
            {
                "backend": "claude-cli",
                "models": [model],
                "cost_usd_total": cost,
                "cost_usd_per_attempt": [cost],
                "usage": {"input_tokens": 1},
                "errors": [error],
            }
        )


def test_benchmark_summary_records_provenance_cost_and_failure_counts(tmp_path):
    import subprocess as _sp

    from glassbox.benchmark import BENCHMARK_LABEL, run_benchmark

    solvers = iter(
        [
            _CostedFailingSolver(0.25, "claude-sonnet-5-5"),
            _CostedFailingSolver(None, "claude-haiku-5-5", error="boom"),
        ]
    )
    summary = run_benchmark(
        rounds=2,
        out_dir=tmp_path,
        commit_window=0.25,
        reveal_window=0.25,
        solver_factory=lambda _i: next(solvers),
        announce=False,
    )
    head = _sp.run(
        ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True, text=True
    ).stdout.strip()
    assert summary["benchmark_type"] == "local"
    assert summary["benchmark_label"] == BENCHMARK_LABEL
    assert "NOT run through a live Bittensor" in summary["benchmark_label"]
    assert summary["git_commit"] == head
    assert isinstance(summary["git_dirty"], bool)
    assert summary["glassbox_version"]
    assert summary["solver_backend"] == "claude-cli"
    assert summary["models"] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert summary["cost_usd_per_round"] == [0.25, None]
    assert summary["cost_usd_total"] == 0.25
    assert "total_cost_usd" in summary["cost_note"]
    assert summary["started_at"] <= summary["finished_at"]
    agg = summary["aggregate"]
    assert agg["mean_score"] == agg["best_score"] == agg["worst_score"] == 0.0
    assert agg["failed_rounds"] == 2
    assert agg["no_reveals"] == 2
    assert agg["compile_failures"] == 0
    assert agg["missed_deadlines"] == 1
    assert len(summary["per_round"]) == 2

    on_disk = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert on_disk["git_commit"] == head and on_disk["cost_usd_total"] == 0.25
    bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert bundle["benchmark_type"] == "local"
    assert bundle["benchmark_label"] == BENCHMARK_LABEL
    assert bundle["git_commit"] == head
    assert bundle["cost_usd"] == 0.25
    assert bundle["models"] == ["claude-sonnet-5-5"]
    assert bundle["glassbox_version"] == summary["glassbox_version"]
    bundle2 = json.loads((tmp_path / "round_02.json").read_text(encoding="utf-8"))
    assert bundle2["cost_usd"] is None
