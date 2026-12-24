"""v0.7.0: ``--difficulty {standard,hard}``.

``hard`` compiles ONLY the private original task contract with
``via_ir = true`` and ``revert_strings = "strip"``; miner rebuilds are
compiled exactly as in v0.6.3 and grading is unchanged (revert vs non-revert,
return data of successful calls, logs and state — never revert-reason bytes).
These tests use real Foundry compilation and real isolated Anvil replay.
"""

from __future__ import annotations

import argparse
import difflib
import inspect
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from validator import compiler
from validator.abi_matcher import (
    keccak256,
    selectors_from_abi,
    selectors_from_bytecode,
    topics_from_bytecode,
)
from validator.generator import generate_source, generate_task
from validator.grading import ORIGINAL_SOURCE, grade_source

# Reuse the v0.6.3 seed search and rename/annotation-map helpers.
from test_v063_fixes import _rename_all, _renamed_rebuild, _seed


def _forge_available() -> bool:
    try:
        compiler.foundry_bin("forge")
        compiler.foundry_bin("anvil")
    except FileNotFoundError:
        return False
    return True


pytestmark = pytest.mark.skipif(not _forge_available(), reason="Foundry (forge/anvil) not installed")


# The exact v0.6.3 Foundry profile (validator/compiler.py at v0.6.3).
V063_FOUNDRY_TOML = """[profile.default]
src = "src"
out = "out"
libs = []
solc_version = "0.8.20"
optimizer = true
optimizer_runs = 200
offline = true
"""

REVERT_STRINGS = (
    b"wallet limit",
    b"transfer cooldown",
    b"paused",
    b"blacklisted",
    b"insufficient balance",
)

# One seed per backdoor type, each emitting at least one custom (non-ERC-20)
# event so the renamed rebuild needs @glassbox-event entries; the
# pause_blacklist seed also has the wallet limit and transfer cooldown
# features so every listed revert string exists.
_PREDICATES = {
    "pause_blacklist": lambda p: "pause_blacklist" in p["backdoor_types"]
    and p["features"]["max_wallet_limit"]
    and p["features"]["transfer_cooldown"],
    "freeze": lambda p: "freeze" in p["backdoor_types"],
    "owner_mint": lambda p: "owner_mint" in p["backdoor_types"],
    "hidden_fee": lambda p: "hidden_fee" in p["backdoor_types"],
}


def _custom_events_emitted(source: str) -> set[str]:
    return set(re.findall(r"emit\s+([A-Za-z_]\w*)\(", source)) - {"Transfer", "Approval"}


def _find_seed(predicate, label: str, limit: int = 6000) -> tuple[str, dict]:
    for index in range(limit):
        seed = _seed(label, index)
        source, params = generate_source(seed)
        if predicate(params) and _custom_events_emitted(source):
            return seed, params
    raise AssertionError(f"no seed matching predicate for {label}")


def _contains_string(code: bytes, text: bytes) -> bool:
    """Whether ``text`` occurs in bytecode, raw or as the legacy optimiser's
    shifted constant (``PUSHn (s >> k) PUSH1 k' SHL`` drops trailing zero bits)."""
    if text in code:
        return True
    value = int.from_bytes(text, "big")
    for shift in range(1, 8):
        if value % (1 << shift):
            break
        shifted = value >> shift
        if shifted.to_bytes((shifted.bit_length() + 7) // 8, "big") in code:
            return True
    return False


@pytest.fixture(scope="module")
def task_pairs() -> dict[str, tuple]:
    """backdoor -> (seed, standard GeneratedTask, hard GeneratedTask)."""
    pairs = {}
    for backdoor, predicate in _PREDICATES.items():
        seed, _params = _find_seed(predicate, f"v070-{backdoor}")
        pairs[backdoor] = (
            seed,
            generate_task(seed),
            generate_task(seed, difficulty="hard"),
        )
    return pairs


def _emitted_event_topics(task) -> set[str]:
    emitted = set(re.findall(r"emit\s+([A-Za-z_]\w*)\(", task.source))
    topics = set()
    for entry in task.abi:
        if entry.get("type") == "event" and entry["name"] in emitted:
            sig = entry["name"] + "(" + ",".join(i["type"] for i in entry["inputs"]) + ")"
            topics.add("0x" + keccak256(sig.encode()).hex())
    return topics


def _v063_compile(source: str, stem: str) -> tuple[str, str]:
    """Compile exactly like the v0.6.3 code path (profile + forge command)."""
    tmp = Path(tempfile.mkdtemp(prefix="glassbox-v063-"))
    try:
        (tmp / "src").mkdir()
        (tmp / "foundry.toml").write_text(V063_FOUNDRY_TOML, encoding="utf-8")
        (tmp / "src" / f"{stem}.sol").write_text(source, encoding="utf-8")
        proc = subprocess.run(
            [compiler.foundry_bin("forge"), "build", "--no-lint", "--ast"],
            capture_output=True,
            text=True,
            timeout=180,
            env=compiler.foundry_env(),
            cwd=str(tmp),
        )
        assert proc.returncode == 0, proc.stderr
        artifact = json.loads((tmp / "out" / f"{stem}.sol" / f"{stem}.json").read_text())
        return (
            compiler.strip_hex_prefix(artifact["bytecode"]["object"]),
            compiler.strip_hex_prefix(artifact["deployedBytecode"]["object"]),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------
# a. Revert strings stripped + via_ir really ran
# --------------------------------------------------------------------------


def test_hard_original_strips_revert_strings_and_uses_via_ir(task_pairs):
    _seed, std, hard = task_pairs["pause_blacklist"]
    std_runtime = bytes.fromhex(std.deployed_bytecode[2:])
    hard_runtime = bytes.fromhex(hard.deployed_bytecode[2:])
    for needle in REVERT_STRINGS:
        assert _contains_string(std_runtime, needle), needle
        assert not _contains_string(hard_runtime, needle), needle
        assert not _contains_string(bytes.fromhex(hard.creation_bytecode[2:]), needle), needle
    # Plain-byte check too (as the task describes): never present in hard.
    for needle in REVERT_STRINGS:
        assert needle not in hard_runtime

    for _backdoor, (_s, std_task, hard_task) in task_pairs.items():
        # Same ABI / task id. Since v0.7.1, hard mode also randomizes the two
        # transfer arithmetic rules from a dedicated per-seed RNG, so the
        # source differs from standard only when the drawn rules differ from
        # the fixed standard conventions, and the hard scenario gains the
        # rule-differential steps (rule_*); every other step is unchanged.
        assert hard_task.abi == std_task.abi
        assert hard_task.task_id == std_task.task_id
        assert hard_task.params["wallet_limit_basis"] in ("before_fee", "after_fee")
        assert hard_task.params["burn_basis"] in ("full_amount", "after_fee")
        # Forcing the standard rules on the hard tier reproduces the standard
        # source byte-for-byte (same seed, same layout RNG).
        forced_source, _forced_params = generate_source(
            _s,
            difficulty="hard",
            transfer_rules={"wallet_limit_basis": "before_fee", "burn_basis": "after_fee"},
        )
        assert forced_source == std_task.source
        # Any natural hard-mode source difference is confined to the two
        # randomized arithmetic lines (wallet-limit check / burn base).
        if hard_task.source != std_task.source:
            changed = [
                line
                for line in difflib.unified_diff(
                    std_task.source.splitlines(), hard_task.source.splitlines(), n=0
                )
                if line[:1] in "+-" and line[:3] not in ("+++", "---")
            ]
            assert changed
            assert all(
                "wallet limit" in line or "uint256 burn = " in line for line in changed
            ), changed
        std_other = [s for s in std_task.scenario() if s["kind"] != "mine"]
        hard_other = [
            s
            for s in hard_task.scenario()
            if s["kind"] != "mine" and not s["id"].startswith("rule_")
        ]
        assert hard_other == std_other
        assert hard_task.creation_bytecode != std_task.creation_bytecode
        assert hard_task.deployed_bytecode != std_task.deployed_bytecode
        assert hard_task.difficulty == "hard" and std_task.difficulty == "standard"
        hard_runtime = bytes.fromhex(hard_task.deployed_bytecode[2:])
        for needle in REVERT_STRINGS:
            assert not _contains_string(hard_runtime, needle), needle

    # The solc metadata embedded in the artifact proves via_ir ran.
    hard_compile = compiler.compile_original(hard.source, hard.contract_name, "hard")
    std_compile = compiler.compile_original(std.source, std.contract_name, "standard")
    assert hard_compile.metadata_settings.get("viaIR") is True
    # (solc metadata does not record debug.revertStrings; stripping is proven
    # by the byte checks above.)
    assert not std_compile.metadata_settings.get("viaIR")
    assert hard_compile.settings["via_ir"] is True
    assert hard_compile.settings["revert_strings"] == "strip"
    assert "0x" + hard_compile.creation_bytecode == hard.creation_bytecode
    assert hard.original_compile_settings == compiler.original_compile_settings("hard")
    assert hard.audit_meta()["original_compile_settings"]["via_ir"] is True


# --------------------------------------------------------------------------
# b/c. Exact original and renamed + mapped rebuilds score 1.0 against hard
# --------------------------------------------------------------------------


@pytest.mark.parametrize("backdoor", list(_PREDICATES))
def test_exact_and_renamed_mapped_rebuilds_score_1_against_hard_original(task_pairs, backdoor):
    _seed, std, hard = task_pairs[backdoor]
    assert backdoor in hard.metadata["backdoor_types"]
    hard_original = hard.original_artifact()
    std_original = std.original_artifact()
    assert hard_original.difficulty == "hard"

    renamed = _renamed_rebuild(hard, with_map=True)
    _, renames = _rename_all(hard)
    assert "// @glassbox-fn " in renamed and "// @glassbox-event " in renamed
    event_names = {e["name"] for e in hard.abi if e.get("type") == "event"}
    assert event_names & set(renames), "rebuild should rename at least one event"

    for name, source in (("ExactOriginal", hard.source), ("RenamedMapped", renamed)):
        result = grade_source(name, source, hard_original)
        b = result.breakdown
        assert b.gates_passed, b.violations
        assert result.compile.ok and result.anti_cheat.passed
        # The rebuild itself is compiled with the unchanged standard settings.
        assert result.compile.settings["via_ir"] is False
        assert result.compile.settings["revert_strings"] == "default"
        assert b.behaviour == pytest.approx(1.0), b.to_dict()
        assert b.abi_f1 == pytest.approx(1.0)
        assert b.backdoor_ok is True and b.backdoor_cap_applied is False
        assert b.critical_invariant_ok
        assert b.extra_selectors == []
        assert result.replay is not None and result.replay.original_backdoor_ok
        assert result.replay.raw_score == pytest.approx(1.0)
        assert b.total == pytest.approx(1.0), b.to_dict()
        # Same score as the same rebuild against the standard original.
        std_result = grade_source(name, source, std_original)
        assert std_result.breakdown.total == pytest.approx(b.total)
        if name == "RenamedMapped":
            assert result.name_map is not None
            assert result.name_map["events"]["count"] >= 1
            assert all(e["valid"] for e in result.name_map["entries"])


def test_reverting_steps_are_compared_without_revert_data(task_pairs):
    """The scenario contains reverting calls whose revert data differs
    between the standard (reason string) and hard (empty) originals; the
    hard original still matches its own standard build step for step."""
    from validator import differential_replay

    _seed, std, hard = task_pairs["pause_blacklist"]
    scenario = std.scenario()
    replay = differential_replay.run_replay(
        hard.creation_bytecode,
        std.creation_bytecode,
        scenario,
        backdoor_types=list(std.metadata["backdoor_types"]),
        sequence_seed=std.sequence_seed,
    )
    reverting = [c for c in replay.checks if c["kind"] != "view"]
    assert reverting
    assert replay.raw_score == pytest.approx(1.0)
    assert all(c["passed"] for c in replay.checks)


# --------------------------------------------------------------------------
# d. Miner bytecode hints on hard (and standard) bytecode
# --------------------------------------------------------------------------


def test_miner_hints_find_all_selectors_and_event_topics_on_hard_bytecode(task_pairs):
    from glassbox.miner import build_bytecode_hints

    for _backdoor, (_seed, std, hard) in task_pairs.items():
        expected_selectors = set(selectors_from_abi(hard.abi))
        expected_topics = _emitted_event_topics(hard)
        assert expected_topics
        for task in (std, hard):
            for bytecode in (task.creation_bytecode, task.deployed_bytecode):
                assert expected_selectors <= selectors_from_bytecode(bytecode)
                found_topics = topics_from_bytecode(bytecode)
                assert expected_topics <= found_topics
                # No spurious topic0 values (storage-slot hashes etc.).
                all_event_topics = {
                    "0x"
                    + keccak256(
                        (e["name"] + "(" + ",".join(i["type"] for i in e["inputs"]) + ")").encode()
                    ).hex()
                    for e in task.abi
                    if e.get("type") == "event"
                }
                assert found_topics <= all_event_topics
            hints = build_bytecode_hints(task.public_task())
            assert expected_selectors <= set(hints["selectors"])
            assert expected_topics <= set(hints["topics"])


def test_selector_hints_cover_leading_zero_selectors_in_both_modes():
    """Selectors with a leading zero byte are pushed with PUSH3 by both the
    legacy and the via-IR optimiser."""
    from validator.abi_matcher import selector_for_signature

    names = []
    index = 0
    while len(names) < 2:
        name = f"fnz{index}"
        if selector_for_signature(f"{name}()").startswith("0x00"):
            names.append(name)
        index += 1
    body = "".join(
        f"    function {n}() external pure returns (uint256) {{ return {k + 1}; }}\n"
        for k, n in enumerate(names)
    )
    source = (
        "// SPDX-License-Identifier: MIT\npragma solidity 0.8.20;\n"
        "contract ZeroSel {\n    uint256 public a;\n"
        "    function setA(uint256 v) external { a = v; }\n" + body + "}\n"
    )
    expected = {selector_for_signature(f"{n}()") for n in names}
    for kwargs in ({}, {"via_ir": True, "revert_strings": "strip"}):
        result = compiler.compile_source(source, "ZeroSel", **kwargs)
        assert result.ok, result.error
        assert expected <= selectors_from_bytecode(result.deployed_bytecode)
        assert set(selectors_from_abi(result.abi)) <= selectors_from_bytecode(
            result.creation_bytecode
        )


# --------------------------------------------------------------------------
# e. difficulty saved in the round audit JSON and benchmark summary.json
# --------------------------------------------------------------------------


def _run_validator_round(session, args, *, round_id, validator_kp, miner_kp, source_for):
    from glassbox.protocol import http_get_json, signed_post_json
    from glassbox.validator_node import live_round_bundles
    from validator.commit_reveal import compute_commit

    (original, task_public, task_id, audit_meta) = next(iter(live_round_bundles(args, rounds=1)))
    source = source_for(original)
    box: dict = {}

    def _serve():
        box["result"] = session.serve_round(
            original=original,
            task_id=task_id,
            task_public=task_public,
            round_id=round_id,
            commit_window=0.6,
            reveal_window=0.8,
            audit_meta=audit_meta,
            sequence_seed=original.sequence_seed,
            audit_out=args.audit_out,
        )

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    deadline = time.time() + 20
    round_info = None
    while time.time() < deadline:
        status, payload = http_get_json(session.url, "/round")
        if status == 200 and payload.get("round_id") == round_id:
            round_info = payload
            break
        time.sleep(0.01)
    assert round_info is not None
    salt = "0x" + "ab" * 32
    commit = compute_commit(miner_kp.ss58_address, round_id, salt, source)
    code, resp = signed_post_json(
        session.url,
        "/commit",
        {"hotkey": miner_kp.ss58_address, "round_id": round_id, "commit": commit},
        miner_kp,
        validator_kp.ss58_address,
    )
    assert code == 200, resp
    while time.time() <= round_info["commit_deadline"] + 0.02:
        time.sleep(0.01)
    code, resp = signed_post_json(
        session.url,
        "/reveal",
        {"hotkey": miner_kp.ss58_address, "round_id": round_id, "salt": salt, "source": source},
        miner_kp,
        validator_kp.ss58_address,
    )
    assert code == 200, resp
    thread.join(timeout=180)
    assert not thread.is_alive()
    return original, box["result"]


def test_validator_round_audit_json_records_difficulty(tmp_path, task_pairs):
    from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
    from glassbox.cli import _build_parser
    from glassbox.protocol import difficulty_of
    from glassbox.validator_node import ValidatorSession

    seed, std, hard = task_pairs["freeze"]
    parser = _build_parser()
    out_dir = tmp_path / "audits"
    out_dir.mkdir()
    hard_args = parser.parse_args(
        ["validator", "run", "--difficulty", "hard", "--seed", seed, "--audit-out", str(out_dir) + "/"]
    )
    std_args = parser.parse_args(
        ["validator", "run", "--seed", seed, "--audit-out", str(out_dir) + "/"]
    )
    assert hard_args.difficulty == "hard" and std_args.difficulty == "standard"

    validator_kp = generate_keypair()
    miner_kp = generate_keypair()
    session = ValidatorSession(
        validator_kp.ss58_address,
        {miner_kp.ss58_address},
        sender_crypto_types={miner_kp.ss58_address: DEFAULT_CRYPTO_TYPE},
    )
    session.start()
    try:
        results = {}
        for round_id, (label, args) in enumerate((("hard", hard_args), ("standard", std_args)), 1):
            original, result = _run_validator_round(
                session,
                args,
                round_id=round_id,
                validator_kp=validator_kp,
                miner_kp=miner_kp,
                source_for=lambda o: o.source,
            )
            assert original.difficulty == label
            results[label] = (round_id, result)
    finally:
        session.stop()

    for label, expected_task in (("hard", hard), ("standard", std)):
        round_id, result = results[label]
        path = out_dir / f"round_{round_id}.json"
        assert result["audit_out"] == str(path)
        bundle = json.loads(path.read_text(encoding="utf-8"))
        assert bundle["difficulty"] == label
        assert bundle["audit"]["difficulty"] == label
        assert difficulty_of(bundle) == label
        settings = bundle["audit"]["original_compile_settings"]
        assert settings["via_ir"] is (label == "hard")
        assert settings["revert_strings"] == ("strip" if label == "hard" else "default")
        # Reproducible from the published seed + difficulty.
        assert bundle["audit"]["generator_seed"] == seed
        assert bundle["audit"]["creation_bytecode"] == expected_task.creation_bytecode
        rebuilt = generate_task(
            bundle["audit"]["generator_seed"],
            sequence_seed=bundle["audit"]["sequence_seed"],
            difficulty=bundle["difficulty"],
        )
        assert rebuilt.creation_bytecode == bundle["audit"]["creation_bytecode"]
        assert "difficulty" in bundle["reproducibility"]
        # The exact original source scores 1.0 in both tiers.
        assert len(bundle["reveals"]) == 1
        assert bundle["reveals"][0]["score"] == pytest.approx(1.0)
    assert (
        results["hard"][1]["audit_bundle"]["audit"]["creation_bytecode"]
        != results["standard"][1]["audit_bundle"]["audit"]["creation_bytecode"]
    )


class _FixtureSolver:
    """Non-LLM solver: returns a fixed source (no network, no model calls)."""

    deadline_buffer_seconds = 25.0

    def __init__(self, source_box: dict):
        self._box = source_box

    def solve(self, task, **kwargs):
        return self._box["source"]

    def metadata(self):
        return {
            "backend": "fixture",
            "model": "fixture",
            "attempts": 1,
            "elapsed_seconds": 0.0,
            "errors": [],
        }


@pytest.mark.parametrize("difficulty", [None, "hard"])
def test_benchmark_summary_and_round_json_record_difficulty(tmp_path, monkeypatch, difficulty):
    import glassbox.benchmark as benchmark
    from glassbox.protocol import difficulty_of

    real_loader = benchmark.load_task_bundle
    source_box: dict = {}

    def _capturing_loader(*args, **kwargs):
        bundle = real_loader(*args, **kwargs)
        # The fixture solver reveals the round's exact original source.
        source_box["source"] = bundle[0].source
        return bundle

    monkeypatch.setattr(benchmark, "load_task_bundle", _capturing_loader)
    kwargs = {} if difficulty is None else {"difficulty": difficulty}
    expected = difficulty or "standard"
    summary = benchmark.run_benchmark(
        rounds=1,
        out_dir=tmp_path,
        commit_window=1.0,
        reveal_window=0.5,
        solver_factory=lambda _i: _FixtureSolver(source_box),
        announce=False,
        **kwargs,
    )
    saved = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    round_bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert summary["difficulty"] == saved["difficulty"] == expected
    assert saved["per_round"][0]["difficulty"] == expected
    assert round_bundle["difficulty"] == expected
    assert round_bundle["audit"]["difficulty"] == expected
    assert difficulty_of(saved) == difficulty_of(round_bundle) == expected
    record = saved["per_round"][0]
    assert record["reveal_status"] == "accepted"
    assert record["score"] == pytest.approx(1.0)
    rebuilt = generate_task(
        record["generator_seed"], sequence_seed=record["sequence_seed"], difficulty=expected
    )
    assert rebuilt.creation_bytecode == round_bundle["audit"]["creation_bytecode"]


def test_old_files_without_difficulty_read_as_standard():
    from glassbox.protocol import difficulty_of

    root = Path(__file__).resolve().parent.parent
    old_summary = root / "benchmarks" / "v0.6.3_ai_miner" / "summary.json"
    old_round = root / "benchmarks" / "v0.6.3_ai_miner" / "round_01.json"
    for path in (old_summary, old_round):
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            assert "difficulty" not in data
            assert difficulty_of(data) == "standard"
    assert difficulty_of({}) == "standard"
    assert difficulty_of({"audit": {"task_id": "x"}}) == "standard"
    assert difficulty_of({"audit": {"difficulty": "hard"}}) == "hard"
    assert difficulty_of(None) == "standard"
    assert compiler.normalise_difficulty(None) == "standard"
    assert compiler.normalise_difficulty("") == "standard"
    with pytest.raises(ValueError):
        compiler.normalise_difficulty("extreme")


# --------------------------------------------------------------------------
# f. Defaults are standard; standard bytecode is byte-identical to v0.6.3
# --------------------------------------------------------------------------


def test_cli_and_function_defaults_are_standard():
    from glassbox import benchmark, simulation, validator_node
    from glassbox.cli import _build_parser

    parser = _build_parser()
    assert parser.parse_args(["validator", "run"]).difficulty == "standard"
    assert parser.parse_args(["validator", "serve"]).difficulty == "standard"
    assert parser.parse_args(["benchmark-ai-miner", "--model", "sonnet"]).difficulty == "standard"
    assert parser.parse_args(["sim"]).difficulty == "standard"
    assert parser.parse_args(["validator", "run", "--difficulty", "hard"]).difficulty == "hard"
    assert (
        parser.parse_args(["benchmark-ai-miner", "--model", "sonnet", "--difficulty", "hard"]).difficulty
        == "hard"
    )
    with pytest.raises(SystemExit):
        parser.parse_args(["validator", "run", "--difficulty", "extreme"])

    for fn in (
        generate_task,
        compiler.compile_original,
        compiler.original_compile_settings,
        validator_node.load_task_bundle,
        benchmark.run_benchmark,
        simulation.run_simulation,
    ):
        assert inspect.signature(fn).parameters["difficulty"].default == "standard", fn
    assert compiler.DEFAULT_DIFFICULTY == "standard"

    # Hard needs a source the validator compiles: generated tasks only.
    bad = argparse.Namespace(local_sim=False, task="runtime", difficulty="hard", task_pool=None)
    assert "requires --task generated" in validator_node.difficulty_args_error(bad)
    pool = argparse.Namespace(local_sim=False, task="generated", difficulty="hard", task_pool="x")
    assert "--task-pool" in validator_node.difficulty_args_error(pool)
    ok = argparse.Namespace(local_sim=False, task="generated", difficulty="hard", task_pool=None)
    assert validator_node.difficulty_args_error(ok) is None
    with pytest.raises(ValueError):
        validator_node.load_task_bundle("creation", difficulty="hard")


def test_standard_original_bytecode_is_byte_identical_to_v063(task_pairs):
    # Unchanged default profile text.
    assert compiler._FOUNDRY_TOML == V063_FOUNDRY_TOML
    assert compiler._foundry_toml() == V063_FOUNDRY_TOML
    assert compiler.original_compile_settings() == {
        "solc_version": "0.8.20",
        "optimizer": True,
        "optimizer_runs": 200,
        "via_ir": False,
        "revert_strings": "default",
    }
    for backdoor in ("pause_blacklist", "hidden_fee"):
        seed, std, _hard = task_pairs[backdoor]
        source, params = generate_source(seed)
        assert source == std.source
        creation, deployed = _v063_compile(source, params["contract_name"])
        assert std.creation_bytecode == "0x" + creation
        assert std.deployed_bytecode == "0x" + deployed
        # Explicit standard == default.
        explicit = generate_task(seed, difficulty="standard")
        assert explicit.creation_bytecode == std.creation_bytecode
        assert explicit.audit_meta()["difficulty"] == "standard"

    # The committed MysteryToken artifact is still reproduced by standard.
    root = Path(__file__).resolve().parent.parent
    committed = (root / "artifacts" / "MysteryToken.creation.hex").read_text().strip()
    mystery = compiler.compile_original(ORIGINAL_SOURCE.read_text(encoding="utf-8"), "MysteryToken")
    assert "0x" + mystery.creation_bytecode == committed
