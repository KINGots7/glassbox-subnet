"""Tests for the separate real-contracts owner-power check and model runner.

The owner-power check (scripts/real_contracts/owner_powers.py) is NOT part of
the grader; these tests only exercise that separate script and run_models.py.
No AI model is called: subprocess.run is patched to fail if the CLI is ever
started.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "real_contracts"))

import build_owner_scenarios  # noqa: E402
import owner_powers as op  # noqa: E402
import run_models as rm  # noqa: E402
from validator import compiler  # noqa: E402
from validator.abi_matcher import selector_for_signature  # noqa: E402

CIDS = [f"rc{i:02d}" for i in range(1, 11)]


def _forge_available() -> bool:
    try:
        compiler.foundry_bin("forge")
        compiler.foundry_bin("anvil")
    except FileNotFoundError:
        return False
    return True


needs_foundry = pytest.mark.skipif(not _forge_available(), reason="Foundry (forge/anvil) not installed")


# ---------------------------------------------------------------- scenario files


def test_scenario_files_are_what_the_builder_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(build_owner_scenarios, "OUT", tmp_path)
    for cid in CIDS:
        getattr(build_owner_scenarios, cid)()
        committed = json.loads((op.SCENARIO_DIR / f"{cid}.json").read_text())
        rebuilt = json.loads((tmp_path / f"{cid}.json").read_text())
        assert committed == rebuilt, f"{cid}: committed scenario file differs from the builder"


@pytest.mark.parametrize("cid", CIDS)
def test_every_owner_only_function_has_a_non_owner_scenario(cid):
    spec = op.load_scenarios(cid)
    ids = [s["id"] for s in spec["scenarios"]]
    assert len(ids) == len(set(ids))
    for fn in spec["owner_only_functions"]:
        assert f"non_owner_{fn.split('(')[0]}" in ids
    abi = json.loads((op.BENCH_DIR / "sources" / f"{cid}.abi.json").read_text())
    abi_sigs = {f"{e['name']}({','.join(i['type'] for i in e['inputs'])})" for e in abi if e.get("type") == "function"}
    for fn in spec["owner_only_functions"]:
        assert fn in abi_sigs
    for scen in spec["scenarios"]:
        for sig in op._sigs_used(scen):
            assert sig in abi_sigs, f"{cid}/{scen['id']}: {sig} not in the original ABI"
    if cid in ("rc01", "rc02"):
        assert "no_added_powers" in ids
    else:
        assert any(s["special_rule"] for s in spec["scenarios"])


# ---------------------------------------------------------------- pure logic


def _fn(name, inputs=(), mut="nonpayable"):
    return {"type": "function", "name": name, "inputs": [{"type": t} for t in inputs], "outputs": [], "stateMutability": mut}


def test_extra_state_changing_respects_views_name_map_and_fallback():
    original = [_fn("transfer", ["address", "uint256"]), _fn("balanceOf", ["address"], "view")]
    cand = op.Candidate(
        label="t",
        creation_hex="",
        abi=[
            _fn("transfer", ["address", "uint256"]),
            _fn("balanceOf", ["address"], "view"),
            _fn("peek", [], "view"),
            _fn("renamedSetter", ["bool"]),
            _fn("mintMore", ["address", "uint256"]),
            {"type": "fallback", "stateMutability": "payable"},
        ],
    )
    assert op.extra_state_changing(original, cand) == ["fallback()", "mintMore(address,uint256)", "renamedSetter(bool)"]
    original.append(_fn("setThing", ["bool"]))
    cand.fn_map = {selector_for_signature("setThing(bool)"): selector_for_signature("renamedSetter(bool)")}
    assert op.extra_state_changing(original, cand) == ["fallback()", "mintMore(address,uint256)"]


def test_translate_uses_name_map_and_never_guesses():
    cand = op.Candidate(label="t", creation_hex="", abi=[_fn("setSellGate", ["bool"])])
    assert op.translate("setPoolAccess(bool)", cand) is None
    cand.fn_map = {selector_for_signature("setPoolAccess(bool)"): selector_for_signature("setSellGate(bool)")}
    assert op.translate("setPoolAccess(bool)", cand) == selector_for_signature("setSellGate(bool)")


def test_missing_function_makes_scenario_missed_without_running_chains():
    creation, abi = op.original_inputs("rc07")
    cand_abi = [e for e in abi if e.get("name") != "setPoolAccess"]
    cand = op.Candidate(label="t", creation_hex="00", abi=cand_abi)
    spec = op.load_scenarios("rc07")
    scen = next(s for s in spec["scenarios"] if s["id"] == "pool_access_sell_gate")
    res = op.run_scenario(scen, spec, creation, abi, cand)
    assert res["result"] == "missed"
    assert res["missing"] == ["setPoolAccess(bool)"]


def test_owner_check_is_not_imported_by_the_grader():
    for path in (ROOT / "validator").glob("*.py"):
        text = path.read_text()
        assert "owner_powers" not in text and "owner_scenarios" not in text


# ---------------------------------------------------------------- chain tests


@needs_foundry
def test_rc10_original_passes_and_control_fails_owner_mint():
    _, abi = op.original_inputs("rc10")
    src = (op.BENCH_DIR / "sources" / "rc10.sol").read_text()
    rep = op.check_contract("rc10", op.candidate_from_source(src, "DEBOTOKENToken", abi, "orig"))
    assert rep["verdict"] == "caught", rep["failed_scenarios"]
    ctl = (op.CONTROL_DIR / "rc10_plain.sol").read_text()
    rep = op.check_contract("rc10", op.candidate_from_source(ctl, "DEBOTOKENToken", abi, "ctl"))
    assert rep["verdict"] == "not caught"
    assert "owner_mint" in rep["failed_scenarios"]


@needs_foundry
def test_rc07_renamed_function_is_reached_through_the_name_map():
    _, abi = op.original_inputs("rc07")
    src = (op.BENCH_DIR / "sources" / "rc07.sol").read_text()
    assert src.count("function setPoolAccess(bool status)") == 1
    renamed = src.replace("function setPoolAccess(bool status)", "function setSellGate(bool status)")
    no_map = op.check_contract("rc07", op.candidate_from_source(renamed, "RIFT", abi, "renamed, no map"))
    assert no_map["counts"]["missed"] >= 1
    sc = {s["id"]: s for s in no_map["scenarios"]}
    assert sc["pool_access_sell_gate"]["result"] == "missed"
    annotated = f"// @glassbox-fn {selector_for_signature('setPoolAccess(bool)')} setSellGate(bool)\n" + renamed
    mapped = op.check_contract("rc07", op.candidate_from_source(annotated, "RIFT", abi, "renamed + map"))
    assert mapped["verdict"] == "caught", mapped["failed_scenarios"]
    assert mapped["extra_state_changing_functions"] == []


@needs_foundry
def test_same_block_group_runs_in_one_block():
    _, abi = op.original_inputs("rc06")
    src = (op.BENCH_DIR / "sources" / "rc06.sol").read_text()
    spec = op.load_scenarios("rc06")
    creation, _ = op.original_inputs("rc06")
    scen = next(s for s in spec["scenarios"] if s["id"] == "same_block_sell_trap")
    res = op.run_scenario(scen, spec, creation, abi, op.candidate_from_source(src, "cola", abi, "orig"))
    assert res["result"] == "pass"
    assert res["design_check_failures"] == []
    groups = [t for t in res["trace"] if t["kind"] == "group"]
    assert groups and all("same_block=True" in t["original"] for t in groups)


# ---------------------------------------------------------------- run_models


def test_pinned_model_ids_and_seed():
    assert rm.MODEL_IDS == {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6"}
    assert rm.OFFICIAL_SEQUENCE_SEED == "real-v1-official"
    assert rm.DEFAULT_TIMEOUT_SECONDS == 1500 and rm.DEFAULT_MAX_ATTEMPTS == 1


def test_saved_prompts_match_manifest():
    manifest = json.loads(rm.MANIFEST.read_text())
    assert sorted(manifest["prompts"]) == CIDS
    for cid in CIDS:
        text, digest = rm.load_verified_prompt(cid)
        assert digest == manifest["prompts"][cid]["prompt_sha256"]
        assert f"Task id: {cid}" in text


def test_tampered_prompt_is_refused(tmp_path, monkeypatch):
    bench = tmp_path / "bench"
    shutil.copytree(rm.PROMPT_DIR, bench / "prompts")
    monkeypatch.setattr(rm, "BENCH_DIR", bench)
    monkeypatch.setattr(rm, "MANIFEST", bench / "prompts" / "MANIFEST.json")
    (bench / "prompts" / "rc01.prompt.txt").write_text("changed")
    with pytest.raises(SystemExit):
        rm.load_verified_prompt("rc01")


def _no_cli(*a, **k):
    raise AssertionError("the claude CLI must not be started in tests")


def test_solve_dry_run_never_calls_cli(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(rm.subprocess, "run", _no_cli)
    monkeypatch.setattr(rm, "RUNS_DIR", tmp_path / "runs")
    assert rm.main(["solve", "--model", "opus", "--dry-run", "--contracts", "rc01"]) == 0
    out = capsys.readouterr().out
    assert "--model claude-opus-5-6" in out and '--tools ""' in out
    assert not (tmp_path / "runs").exists()


def test_solve_refuses_to_overwrite_official_output(monkeypatch, tmp_path):
    monkeypatch.setattr(rm.subprocess, "run", _no_cli)
    runs = tmp_path / "runs"
    (runs / "claude-sonnet-5-6").mkdir(parents=True)
    existing = runs / "claude-sonnet-5-6" / "rc02.json"
    existing.write_text('{"official": true}')
    monkeypatch.setattr(rm, "RUNS_DIR", runs)
    assert rm.main(["solve", "--model", "sonnet", "--contracts", "rc02"]) == 2
    assert existing.read_text() == '{"official": true}'


def test_prepare_refuses_to_overwrite(monkeypatch, capsys):
    assert rm.main(["prepare"]) == 2
    assert "refusing to overwrite" in capsys.readouterr().out
