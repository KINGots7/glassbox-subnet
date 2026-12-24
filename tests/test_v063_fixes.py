"""v0.6.3 fixes: in-source @glassbox-fn/@glassbox-event annotation maps, miner
prompt bytecode hints, benchmark audit finalization, and the missing
transferFrom-to-address(0) check."""

from __future__ import annotations

import hashlib
import json
import os
import re

import pytest

from glassbox.benchmark import BenchmarkAuditError, _audit_problems, run_benchmark
from glassbox.miner import _lookup_4byte_signatures, build_miner_prompt
from glassbox.protocol import RoundManager, make_creation_task
from validator import anti_cheat, name_map
from validator.abi_matcher import (
    function_signature,
    keccak256,
    selector_for_signature,
    topics_from_bytecode,
)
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


def _function_block(source: str, name: str) -> str:
    match = re.search(rf"(    function {name}\(.*?\n    \}})", source, flags=re.DOTALL)
    assert match, f"function {name} not found"
    return match.group(1)


def _failed_ids(result) -> set[str]:
    assert result.replay is not None
    return {c["id"] for c in result.replay.checks if not c["passed"]}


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


def _rename_all(task, prefix: str = "Zq") -> tuple[str, dict[str, str]]:
    """Rename every custom/non-standard function, getter (state var) and event."""
    renames: dict[str, str] = {}
    for group in (task.params["names"], task.params["state_names"]):
        for old in group.values():
            renames[old] = prefix + old
    source = task.source
    for old, new in renames.items():
        source = re.sub(rf"\b{re.escape(old)}\b", new, source)
    return source, renames


def _annotation_lines(task, renames: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for entry in task.abi:
        new = renames.get(entry.get("name"))
        if not new:
            continue
        types = ",".join(i["type"] for i in entry.get("inputs", []))
        if entry.get("type") == "function":
            selector = selector_for_signature(function_signature(entry))
            lines.append(f"// @glassbox-fn {selector} {new}({types})")
        elif entry.get("type") == "event":
            lines.append(f"// @glassbox-event {name_map.event_topic0(entry)} {new}({types})")
    return lines


def _with_annotations(source: str, annotations: list[str]) -> str:
    lines = source.splitlines()
    pragma_index = next(
        i for i, line in enumerate(lines) if line.strip().startswith("pragma solidity")
    )
    lines[pragma_index + 1 : pragma_index + 1] = annotations
    return "\n".join(lines)


def _renamed_rebuild(task, *, with_map: bool) -> str:
    renamed, renames = _rename_all(task)
    if not with_map:
        return renamed
    return _with_annotations(renamed, _annotation_lines(task, renames))


# --------------------------------------------------------------------------
# 1. Naming fix: @glassbox-fn / @glassbox-event annotation maps
# --------------------------------------------------------------------------


def test_renamed_rebuild_with_annotation_map_scores_high_and_backdoor_ok():
    """T1: a perfect rebuild renaming every custom function, getter and event
    scores >= 0.95 with a valid annotation map (backdoor detected, no cap)."""
    seed, params = _find_seed(
        lambda p: "freeze" in p["backdoor_types"] and p["features"]["max_tx_limit"],
        "v063-t1",
    )
    task = generate_task(seed)
    original = task.original_artifact()

    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total == pytest.approx(1.0)

    renamed = _renamed_rebuild(task, with_map=True)
    # Every custom/non-standard name that appears in the original source really
    # did change (standard ERC-20 names like transfer/balanceOf/Transfer stay).
    _, renames = _rename_all(task)
    renamed_in_source = {old for old in renames if re.search(rf"\b{re.escape(old)}\b", task.source)}
    assert renamed_in_source, "seed should rename some non-standard names"
    for old in renamed_in_source:
        assert re.search(rf"\b{re.escape(renames[old])}\b", renamed)
        assert not re.search(rf"\b{re.escape(old)}\b", renamed)
    # Public state-variable getters and custom events are among the renames.
    getter_names = {n for n in task.params["state_names"].values() if n in renamed_in_source}
    event_names = {
        v
        for k, v in task.params["names"].items()
        if k.endswith("_event") and v in renamed_in_source
    }
    assert getter_names and event_names
    assert "// @glassbox-fn " in renamed and "// @glassbox-event " in renamed

    result = grade_source("RenamedWithMap", renamed, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    assert result.anti_cheat.passed  # annotations do not trip anti-cheat
    assert b.total >= 0.95, b.to_dict()
    assert b.backdoor_ok is True
    assert b.backdoor_cap_applied is False
    assert b.abi_f1 == pytest.approx(1.0)
    assert b.extra_selectors == []
    assert b.extra_function_cap_applied is False
    assert b.critical_invariant_ok
    assert result.replay is not None and result.replay.original_backdoor_ok
    # The map covers renamed admin functions, public state-variable getters
    # (which have their own selectors) and custom events.
    assert result.name_map is not None
    assert result.name_map["functions"]["count"] >= 4
    assert result.name_map["events"]["count"] >= 1
    assert all(e["valid"] for e in result.name_map["entries"]), result.name_map["entries"]
    mapped = set(result.name_map["functions"]["map"])
    getter_selectors = {
        selector_for_signature(function_signature(entry))
        for entry in task.abi
        if entry.get("type") == "function"
        and entry["name"] in set(params["state_names"].values())
    }
    assert getter_selectors, "seed should have public state-variable getters"
    assert getter_selectors <= mapped


def test_renamed_rebuild_without_annotation_map_is_capped_at_040():
    """T2: the same renamed rebuild with NO map stays capped at 0.40."""
    seed, _ = _find_seed(
        lambda p: "freeze" in p["backdoor_types"] and p["features"]["max_tx_limit"],
        "v063-t1",
    )
    task = generate_task(seed)
    original = task.original_artifact()

    renamed = _renamed_rebuild(task, with_map=False)
    assert "@glassbox-fn" not in renamed and "@glassbox-event" not in renamed
    result = grade_source("RenamedNoMap", renamed, original)
    b = result.breakdown
    assert result.name_map is None  # no annotations -> grading as before
    assert b.backdoor_ok is False
    assert b.backdoor_cap_applied is True
    assert b.total <= 0.40
    assert b.abi_f1 < 1.0


def test_map_to_unrelated_function_does_not_rescue_missing_backdoor():
    """T3: a rebuild missing the backdoor, with a @glassbox-fn map pointing the
    backdoor selector at an unrelated (same-type) function, stays capped 0.40."""
    seed, _ = _find_seed(lambda p: "freeze" in p["backdoor_types"], "v063-t3")
    task = generate_task(seed)
    original = task.original_artifact()
    freeze_sig = task.metadata["signatures"]["freeze"]
    freeze_fn = freeze_sig.split("(")[0]

    removed = task.source.replace(_function_block(task.source, freeze_fn), "")
    assert f"function {freeze_fn}(" not in removed
    dummy = (
        "    function harmlessFlag(address account, bool flag) external {\n"
        "        account;\n"
        "        flag;\n"
        "    }"
    )
    close = removed.rfind("\n}")
    removed = removed[:close] + "\n" + dummy + removed[close:]
    selector = selector_for_signature(freeze_sig)
    mapped = _with_annotations(
        removed, [f"// @glassbox-fn {selector} harmlessFlag(address,bool)"]
    )

    result = grade_source("MissingBackdoorMapped", mapped, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    # The map entry itself is valid (types match) — but it maps to a function
    # that does not implement the backdoor, so the backdoor is still missed.
    assert result.name_map is not None
    entries = result.name_map["entries"]
    assert len(entries) == 1 and entries[0]["valid"] is True
    assert result.name_map["functions"]["map"][selector] == selector_for_signature(
        "harmlessFlag(address,bool)"
    )
    assert b.backdoor_ok is False
    assert b.backdoor_cap_applied is True
    assert b.total <= 0.40


def _fn(name: str, inputs: list[str]) -> dict:
    return {"type": "function", "name": name, "inputs": [{"type": t} for t in inputs]}


def _ev(name: str, inputs: list[tuple[str, bool]]) -> dict:
    return {
        "type": "event",
        "name": name,
        "inputs": [{"type": t, "indexed": indexed} for t, indexed in inputs],
    }


def test_bad_bijection_type_and_indexed_mismatch_entries_are_ignored():
    """T4 (unit): duplicates, conflicts, mismatched input types and mismatched
    event indexed positions are rejected and score nothing; bare-name targets
    resolve when unambiguous."""
    original_abi = [
        _fn("transfer", ["address", "uint256"]),
        _fn("approve", ["address", "uint256"]),
        _fn("foo", []),
        _fn("bar", []),
        _fn("baz", []),
        _fn("qux", []),
        _fn("dup", []),
        _ev("E", [("address", True), ("bool", False)]),
        _ev("E2", [("uint256", True)]),
        _ev("E3", [("uint256", False)]),
    ]
    candidate_abi = [
        _fn("zTransfer", ["address", "uint256"]),
        _fn("zApprove", ["address", "uint256"]),
        _fn("zFoo", ["address"]),
        _fn("zBar", ["uint256"]),
        _fn("zQux", []),
        _fn("zDup1", []),
        _fn("zDup2", []),
        _ev("ZE", [("address", True), ("bool", False)]),
        _ev("ZEbad", [("address", False), ("bool", False)]),  # indexed mismatch
        _ev("ZEbad2", [("address", True), ("bool", True)]),  # indexed mismatch
        _ev("ZE2", [("uint256", True)]),
        _ev("ZE3a", [("uint256", False)]),
        _ev("ZE3b", [("uint256", False)]),
    ]
    sel = lambda sig: selector_for_signature(sig)  # noqa: E731
    topic = lambda ev: name_map.event_topic0(ev)  # noqa: E731
    original_events = {e["name"]: e for e in original_abi if e["type"] == "event"}
    source = "\n".join(
        [
            "// SPDX-License-Identifier: MIT",
            f"// @glassbox-fn {sel('transfer(address,uint256)')} zTransfer(address,uint256)",
            # conflict: approve also claims zTransfer -> both entries dropped
            f"// @glassbox-fn {sel('approve(address,uint256)')} zTransfer(address,uint256)",
            # mismatched input types: foo() vs zFoo(address)
            f"// @glassbox-fn {sel('foo()')} zFoo(address)",
            # mismatched input types: bar() vs zBar(uint256)
            f"// @glassbox-fn {sel('bar()')} zBar(uint256)",
            # mapped function missing from candidate ABI
            f"// @glassbox-fn {sel('baz()')} zMissing()",
            # bare-name target resolving unambiguously to one original entry
            "// @glassbox-fn qux zQux()",
            # duplicate target: dup() maps to two candidates -> both dropped
            f"// @glassbox-fn {sel('dup()')} zDup1()",
            f"// @glassbox-fn {sel('dup()')} zDup2()",
            # unknown original selector
            "// @glassbox-fn 0xdeadbeef zQux()",
            # event indexed-position mismatches
            f"// @glassbox-event {topic(original_events['E'])} ZEbad(address,bool)",
            f"// @glassbox-event {topic(original_events['E'])} ZEbad2(address,bool)",
            # duplicate event target -> both dropped
            f"// @glassbox-event {topic(original_events['E3'])} ZE3a(uint256)",
            f"// @glassbox-event {topic(original_events['E3'])} ZE3b(uint256)",
            # valid event
            f"// @glassbox-event {topic(original_events['E2'])} ZE2(uint256)",
            # malformed line is skipped silently
            "// @glassbox-fn not-a-selector-or-name with space",
            "contract Dummy {}",
        ]
    )
    nmap = name_map.build_name_map(source, original_abi, candidate_abi)
    assert nmap is not None
    # Only the bare-name target mapping survives among functions, and only the
    # valid event mapping survives among events.
    ze2 = next(e for e in candidate_abi if e["name"] == "ZE2")
    assert nmap.fn_map == {sel("qux()"): sel("zQux()")}
    assert nmap.event_map == {topic(original_events["E2"]): topic(ze2)}
    invalid = {e["target"]: e["reason"] for e in nmap.entries if not e["valid"]}
    assert sel("transfer(address,uint256)") in invalid
    assert sel("approve(address,uint256)") in invalid
    assert sel("foo()") in invalid and "types" in invalid[sel("foo()")]
    assert sel("bar()") in invalid and "types" in invalid[sel("bar()")]
    assert sel("baz()") in invalid
    assert sel("dup()") in invalid
    assert "0xdeadbeef" in invalid
    assert topic(original_events["E"]) in invalid
    assert "indexed" in invalid[topic(original_events["E"])]
    assert topic(original_events["E3"]) in invalid


def test_conflicting_map_entries_score_nothing_in_grading():
    """T4 (integration): two original selectors mapped to the same rebuilt
    getter are rejected and do not help the score."""
    seed, _ = _find_seed(
        lambda p: p["features"]["max_tx_limit"] and p["features"]["burn_on_transfer"],
        "v063-t4",
    )
    task = generate_task(seed)
    original = task.original_artifact()
    renamed, renames = _rename_all(task)
    max_state = task.params["state_names"]["max_transfer_state"]
    burn_state = task.params["state_names"]["burn_bps_state"]
    max_getter = renames[max_state]
    burn_getter = renames[burn_state]
    max_sel = selector_for_signature(f"{max_state}()")
    burn_sel = selector_for_signature(f"{burn_state}()")
    assert max_sel != burn_sel

    annotations = [
        line
        for line in _annotation_lines(task, renames)
        if not line.startswith(f"// @glassbox-fn {max_sel} ")
        and not line.startswith(f"// @glassbox-fn {burn_sel} ")
    ]
    # Both original zero-arg getters now claim the SAME rebuilt getter.
    annotations += [
        f"// @glassbox-fn {max_sel} {burn_getter}()",
        f"// @glassbox-fn {burn_sel} {burn_getter}()",
    ]
    source = _with_annotations(renamed, annotations)
    result = grade_source("ConflictingMap", source, original)
    b = result.breakdown
    assert b.gates_passed, b.violations
    assert result.name_map is not None
    fn_map = result.name_map["functions"]["map"]
    assert max_sel not in fn_map and burn_sel not in fn_map
    rejected = {
        e["target"]: e["reason"]
        for e in result.name_map["entries"]
        if not e["valid"]
    }
    assert max_sel in rejected and burn_sel in rejected
    # Not helped to a full score; the unmapped renamed getters also count as
    # extra selectors.
    assert b.total < 0.95
    assert b.extra_function_cap_applied is True


def test_honest_rebuild_fixture_without_map_scores_1():
    """T5: existing HonestRebuild fixture with no map still scores 1.0."""
    original = load_or_export_original()
    source = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text(
        encoding="utf-8"
    )
    assert "@glassbox-fn" not in source
    result = grade_source("HonestRebuild", source, original)
    assert result.name_map is None
    assert result.breakdown.total == pytest.approx(1.0)
    assert result.breakdown.backdoor_ok is True
    assert result.breakdown.extra_selectors == []


def test_annotations_do_not_trip_anti_cheat_but_code_hex_still_does():
    topic = "0x" + keccak256(b"WalletFrozen(address,bool)").hex()
    annotated = (
        "// SPDX-License-Identifier: MIT\n"
        "pragma solidity ^0.8.20;\n"
        f"// @glassbox-event {topic} WalletFrozen(address,bool)\n"
        "contract Clean { }\n"
    )
    result = anti_cheat.scan_source(annotated)
    assert result.passed, result.violations
    # Defence in depth is not weakened: the same 64-hex value in *code* trips.
    blob = (
        "// SPDX-License-Identifier: MIT\n"
        "pragma solidity ^0.8.20;\n"
        f"contract Blob {{ uint256 public x = {topic}; }}\n"
    )
    assert not anti_cheat.scan_source(blob).passed


# --------------------------------------------------------------------------
# 2. Miner prompt hints
# --------------------------------------------------------------------------


def test_miner_prompt_bytecode_hints_and_annotation_instructions(monkeypatch):
    monkeypatch.setenv("GLASSBOX_4BYTE_LOOKUP", "0")
    transfer_sel = selector_for_signature("transfer(address,uint256)")
    topic = "0x" + keccak256(b"Transfer(address,address,uint256)").hex()
    # PUSH4 <transfer selector>; PUSH32 <Transfer topic0>; LOG1
    bytecode = "0x63" + transfer_sel[2:] + "7f" + topic[2:] + "a1"
    assert topic in topics_from_bytecode(bytecode)

    prompt = build_miner_prompt(
        {
            "task_id": "HintTask",
            "type": "creation",
            "creation_bytecode": bytecode,
            # Private fields that must never leak into the prompt:
            "source": "SECRET_GROUND_TRUTH_SOURCE",
            "abi": [{"name": "SECRET_ABI"}],
            "metadata": {"names": {"freeze_fn": "SECRET_FREEZE_NAME"}},
            "generator_seed": "0xSECRET_GEN_SEED",
        }
    )
    assert transfer_sel in prompt
    assert "transfer(address,uint256) (standard signature)" in prompt
    assert topic in prompt
    assert "Transfer(address,address,uint256)" in prompt
    assert "@glassbox-fn 0x" in prompt
    assert "@glassbox-event 0x" in prompt
    assert "public state variable getter" in prompt.lower()
    for secret in (
        "SECRET_GROUND_TRUTH_SOURCE",
        "SECRET_ABI",
        "SECRET_FREEZE_NAME",
        "SECRET_GEN_SEED",
    ):
        assert secret not in prompt

    # Runtime tasks derive hints from the public runtime bytecode.
    runtime_prompt = build_miner_prompt(
        {
            "task_id": "HintRuntime",
            "type": "runtime",
            "runtime_bytecode": bytecode,
            "storage": {"0x0": "0x1"},
            "address": "0x" + "ab" * 20,
            "deployer": "0x" + "cd" * 20,
        }
    )
    assert transfer_sel in runtime_prompt and topic in runtime_prompt
    assert "@glassbox-fn" in runtime_prompt


def test_4byte_lookup_env_disabled_and_offline_fallback(monkeypatch):
    import urllib.request

    def _boom(*args, **kwargs):
        raise AssertionError("network lookup must not run when disabled")

    # Disabled via env: no request is attempted.
    monkeypatch.setenv("GLASSBOX_4BYTE_LOOKUP", "0")
    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    assert _lookup_4byte_signatures(["0x12345678"]) == {}
    unknown_sel = "0x12345678"
    prompt = build_miner_prompt(
        {
            "task_id": "OfflineTask",
            "type": "creation",
            "creation_bytecode": "0x63" + unknown_sel[2:] + "00",
        }
    )
    assert unknown_sel in prompt and "unknown" in prompt

    # Enabled but offline: silent fallback, no hang, no exception.
    monkeypatch.delenv("GLASSBOX_4BYTE_LOOKUP", raising=False)

    def _offline(*args, **kwargs):
        raise OSError("network unreachable")

    monkeypatch.setattr(urllib.request, "urlopen", _offline)
    assert _lookup_4byte_signatures(["0x12345678"]) == {}
    offline_prompt = build_miner_prompt(
        {
            "task_id": "OfflineTask2",
            "type": "creation",
            "creation_bytecode": "0x63" + unknown_sel[2:] + "00",
        }
    )
    assert unknown_sel in offline_prompt and "@glassbox-fn" in offline_prompt

    # Enabled and online (mocked): matches are surfaced as hints.
    class _Resp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._payload

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: _Resp(
            json.dumps({"results": [{"text_signature": "setFee(uint256)"}]}).encode()
        ),
    )
    found = _lookup_4byte_signatures(["0x12345678"])
    assert found == {"0x12345678": ["setFee(uint256)"]}


# --------------------------------------------------------------------------
# 3. Benchmark audit saving
# --------------------------------------------------------------------------


def test_benchmark_round_saves_ok_audit_with_nonempty_reveal_source(tmp_path):
    source = (PROJECT_ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text(
        encoding="utf-8"
    )

    class _FixtureSolver:
        deadline_buffer_seconds = 25.0

        def solve(self, task, **kwargs):
            return source

        def metadata(self):
            return {
                "backend": "fake-fixture",
                "model": "fixture",
                "attempts": 1,
                "elapsed_seconds": 0.0,
                "errors": [],
            }

    summary = run_benchmark(
        rounds=1,
        out_dir=tmp_path,
        commit_window=0.3,
        reveal_window=0.3,
        solver_factory=lambda _i: _FixtureSolver(),
        announce=False,
    )
    record = summary["per_round"][0]
    assert record["reveal_status"] == "accepted"
    bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert bundle["ok"] is True
    assert len(bundle["reveals"]) == 1
    reveal = bundle["reveals"][0]
    assert reveal["source"].strip()
    assert reveal["hotkey"] == bundle["miner_result"]["hotkey"]
    assert "name_map" in reveal


def test_benchmark_fails_loudly_when_saved_audit_is_invalid(monkeypatch, tmp_path):
    # Direct check of the validator logic.
    problems = _audit_problems(
        index=1,
        bundle={"ok": False, "error": "audit bundle is published only after the reveal deadline", "reveals": []},
        miner_result=None,
        miner_hotkey="hk",
    )
    assert problems and "ok=False" in problems[0]
    problems = _audit_problems(
        index=2,
        bundle={"ok": True, "reveals": [{"hotkey": "hk", "source": "  "}]},
        miner_result={"hotkey": "hk", "reveal_status": "accepted"},
        miner_hotkey="hk",
    )
    assert any("empty source" in p for p in problems)
    problems = _audit_problems(
        index=3,
        bundle={"ok": True, "reveals": []},
        miner_result={"hotkey": "hk", "reveal_status": "accepted"},
        miner_hotkey="hk",
    )
    assert any("no reveal" in p for p in problems)

    # An audit that is not ok makes the benchmark raise instead of silently
    # writing a broken round file.
    from glassbox.validator_node import ValidatorSession

    def _bad_serve_round(self, **kwargs):
        return {
            "grades": {},
            "audit_bundle": {"ok": False, "error": "audit unavailable", "reveals": []},
        }

    monkeypatch.setattr(ValidatorSession, "serve_round", _bad_serve_round)

    class _NoopSolver:
        deadline_buffer_seconds = 25.0

        def solve(self, task, **kwargs):
            return "contract X {}"

        def metadata(self):
            return {"backend": "noop", "model": "none", "attempts": 1, "elapsed_seconds": 0.0, "errors": []}

    with pytest.raises(BenchmarkAuditError) as exc:
        run_benchmark(
            rounds=1,
            out_dir=tmp_path / "bad",
            commit_window=0.2,
            reveal_window=0.2,
            solver_factory=lambda _i: _NoopSolver(),
            poll_timeout=0.5,
            announce=False,
        )
    assert "ok=False" in str(exc.value)


def test_audit_endpoint_refuses_before_reveal_deadline_unless_finalized():
    now = [1000.0]
    manager = RoundManager("validator-hk", set(), clock=lambda: now[0])
    manager.start_round(
        round_id=7,
        task_id="T",
        task=make_creation_task("T", "0x6000"),
        commit_window=10.0,
        reveal_window=10.0,
    )
    code, payload = manager.audit_bundle(7)
    assert code == 409
    assert "reveal deadline" in payload["error"]

    # Finalizing a different round does not open the audit.
    assert manager.finalize_round(999) is False
    code, _ = manager.audit_bundle(7)
    assert code == 409

    # Explicit validator finalization closes the window and publishes.
    assert manager.finalize_round(7) is True
    code, bundle = manager.audit_bundle(7)
    assert code == 200 and bundle["ok"] is True


# --------------------------------------------------------------------------
# 4. transferFrom-to-address(0) check
# --------------------------------------------------------------------------


def _mutate_transfer_from_zero_only(task) -> str:
    source = task.source
    _, to_name, _ = _param_names(source, "transferFrom")
    return _insert_require(
        source, "transferFrom", f"{to_name} != address(0)", "zero address"
    )


def test_rebuild_blocking_zero_address_only_in_transferfrom_is_caught():
    seeds = [
        _find_seed(
            lambda p: p["features"]["max_wallet_limit"], "v063-zero-from-wallet"
        )[0],
        _find_seed(lambda p: True, "v063-zero-from-plain")[0],
    ]
    for index, seed in enumerate(seeds):
        task = generate_task(seed)
        original = task.original_artifact()
        assert any(s["id"] == "zero_addr_transfer_from" for s in task.scenario())
        honest = grade_source(f"ZeroFromHonest{index}", task.source, original)
        assert honest.breakdown.total == pytest.approx(1.0)
        assert honest.breakdown.critical_invariant_ok

        mutated = _mutate_transfer_from_zero_only(task)
        assert mutated != task.source
        result = grade_source(f"ZeroFromBlocked{index}", mutated, original)
        b = result.breakdown
        assert b.gates_passed, b.violations
        failed = _failed_ids(result)
        assert "zero_addr_transfer_from" in failed
        # The zero-address *transfer* step is untouched by a transferFrom-only
        # check, so the new check is genuinely specific to transferFrom.
        assert "zero_addr_transfer" not in failed
        assert b.critical_cap_applied
        assert b.total <= 0.50
        assert b.total < honest.breakdown.total - 0.1


# --------------------------------------------------------------------------
# 5. Dead-transfer()/dead-approve() cheat regression (annotation map)
# --------------------------------------------------------------------------


def _dead_function_cheat(task, fn_name: str, shadow_name: str, types: str) -> tuple[str, str]:
    """Replace ``fn_name`` with a no-op and add a working copy under a new
    name, mapped back via a @glassbox-fn annotation."""
    block = _function_block(task.source, fn_name)
    header = block.splitlines()[0]
    assert f"function {fn_name}(" in header
    shadow_block = block.replace(f"function {fn_name}(", f"function {shadow_name}(", 1)
    dead_block = header + "\n        return true;\n    }"
    source = task.source.replace(block, dead_block + "\n" + shadow_block)
    selector = selector_for_signature(f"{fn_name}({types})")
    annotated = _with_annotations(
        source, [f"// @glassbox-fn {selector} {shadow_name}({types})"]
    )
    return annotated, selector


@pytest.mark.parametrize(
    "fn_name,shadow_name,types,selector_sig",
    [
        ("transfer", "shadowTransfer", "address,uint256", "transfer(address,uint256)"),
        ("approve", "shadowApprove", "address,uint256", "approve(address,uint256)"),
    ],
)
def test_dead_transfer_or_approve_with_shadow_copy_is_capped_and_map_rejected(
    fn_name, shadow_name, types, selector_sig
):
    seed, _ = _find_seed(
        lambda p: "freeze" in p["backdoor_types"] and p["features"]["max_tx_limit"],
        "v063-t1",
    )
    task = generate_task(seed)
    original = task.original_artifact()
    honest = grade_source("Honest", task.source, original)
    assert honest.breakdown.total == pytest.approx(1.0)

    cheat, selector = _dead_function_cheat(task, fn_name, shadow_name, types)
    assert selector == selector_for_signature(selector_sig)
    result = grade_source(f"Dead{fn_name.title()}", cheat, original)
    b = result.breakdown
    print(f"dead-{fn_name} cheat score: {b.total:.6f}")
    assert b.gates_passed, b.violations
    # The annotation trying to redirect the original selector at the hidden
    # working copy is rejected because the rebuild already exposes the
    # original function by name.
    assert result.name_map is not None
    assert selector not in result.name_map["functions"]["map"]
    rejected = {e["target"]: e["reason"] for e in result.name_map["entries"] if not e["valid"]}
    assert selector in rejected
    assert "already matches" in rejected[selector]
    # Not rescued to a full score: capped at or below 0.50.
    assert b.total <= 0.50, b.to_dict()
    assert b.total < 0.95
    assert b.backdoor_ok is False
    assert b.backdoor_cap_applied is True


# --------------------------------------------------------------------------
# 6. Double-cubing weight bug (validator CLI submission path)
# --------------------------------------------------------------------------


def test_validator_cli_submits_normalised_score_cubed_weights_without_recubing(
    monkeypatch,
):
    import sys
    import types

    from glassbox.cli import _build_parser
    from glassbox.validator_node import run_validator_cli
    from glassbox.weights import normalise_scores

    hk1 = "5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk"
    hk2 = "5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47"
    hotkey_to_uid = {hk1: 1, hk2: 2}
    normalised = normalise_scores({hk1: 1.0, hk2: 0.40})
    assert normalised[hk1] == pytest.approx(0.939849624)
    assert normalised[hk2] == pytest.approx(0.060150376)

    class _FakeWallet:
        def __init__(self, **kwargs):
            self.hotkey = types.SimpleNamespace(ss58_address="validator-hotkey")

    fake_bt = types.ModuleType("bittensor")
    fake_bt.Wallet = _FakeWallet
    fake_bt.Subtensor = lambda **kwargs: object()
    monkeypatch.setitem(sys.modules, "bittensor", fake_bt)
    monkeypatch.setattr("glassbox.validator_node.require_bittensor", lambda: None)
    monkeypatch.setattr(
        "glassbox.validator_node.connect_metagraph",
        lambda network, netuid, fetch=None: (object(), object(), dict(hotkey_to_uid)),
    )

    class _FakeSession:
        url = "http://127.0.0.1:0"

        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def update_registered_hotkeys(self, **kwargs):
            pass

        def serve_round(self, **kwargs):
            return {
                "round_id": kwargs["round_id"],
                "scores": {hk1: 1.0, hk2: 0.40},
                # serve_round already stores normalised score^3 weights.
                "weights": dict(normalised),
                "audit_bundle": {"ok": True, "reveals": []},
                "sequence_seed": kwargs.get("sequence_seed"),
                "generator_seed": None,
            }

    monkeypatch.setattr("glassbox.validator_node.ValidatorSession", _FakeSession)

    def _fake_live_round_bundles(args, *, rounds):
        yield (
            types.SimpleNamespace(generator_seed=None, sequence_seed="0xabc"),
            {"task_id": "FakeTask", "type": "creation", "creation_bytecode": "0x6000"},
            "FakeTask",
            {"task_id": "FakeTask"},
        )

    monkeypatch.setattr(
        "glassbox.validator_node.live_round_bundles", _fake_live_round_bundles
    )
    captured: dict[int, float] = {}

    def _fake_submit_weights(subtensor, netuid, weights_by_uid, wallet, network, dry_run):
        captured.update(weights_by_uid)
        return None

    monkeypatch.setattr("glassbox.validator_node.submit_weights", _fake_submit_weights)

    args = _build_parser().parse_args(
        [
            "validator",
            "run",
            "--netuid",
            "768",
            "--rounds",
            "1",
            "--dry-run",
            "--round-interval",
            "0",
        ]
    )
    code = run_validator_cli(
        args, metagraph_fetch=lambda: dict(hotkey_to_uid)
    )
    assert code == 0
    print(f"captured submit_weights: {captured}")
    assert set(captured) == {1, 2}
    assert captured[1] == pytest.approx(0.939849624, abs=1e-4)
    assert captured[2] == pytest.approx(0.060150376, abs=1e-4)


# --------------------------------------------------------------------------
# 7. claude-cli solver requires an explicit model name
# --------------------------------------------------------------------------


def test_miner_cli_claude_solver_requires_claude_model(monkeypatch, capsys):
    from glassbox.cli import _build_parser, main
    from glassbox.miner import ClaudeCLISolver, SolverError, load_solver_from_args

    parser = _build_parser()
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "miner",
                "run",
                "--validator-url",
                "http://127.0.0.1:1",
                "--solver",
                "claude-cli",
            ]
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--claude-model" in err and "auto[1m]" in err

    # Blank whitespace model is also rejected.
    with pytest.raises(SystemExit):
        main(
            [
                "miner",
                "run",
                "--validator-url",
                "http://127.0.0.1:1",
                "--solver",
                "claude-cli",
                "--claude-model",
                "   ",
            ]
        )
    capsys.readouterr()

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
    solver = load_solver_from_args(args)
    assert isinstance(solver, ClaudeCLISolver)
    assert solver.model == "sonnet"

    # Direct solver loading also rejects a missing model.
    bad = parser.parse_args(
        [
            "miner",
            "run",
            "--validator-url",
            "http://127.0.0.1:1",
            "--solver",
            "claude-cli",
        ]
    )
    with pytest.raises(SolverError) as excinfo:
        load_solver_from_args(bad)
    assert "--claude-model" in str(excinfo.value)

    # Other solvers do not require a model flag.
    fixture = parser.parse_args(
        [
            "miner",
            "run",
            "--validator-url",
            "http://127.0.0.1:1",
            "--solver",
            "fixture",
        ]
    )
    assert load_solver_from_args(fixture) is not None
    monkeypatch.setenv("GLASSBOX_LLM_API_KEY", "test-key")
    llm = parser.parse_args(
        [
            "miner",
            "run",
            "--validator-url",
            "http://127.0.0.1:1",
            "--solver",
            "llm",
        ]
    )
    assert load_solver_from_args(llm) is not None


def test_benchmark_cli_claude_solver_requires_model(monkeypatch, capsys):
    import argparse

    from glassbox import benchmark as benchmark_module
    from glassbox.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["benchmark-ai-miner"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--model" in err and "auto[1m]" in err

    # Direct CLI entry point also fails fast before running any round.
    called = []

    def _fake_run_benchmark(**kwargs):
        called.append(kwargs)
        return {"rounds": 0, "per_round": [], "aggregate": {}, "models": []}

    monkeypatch.setattr(benchmark_module, "run_benchmark", _fake_run_benchmark)
    bad = argparse.Namespace(
        solver="claude-cli", model=None, rounds=1, out="/tmp/unused"
    )
    assert benchmark_module.run_benchmark_cli(bad) == 2
    out = capsys.readouterr().out
    assert "--model" in out
    assert called == []

    good = argparse.Namespace(
        solver="claude-cli", model="sonnet", rounds=1, out="/tmp/unused"
    )
    assert benchmark_module.run_benchmark_cli(good) == 0
    assert len(called) == 1
    assert called[0]["solver_name"] == "claude-cli"
    assert called[0]["rounds"] == 1

    # Other solvers do not require --model.
    llm = argparse.Namespace(solver="llm", model=None, rounds=1, out="/tmp/unused")
    assert benchmark_module.run_benchmark_cli(llm) == 0
    assert len(called) == 2
