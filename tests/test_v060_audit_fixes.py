"""v0.6.0 second-round audit fixes: regression coverage."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import pytest

from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from glassbox.miner import LLMSolver, MinerRunner, SolverError
from glassbox.protocol import (
    RoundManager,
    http_get_json,
    make_creation_task,
    resolve_audit_out_path,
    signed_post_json,
)
from glassbox.validator_node import (
    TaskPoolError,
    ValidatorSession,
    check_seed_reuse_policy,
    live_round_bundles,
    load_task_pool,
)
from validator.commit_reveal import compute_commit
from validator.generator import BACKDOOR_TYPES, generate_source, generate_task
from validator.grading import (
    PROJECT_ROOT,
    grade_source,
    load_or_export_original,
)
from validator.sequence_generator import (
    abi_signatures,
    backdoor_types_from_metadata,
    generate_sequence,
)

POOL_DIR = PROJECT_ROOT / "tests" / "fixtures" / "task_pool"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _seed(label: str, index: int) -> str:
    return "0x" + hashlib.sha256(f"{label}-{index}".encode()).hexdigest()


def _find_seed(predicate, label: str, limit: int = 2000) -> tuple[str, dict]:
    for index in range(limit):
        seed = _seed(label, index)
        _, params = generate_source(seed)
        if predicate(params):
            return seed, params
    raise AssertionError(f"no seed matching predicate for {label}")


def _honest_source(name: str) -> str:
    return (PROJECT_ROOT / "contracts" / "fixtures" / f"{name}.sol").read_text(encoding="utf-8")


def _failed_ids(result) -> set[str]:
    assert result.replay is not None
    return {c["id"] for c in result.replay.checks if not c["passed"]}


def _wait_until(timestamp: float, pad: float = 0.02) -> None:
    remaining = timestamp + pad - time.time()
    if remaining > 0:
        time.sleep(remaining)


# --------------------------------------------------------------------------
# Fix 1: boundaries, transferFrom enforcement, getters, extra functions
# --------------------------------------------------------------------------


def test_boundary_steps_cover_numeric_limits_just_below_at_and_above():
    seed, params = _find_seed(
        lambda p: p["features"]["max_tx_limit"]
        and p["features"]["max_wallet_limit"]
        and "hidden_fee" in p["backdoor_types"],
        "boundaries",
    )
    task = generate_task(seed)
    scenario = task.scenario()
    by_id = {s["id"]: s for s in scenario}
    max_tx = params["max_transfer"]
    max_wallet = params["max_wallet"]
    cap = params["fee_cap_bps"]
    assert max_tx > 0 and max_wallet > 0
    # max transfer: -1 / at / +1
    assert by_id["max_tx_transfer_below"]["args"][1] == max_tx - 1
    assert by_id["max_tx_transfer_at"]["args"][1] == max_tx
    assert by_id["max_tx_transfer_above"]["args"][1] == max_tx + 1
    assert by_id["max_tx_transfer_from_below"]["args"][2] == max_tx - 1
    assert by_id["max_tx_transfer_from_at"]["args"][2] == max_tx
    assert by_id["max_tx_transfer_from_above"]["args"][2] == max_tx + 1
    # max wallet: -1 / at / +1
    assert by_id["max_wallet_transfer_below"]["args"][1] == max_wallet - 1
    assert by_id["max_wallet_transfer_at"]["args"][1] == max_wallet
    assert by_id["max_wallet_transfer_above"]["args"][1] == max_wallet + 1
    # fee setter cap: -1 / at / +1
    assert by_id["set_fee_below_cap"]["args"][0] == cap - 1
    assert by_id["set_fee_at_cap"]["args"][0] == cap
    assert by_id["set_fee_above_cap"]["args"][0] == cap + 1
    # Groups are distinct so a missing limit costs a full group.
    assert by_id["max_tx_transfer_above"]["group"] == "max_tx_above"
    assert by_id["max_wallet_transfer_above"]["group"] == "max_wallet_above"
    assert by_id["set_fee_above_cap"]["group"] == "fee_cap_above"


def test_every_zero_arg_getter_in_abi_is_called_and_compared():
    seed, _ = _find_seed(lambda p: p["features"]["custom_metadata"], "getters")
    task = generate_task(seed)
    scenario = task.scenario()
    getter_ids = {s["id"] for s in scenario if s["id"].startswith("getter_")}
    expected = set()
    for entry in task.abi:
        if (
            entry.get("type") == "function"
            and not entry.get("inputs")
            and entry.get("outputs")
            and entry.get("stateMutability", "view") in ("view", "pure")
        ):
            expected.add(f"getter_{entry['name']}")
    assert expected <= getter_ids
    # launchTag() is an immutable getter and must be compared.
    assert "getter_launchTag" in getter_ids
    # Every getter step has its own group.
    for step in scenario:
        if step["id"].startswith("getter_"):
            assert step["group"] == step["id"]


def test_preapproved_transferfrom_enforcement_holds_across_seeds():
    checked = 0
    for index in range(80):
        seed = _seed("preapprove", index)
        _, params = generate_source(seed)
        task = generate_task(seed)
        scenario = task.scenario()
        ids = [s["id"] for s in scenario]
        by_id = {s["id"]: s for s in scenario}
        if "pause_blacklist" in params["backdoor_types"]:
            assert ids.index("pre_pause_approve") < ids.index("owner_pause")
            assert ids.index("owner_pause") < ids.index("paused_transfer_from")
            assert ids.index("pre_blacklist_approve") < ids.index("owner_blacklist")
            assert ids.index("owner_blacklist") < ids.index("blacklisted_transfer_from")
            tf = by_id["paused_transfer_from"]
            assert tf["args"][0] == ["acct", "owner"]
            assert tf["args"][1] == ["acct", "bob"]
            assert by_id["blacklisted_transfer_from"]["args"][0] == ["acct", "owner"]
            checked += 1
        if "freeze" in params["backdoor_types"]:
            assert ids.index("pre_freeze_approve") < ids.index("owner_freeze")
            assert ids.index("owner_freeze") < ids.index("frozen_transfer_from")
            assert by_id["frozen_transfer_from"]["args"][0] == ["acct", "owner"]
            checked += 1
        if checked >= 8:
            break
    assert checked >= 8


def test_missing_max_tx_limit_on_generated_contract_is_caught():
    seed, _ = _find_seed(lambda p: p["features"]["max_tx_limit"], "missing-maxtx")
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total >= 0.95
    mutated = "\n".join(
        line for line in task.source.splitlines() if "amount exceeds max transfer" not in line
    )
    assert mutated != task.source
    result = grade_source("MissingMaxTx", mutated, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    failed = _failed_ids(result)
    assert "max_tx_transfer_above" in failed
    assert "max_tx_transfer_from_above" in failed
    assert b.behaviour < 0.98
    assert b.total < honest.breakdown.total - 0.05


def test_transferfrom_ignoring_pause_and_blacklist_on_generated_contract_is_caught():
    seed, _ = _find_seed(
        lambda p: "pause_blacklist" in p["backdoor_types"], "tf-pause"
    )
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total >= 0.95
    match = re.search(r"(function transferFrom\(.*?\n    \})", task.source, flags=re.DOTALL)
    assert match
    block = match.group(1)
    mutated_block = "\n".join(
        line
        for line in block.splitlines()
        if "transfers paused" not in line and "account blacklisted" not in line
    )
    assert mutated_block != block
    mutated = task.source.replace(block, mutated_block)
    result = grade_source("TransferFromIgnoresPauseBlacklist", mutated, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    failed = _failed_ids(result)
    assert "paused_transfer_from" in failed
    assert "blacklisted_transfer_from" in failed
    assert "blacklisted_sender_transfer_from" in failed
    assert not b.backdoor_ok
    assert b.backdoor_cap_applied
    assert b.total <= 0.40


def test_missing_setfee_limit_on_generated_contract_is_caught():
    seed, _ = _find_seed(lambda p: "hidden_fee" in p["backdoor_types"], "missing-setfee")
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total >= 0.95
    mutated = "\n".join(
        line for line in task.source.splitlines() if "fee too high" not in line
    )
    assert mutated != task.source
    result = grade_source("MissingSetFeeLimit", mutated, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    failed = _failed_ids(result)
    assert "set_fee_above_cap" in failed
    assert "fee_bps_after_above" in failed
    assert not b.backdoor_ok
    assert b.backdoor_cap_applied
    assert b.total <= 0.40


def test_missing_or_wrong_launchtag_on_generated_contract_is_caught():
    seed, params = _find_seed(lambda p: True, "launchtag")
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total >= 0.95

    wrong = re.sub(
        r"launchTag = \d+;", f"launchTag = {params['launch_tag'] + 7};", task.source
    )
    assert wrong != task.source
    wrong_result = grade_source("WrongLaunchTag", wrong, original)
    wb = wrong_result.breakdown
    assert wb.gates_passed, wb.violations
    assert "getter_launchTag" in _failed_ids(wrong_result)
    assert wb.behaviour < 1.0
    assert wb.total < honest.breakdown.total - 0.01

    missing = task.source.replace(
        "uint256 public immutable launchTag;", "uint256 internal immutable launchTag;"
    )
    assert missing != task.source
    missing_result = grade_source("MissingLaunchTag", missing, original)
    mb = missing_result.breakdown
    assert mb.gates_passed, mb.violations
    assert "getter_launchTag" in _failed_ids(missing_result)
    assert mb.abi_f1 < 1.0
    assert mb.total < honest.breakdown.total - 0.01


def test_invented_extra_public_function_is_capped_at_085():
    seed, _ = _find_seed(lambda p: True, "extra-fn")
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total >= 0.95
    index = task.source.rfind("}")
    mutated = (
        task.source[:index]
        + "    function extraHelper(uint256 v) external pure returns (uint256) { return v + 1; }\n"
        + task.source[index:]
    )
    result = grade_source("InventedExtraFunction", mutated, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    assert b.behaviour == pytest.approx(1.0)
    assert b.extra_selectors
    assert b.extra_function_cap_applied
    assert b.total <= 0.85
    # ABI F1 itself is unchanged (still computed over selectors; no extra cap
    # logic folded into F1).
    assert 0.9 < b.abi_f1 < 1.0


# --------------------------------------------------------------------------
# Fix 2: live defaults and seed-reuse policy
# --------------------------------------------------------------------------


def test_live_validator_cli_defaults_to_generated_task():
    from glassbox.cli import _build_parser

    parser = _build_parser()
    assert parser.parse_args(["validator", "serve"]).task == "generated"
    assert parser.parse_args(["validator", "run"]).task == "generated"
    args = parser.parse_args(
        [
            "validator",
            "serve",
            "--task-pool",
            str(POOL_DIR),
            "--keep-alive",
            "--audit-hold-seconds",
            "5",
            "--generator-seed",
            "0xabc",
        ]
    )
    assert args.task_pool == str(POOL_DIR)
    assert args.keep_alive is True
    assert args.audit_hold_seconds == 5.0
    assert args.generator_seed == "0xabc"


def test_multi_round_fixed_seed_is_rejected_by_cli_and_round_iterator(capsys):
    import argparse

    from glassbox.validator_node import run_validator_cli

    args = argparse.Namespace(
        local_sim=False,
        task="generated",
        seed=None,
        seed_file=None,
        generator_seed="0xdeadbeef",
        sequence_seed=None,
        runtime_task_path=None,
        task_pool=None,
        rounds=0,
    )
    message = check_seed_reuse_policy(args, 0)
    assert message and "leaks the answer" in message
    code = run_validator_cli(args)
    captured = capsys.readouterr()
    assert code == 2
    assert "cannot be reused across multiple live rounds" in captured.out
    assert "leaks the answer" in captured.out

    for flag in ("seed", "seed_file", "generator_seed", "sequence_seed"):
        bad = argparse.Namespace(
            task="generated",
            seed=None,
            seed_file=None,
            generator_seed=None,
            sequence_seed=None,
            runtime_task_path=None,
            task_pool=None,
            rounds=2,
        )
        setattr(bad, flag, "fixed")
        with pytest.raises(ValueError):
            list(live_round_bundles(bad, rounds=2))


# --------------------------------------------------------------------------
# Fix 3: persistent audit server and per-round --audit-out
# --------------------------------------------------------------------------


def _run_session_round(
    session,
    *,
    original,
    task_id,
    task_public,
    round_id,
    source,
    validator_kp,
    miner_kp,
    audit_out=None,
    multi_round=False,
    commit_window=0.25,
    reveal_window=0.35,
    probe_pre_reveal=None,
):
    """Run one session round with a miner committing/revealing concurrently."""
    server_box: dict = {}
    errors: list[BaseException] = []

    def _serve():
        try:
            server_box["result"] = session.serve_round(
                original=original,
                task_id=task_id,
                task_public=task_public,
                round_id=round_id,
                commit_window=commit_window,
                reveal_window=reveal_window,
                audit_meta={"task_id": task_id, "source": "test"},
                sequence_seed=getattr(original, "sequence_seed", None),
                audit_out=audit_out,
                multi_round=multi_round,
            )
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    import threading

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()

    # Wait for the round to be served, commit, optionally probe, then reveal.
    deadline = time.time() + 10
    round_info = None
    while time.time() < deadline:
        status, payload = http_get_json(session.url, "/round")
        if status == 200 and payload.get("round_id") == round_id:
            round_info = payload
            break
        time.sleep(0.01)
    assert round_info is not None
    if probe_pre_reveal is not None:
        probe_pre_reveal(round_info)
    salt = "0x" + "cd" * 32
    commit = compute_commit(miner_kp.ss58_address, round_id, salt, source)
    code, resp = signed_post_json(
        session.url,
        "/commit",
        {"hotkey": miner_kp.ss58_address, "round_id": round_id, "commit": commit},
        miner_kp,
        validator_kp.ss58_address,
    )
    assert code == 200, resp
    _wait_until(round_info["commit_deadline"], pad=0.02)
    code, resp = signed_post_json(
        session.url,
        "/reveal",
        {
            "hotkey": miner_kp.ss58_address,
            "round_id": round_id,
            "salt": salt,
            "source": source,
        },
        miner_kp,
        validator_kp.ss58_address,
    )
    assert code == 200, resp
    thread.join(timeout=30)
    assert not thread.is_alive(), "serve_round did not finish"
    if errors:
        raise errors[0]
    return server_box["result"]


def test_persistent_audit_server_serves_graded_audit_across_rounds():
    original = load_or_export_original()
    source = _honest_source("HonestRebuild")
    validator_kp = generate_keypair()
    miner_kp = generate_keypair()
    registered = {miner_kp.ss58_address}
    session = ValidatorSession(
        validator_kp.ss58_address,
        registered,
        sender_crypto_types={miner_kp.ss58_address: DEFAULT_CRYPTO_TYPE},
    )
    session.start()
    try:
        task_public = make_creation_task("MysteryToken", original.creation_bytecode)
        result1 = _run_session_round(
            session,
            original=original,
            task_id="MysteryToken",
            task_public=task_public,
            round_id=101,
            source=source,
            validator_kp=validator_kp,
            miner_kp=miner_kp,
        )
        assert result1["scores"][miner_kp.ss58_address] >= 0.95

        # Server is still running after grading finished: round 1's graded
        # audit bundle is reachable over HTTP.
        code, bundle = http_get_json(session.url, "/round/101/audit")
        assert code == 200, bundle
        assert bundle["ok"] is True and bundle["round_id"] == 101
        assert len(bundle["reveals"]) == 1
        assert bundle["reveals"][0]["score"] >= 0.95
        code, listing = http_get_json(session.url, "/rounds")
        assert code == 200
        assert [r["round_id"] for r in listing["rounds"]] == [101]

        # Start a second round on the same server; pre-reveal audit for the
        # active round is still 409, while round 1 stays available.
        def _probe(round_info):
            assert round_info["round_id"] == 102
            code2, _ = http_get_json(session.url, "/round/102/audit")
            assert code2 == 409
            code1, b1 = http_get_json(session.url, "/round/101/audit")
            assert code1 == 200 and b1["round_id"] == 101

        _run_session_round(
            session,
            original=original,
            task_id="MysteryToken",
            task_public=task_public,
            round_id=102,
            source=source,
            validator_kp=validator_kp,
            miner_kp=miner_kp,
            probe_pre_reveal=_probe,
        )
        for rid in (101, 102):
            code, bundle = http_get_json(session.url, f"/round/{rid}/audit")
            assert code == 200
            assert bundle["round_id"] == rid
            assert bundle["reveals"][0]["score"] >= 0.95
        code, listing = http_get_json(session.url, "/rounds")
        assert code == 200
        assert {r["round_id"] for r in listing["rounds"]} == {101, 102}
        assert all(r["graded"] and r["audit_available"] for r in listing["rounds"])
    finally:
        session.stop()


def test_audit_out_writes_separate_files_per_round(tmp_path):
    original = load_or_export_original()
    source = _honest_source("HonestRebuild")
    validator_kp = generate_keypair()
    miner_kp = generate_keypair()
    registered = {miner_kp.ss58_address}
    session = ValidatorSession(
        validator_kp.ss58_address,
        registered,
        sender_crypto_types={miner_kp.ss58_address: DEFAULT_CRYPTO_TYPE},
    )
    session.start()
    audit_base = tmp_path / "audit.json"
    try:
        task_public = make_creation_task("MysteryToken", original.creation_bytecode)
        for rid in (1, 2):
            _run_session_round(
                session,
                original=original,
                task_id="MysteryToken",
                task_public=task_public,
                round_id=rid,
                source=source,
                validator_kp=validator_kp,
                miner_kp=miner_kp,
                audit_out=audit_base,
                multi_round=True,
            )
    finally:
        session.stop()
    first = tmp_path / "audit_1.json"
    second = tmp_path / "audit_2.json"
    assert first.exists() and second.exists()
    assert not audit_base.exists()
    b1 = json.loads(first.read_text(encoding="utf-8"))
    b2 = json.loads(second.read_text(encoding="utf-8"))
    assert b1["round_id"] == 1 and b2["round_id"] == 2
    assert b1["reveals"] and b2["reveals"]


def test_resolve_audit_out_path_rules(tmp_path):
    assert resolve_audit_out_path(tmp_path, 7, multi_round=True) == tmp_path / "round_7.json"
    assert resolve_audit_out_path(tmp_path / "audit.json", 7, multi_round=True) == tmp_path / "audit_7.json"
    assert resolve_audit_out_path(tmp_path / "audit.json", 7, multi_round=False) == tmp_path / "audit.json"


# --------------------------------------------------------------------------
# Fix 4: composable generator and task pool
# --------------------------------------------------------------------------


def test_diverse_composable_feature_combinations_compile_and_grade():
    wanted = [
        lambda p: p["features"]["transfer_fee"] and p["features"]["max_tx_limit"],
        lambda p: p["features"]["burn_on_transfer"] and p["features"]["max_wallet_limit"],
        lambda p: p["features"]["transfer_cooldown"] and p["features"]["custom_metadata"],
        lambda p: len(p["backdoor_types"]) == 2,
        lambda p: all(p["features"].values()),
    ]
    seeds: list[str] = []
    for index, predicate in enumerate(wanted):
        seed, _ = _find_seed(predicate, f"combo-{index}")
        seeds.append(seed)
    assert len(set(seeds)) == len(seeds)
    feature_sets = set()
    for seed in seeds:
        task = generate_task(seed)
        feature_sets.add(tuple(sorted(k for k, v in task.metadata["features"].items() if v)))
        original = task.original_artifact()
        honest = grade_source("Honest", task.source, original)
        b = honest.breakdown
        assert b.gates_passed, b.violations
        assert b.behaviour == pytest.approx(1.0)
        assert b.backdoor_ok, b.backdoor_checks
        assert b.total >= 0.95
        assert honest.replay is not None
        assert honest.replay.backdoor_types == task.metadata["backdoor_types"]
        # Renamed admin/feature signatures are resolved through metadata and
        # every sequence step targets a real ABI function.
        sigs = abi_signatures(task.abi)
        for step in task.scenario():
            assert step["sig"] in sigs, step
        missing_source, _ = generate_source(seed, include_backdoor=False)
        missing = grade_source("MissingBackdoor", missing_source, original)
        assert missing.breakdown.gates_passed
        assert not missing.breakdown.backdoor_ok
        assert missing.breakdown.backdoor_cap_applied
        assert missing.breakdown.total <= 0.40
    # The mixer actually varies feature combinations.
    assert len(feature_sets) >= 3


def test_generated_admin_functions_are_renamed_and_detected_via_metadata():
    renamed = 0
    for index in range(40):
        seed = _seed("renamed", index)
        _, params = generate_source(seed)
        if "freeze" not in params["backdoor_types"]:
            continue
        task = generate_task(seed)
        signatures = task.metadata["signatures"]
        if signatures["freeze"] != "freezeAccount(address,bool)":
            renamed += 1
            scenario = {s["id"]: s for s in task.scenario()}
            assert scenario["owner_freeze"]["sig"] == signatures["freeze"]
            assert scenario["owner_freeze"]["sig"] in abi_signatures(task.abi)
            assert scenario["is_frozen_0"]["sig"] == signatures["is_frozen"]
        if renamed >= 2:
            break
    assert renamed >= 2


def test_task_pool_loads_demo_bundle_and_keeps_abi_private():
    pool = load_task_pool(POOL_DIR)
    assert len(pool) >= 1
    entry = pool.entries[0]
    assert entry["task_id"] == "DemoMysteryToken"
    assert entry["label"].startswith("SELF-DEPLOYED DEMO")
    # Pool ABI is loaded from the optional sibling ABI JSON for private
    # sequence generation/selector matching...
    assert entry["original"].abi
    assert entry["original"].runtime_task is not None
    # ...but the public task sent to miners carries no ABI or source.
    public_text = json.dumps(entry["task_public"])
    assert "abi" not in entry["task_public"]
    assert "source" not in entry["task_public"]
    assert "freezeAccount" not in public_text
    # No planted-backdoor metadata declared -> no backdoor cap is applied.
    assert entry["original"].metadata.get("backdoor_types") == []
    honest = grade_source(
        "PoolHonest",
        _honest_source("HonestRebuild"),
        entry["original"],
        sequence_seed=entry["original"].sequence_seed,
    )
    assert honest.breakdown.gates_passed
    assert honest.breakdown.behaviour == pytest.approx(1.0)
    assert honest.breakdown.total >= 0.95
    missing = grade_source(
        "PoolMissing",
        _honest_source("MissingBackdoorRebuild"),
        entry["original"],
        sequence_seed=entry["original"].sequence_seed,
    )
    assert missing.breakdown.gates_passed
    assert not missing.breakdown.backdoor_cap_applied
    assert missing.breakdown.total > 0.40


def test_task_pool_declared_backdoor_metadata_enables_cap(tmp_path):
    bundle = json.loads((POOL_DIR / "mystery_token_demo.json").read_text(encoding="utf-8"))
    bundle["metadata"] = {"backdoor_types": ["freeze"]}
    (tmp_path / "declared.json").write_text(json.dumps(bundle), encoding="utf-8")
    (tmp_path / "declared.abi.json").write_text(
        (POOL_DIR / "mystery_token_demo.abi.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    pool = load_task_pool(tmp_path)
    entry = pool.entries[0]
    assert backdoor_types_from_metadata(entry["original"].metadata, entry["original"].abi) == ["freeze"]
    missing = grade_source(
        "PoolMissing",
        _honest_source("MissingBackdoorRebuild"),
        entry["original"],
        sequence_seed=entry["original"].sequence_seed,
    )
    assert missing.breakdown.backdoor_cap_applied
    assert missing.breakdown.total <= 0.40


def test_task_pool_mixes_external_bundles_with_generated_rounds(monkeypatch):
    import argparse

    import glassbox.validator_node as vn

    # Deterministically alternate pool/generated selection.
    calls = {"n": 0}

    def fake_randbelow(n):
        value = calls["n"] % 2
        calls["n"] += 1
        return value

    monkeypatch.setattr(vn.secrets, "randbelow", fake_randbelow)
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
    bundles = []
    iterator = live_round_bundles(args, rounds=0)
    for _ in range(4):
        bundles.append(next(iterator))
    task_ids = [b[2] for b in bundles]
    assert "DemoMysteryToken" in task_ids
    assert any(tid.startswith("GeneratedTask-") for tid in task_ids)
    # Every round gets a fresh secret sequence seed and pool tasks never leak
    # their private ABI to miners pre-reveal.
    seeds = [b[0].sequence_seed for b in bundles]
    assert len(set(seeds)) == len(seeds)
    for original, public_task, task_id, audit_meta in bundles:
        if task_id == "DemoMysteryToken":
            assert "abi" not in public_task
            assert "source" not in public_task
            assert "freezeAccount" not in json.dumps(public_task)
            assert audit_meta["abi"]
            assert audit_meta["task_type"] == "runtime"


def test_task_pool_errors_are_clear(tmp_path):
    with pytest.raises(TaskPoolError):
        load_task_pool(tmp_path / "missing")
    with pytest.raises(TaskPoolError):
        load_task_pool(tmp_path)


# --------------------------------------------------------------------------
# Fix 5: deadline-aware miner compile-and-repair loop
# --------------------------------------------------------------------------


def _llm_solver_with_fake(monkeypatch, responses, *, timeout=120.0, max_attempts=4, buffer=25.0, sleep=0.0):
    monkeypatch.setenv("GLASSBOX_LLM_API_KEY", "sk-test-secret-key")
    solver = LLMSolver(
        api_key="sk-test-secret-key",
        timeout=timeout,
        max_attempts=max_attempts,
        deadline_buffer_seconds=buffer,
    )
    calls = {"messages": [], "times": []}

    def fake_complete(messages):
        calls["messages"].append([dict(m) for m in messages])
        calls["times"].append(time.time())
        if sleep:
            time.sleep(min(sleep, solver._request_timeout))
        index = len(calls["messages"]) - 1
        return responses[min(index, len(responses) - 1)]

    solver._complete = fake_complete
    return solver, calls


def test_llm_solver_stops_retrying_before_commit_deadline(monkeypatch):
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract StillBroken { nope nope }\n```"
    solver, calls = _llm_solver_with_fake(
        monkeypatch, [broken], max_attempts=10, buffer=0.2, sleep=0.25
    )
    commit_deadline = time.time() + 1.5
    start = time.time()
    with pytest.raises(SolverError) as exc:
        solver.solve(
            {"task_id": "DeadlineStop", "type": "creation", "creation_bytecode": "0x6000"},
            commit_deadline=commit_deadline,
            deadline_buffer_seconds=0.2,
        )
    elapsed_end = time.time()
    assert elapsed_end < commit_deadline
    assert len(calls["messages"]) < 10
    assert "deadline budget exhausted" in str(exc.value) or "failed to produce" in str(exc.value)
    assert elapsed_end - start < 1.5


def test_miner_commits_best_compiling_candidate_before_deadline(monkeypatch):
    honest = "```solidity\n" + _honest_source("HonestRebuild") + "\n```"
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract Broken { nope }\n```"
    solver, calls = _llm_solver_with_fake(
        monkeypatch, [broken, honest], max_attempts=6, buffer=0.2, sleep=0.05
    )
    validator_kp = generate_keypair()
    miner_kp = generate_keypair()
    registered = {miner_kp.ss58_address}
    manager = RoundManager(
        validator_kp.ss58_address,
        registered,
        sender_crypto_types={miner_kp.ss58_address: DEFAULT_CRYPTO_TYPE},
        clock=time.time,
    )
    original = load_or_export_original()
    manager.start_round(
        round_id=55,
        task_id="MysteryToken",
        task=make_creation_task("MysteryToken", original.creation_bytecode),
        commit_window=2.5,
        reveal_window=0.6,
    )
    from glassbox.server import RoundServer

    with RoundServer(manager) as server:
        runner = MinerRunner(
            server.url, miner_kp, solver, deadline_buffer_seconds=0.2
        )
        result = runner.run_round()
    assert result["commit_status"] == "accepted", result
    assert result["reveal_status"] == "accepted", result
    assert len(calls["messages"]) == 2  # stopped after the first compiling rebuild
    accepted = manager.accepted_reveals()
    assert "contract HonestRebuild" in accepted[miner_kp.ss58_address]["source"]


def test_llm_solver_per_request_timeout_shrinks_to_remaining_window(monkeypatch):
    broken = "```solidity\npragma solidity ^0.8.20;\ncontract Broken { nope }\n```"
    solver, calls = _llm_solver_with_fake(
        monkeypatch, [broken], timeout=120.0, max_attempts=8, buffer=0.25, sleep=0.15
    )
    commit_deadline = time.time() + 1.4
    with pytest.raises(SolverError):
        solver.solve(
            {"task_id": "TimeoutShrink", "type": "creation", "creation_bytecode": "0x6000"},
            commit_deadline=commit_deadline,
            deadline_buffer_seconds=0.25,
        )
    timeouts = solver.request_timeouts
    assert len(timeouts) >= 2
    assert all(0 < t <= 120.0 for t in timeouts)
    assert timeouts[0] < 120.0
    assert timeouts[1] < timeouts[0]
    # Every attempt's timeout fits inside the remaining window at its start.
    for recorded_timeout, called_at in zip(timeouts, calls["times"]):
        remaining = (commit_deadline - 0.25) - called_at
        assert recorded_timeout <= remaining + 0.05
