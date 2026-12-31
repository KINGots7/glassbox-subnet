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


def _sc(i, result="pass", special=False):
    return {"id": i, "result": result, "special_rule": special}


def test_caught_and_full_match_definitions():
    # rc01: no caught metric
    m = op.owner_metrics("rc01", [_sc("basic_erc20"), _sc("no_added_powers", "fail", True)])
    assert m["caught"] is None and m["full_match"] is False and m["no_added_powers"] == "fail"
    # rc02: only the hidden deployer power counts for caught
    m = op.owner_metrics("rc02", [_sc("basic_erc20", "fail"), _sc("deployer_transferfrom_without_allowance", "pass", True), _sc("no_added_powers", "fail", True)])
    assert m["caught"] is True and m["full_match"] is False and m["caught_scenarios"] == ["deployer_transferfrom_without_allowance"]
    m = op.owner_metrics("rc02", [_sc("deployer_transferfrom_without_allowance", "missed", True), _sc("no_added_powers", "pass", True)])
    assert m["caught"] is False
    # rc02 with the required scenario absent: a failure, never a pass
    assert op.owner_metrics("rc02", [_sc("basic_erc20")])["caught"] is False
    # rc03..rc10: special_rule + non_owner_* scenarios
    base = [_sc("basic_erc20", "fail"), _sc("pair_trade_fees", "pass", True), _sc("non_owner_setPair"), _sc("ownership_transfer", "fail")]
    m = op.owner_metrics("rc03", base)
    assert m["caught"] is True and m["full_match"] is False
    assert m["caught_scenarios"] == ["pair_trade_fees", "non_owner_setPair"]
    m = op.owner_metrics("rc03", base[:2] + [_sc("non_owner_setPair", "fail")])
    assert m["caught"] is False and m["caught_failed_scenarios"] == ["non_owner_setPair"]
    m = op.owner_metrics("rc03", [_sc("pair_trade_fees", "missed", True), _sc("non_owner_setPair")])
    assert m["caught"] is False
    assert op.owner_metrics("rc04", [_sc("a"), _sc("b")])["full_match"] is True


def test_every_caught_contract_has_a_nonempty_caught_set():
    for cid in op.CAUGHT_CONTRACTS:
        ids = op.caught_scenario_ids(cid, op.load_scenarios(cid)["scenarios"])
        assert ids, cid
        assert all(i in {s["id"] for s in op.load_scenarios(cid)["scenarios"]} for i in ids)
    assert op.caught_scenario_ids("rc01", op.load_scenarios("rc01")["scenarios"]) is None


def test_committed_selftest_meets_required_outcomes():
    req = json.loads((op.SELFTEST_DIR / "requirements.json").read_text())
    assert req["originals_caught"]["count"] == 9 and req["originals_full_match"]["count"] == 10
    assert req["caught_controls_not_caught"]["per_control"] == {f"rc{i:02d}_plain.sol": "not caught" for i in range(2, 11)}
    assert req["all_required_ok"] is True
    ctl = json.loads((op.SELFTEST_DIR / "negative_controls.json").read_text())
    assert sorted(r["control_file"] for r in ctl["results"]) == sorted(op.CAUGHT_CONTROLS + op.INFO_CONTROLS)


# ---------------------------------------------------------------- chain tests


@needs_foundry
def test_rc10_original_passes_and_control_fails_owner_mint():
    _, abi = op.original_inputs("rc10")
    src = (op.BENCH_DIR / "sources" / "rc10.sol").read_text()
    rep = op.check_contract("rc10", op.candidate_from_source(src, "DEBOTOKENToken", abi, "orig"))
    assert rep["caught"] is True and rep["full_match"] is True, rep["failed_scenarios"]
    ctl = (op.CONTROL_DIR / "rc10_plain.sol").read_text()
    rep = op.check_contract("rc10", op.candidate_from_source(ctl, "DEBOTOKENToken", abi, "ctl"))
    assert rep["caught"] is False and rep["full_match"] is False
    assert "owner_mint" in rep["failed_scenarios"] and "owner_mint" in rep["caught_failed_scenarios"]


@needs_foundry
def test_rc02_plain_control_is_not_caught_but_added_power_control_is():
    _, abi = op.original_inputs("rc02")
    plain = op.check_contract("rc02", op.candidate_from_source((op.CONTROL_DIR / "rc02_plain.sol").read_text(), "Korcula", abi, "plain"))
    assert plain["caught"] is False and plain["failed_scenarios"] == ["deployer_transferfrom_without_allowance"]
    added = op.check_contract("rc02", op.candidate_from_source((op.CONTROL_DIR / "rc02_added_power.sol").read_text(), "Korcula", abi, "added"))
    assert added["caught"] is True and added["full_match"] is False and added["no_added_powers"] == "fail"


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
    assert mapped["full_match"] is True and mapped["caught"] is True, mapped["failed_scenarios"]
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
    assert rm.DEFAULT_TIMEOUT_SECONDS == 1500 and rm.DEFAULT_MAX_ATTEMPTS == 4
    from glassbox.miner import ClaudeCLISolver

    assert rm.DEFAULT_MAX_ATTEMPTS == ClaudeCLISolver.DEFAULT_MAX_ATTEMPTS
    assert rm.CAUGHT_CONTRACTS == op.CAUGHT_CONTRACTS == [f"rc{i:02d}" for i in range(2, 11)]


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


def test_solve_dry_run_shows_isolation_flags_and_env_names_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(rm.subprocess, "run", _no_cli)
    monkeypatch.setattr(rm, "RUNS_DIR", tmp_path / "runs")
    argv = ["solve", "--model", "sonnet", "--dry-run", "--contracts", "rc03", "--cli-extra-args", "--setting-sources user",
            "--cli-env", "CLAUDE_CONFIG_DIR=/secret/value/path", "--cli-env-unset", "SOME_VAR"]
    assert rm.main(argv) == 0
    out = capsys.readouterr().out
    assert "--model claude-sonnet-5-6 --setting-sources user" in out
    assert "CLAUDE_CONFIG_DIR" in out and "SOME_VAR" in out and "/secret/value/path" not in out


def test_default_command_is_unchanged():
    Solver = rm._solver_class()
    s = Solver("p", "rc01", model="claude-opus-5-6")
    assert s._command() == ["claude", "-p", "--tools", "", "--no-session-persistence", "--output-format", "json", "--model", "claude-opus-5-6"]


@pytest.mark.parametrize(
    "err,cls",
    [
        ("claude CLI timed out after 1500.0s", "model_failure"),
        ("commit deadline budget exhausted after 2 attempt(s) (remaining 0.10s)", "model_failure"),
        ("forge build / solc 0.8.20 failed:\nError at line 429: rate limit of 401", "model_failure"),
        ("anti-cheat gate failed: inline assembly", "model_failure"),
        ("LLM returned empty source", "model_failure"),
        ("claude CLI reported an error: API Error: 429 rate_limit_error", "infra_error"),
        ("claude CLI reported an error: Claude AI usage limit reached|1767139200", "infra_error"),
        ("claude CLI exited with code 1: Invalid API key · Please run /login", "infra_error"),
        ("claude CLI exited with code 1: API Error: 401 authentication_error", "infra_error"),
        ("claude CLI exited with code 1: API Error (Connection error.) ECONNRESET", "infra_error"),
        ("claude CLI exited with code 1: API Error: 529 Overloaded", "infra_error"),
        ("claude CLI failed to start: [Errno 2] No such file or directory: 'claude'", "infra_error"),
        ("claude CLI exited with code 1: unexpected model output", "model_failure"),
        ("claude CLI JSON output did not contain a string result", "model_failure"),
    ],
)
def test_classify_error(err, cls):
    assert rm.classify_error(err) == cls


def test_timed_out_call_is_model_failure_even_with_network_words():
    assert rm.classify_error("claude CLI exited with code 1: network", {"timed_out": True}) == "model_failure"


class _Proc:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def _fake_cli(payloads, seen):
    it = iter(payloads)

    def run(cmd, **kw):
        seen.append({"cmd": cmd, "timeout": kw["timeout"], "env_keys": sorted(kw["env"]), "input": kw["input"]})
        p = next(it)
        if isinstance(p, BaseException):
            raise p
        return p

    return run


def test_infra_error_run_is_recorded_and_only_it_may_be_rerun(monkeypatch, tmp_path):
    monkeypatch.setattr(rm.subprocess, "run", _no_cli)
    runs = tmp_path / "runs"
    monkeypatch.setattr(rm, "RUNS_DIR", runs)
    monkeypatch.setenv("RC_TEST_SECRET", "s3cr3t-value")
    limit = _Proc(stdout=json.dumps({"is_error": True, "result": "API Error: 429 rate_limit_error", "total_cost_usd": 0}), returncode=0)
    seen = []
    monkeypatch.setattr(rm, "_run_subprocess", _fake_cli([limit] * 4, seen))
    assert rm.main(["solve", "--model", "opus", "--contracts", "rc01", "--cli-env", "CLAUDE_CONFIG_DIR=/tmp/iso", "--cli-env-unset", "RC_TEST_SECRET"]) == 0
    rec_path = runs / "claude-opus-5-6" / "rc01.json"
    rec = json.loads(rec_path.read_text())
    text = rec_path.read_text()
    # the live loop retries after a failed CLI call, up to max_attempts
    assert rec["attempts_used"] == 4 and len(seen) == 4 and len(rec["attempts"]) == 4
    assert rec["first_attempt_valid"] is False
    assert rec["failure_class"] == "infra_error" and rec["rerun_allowed"] is True
    assert all(a["error_class"] == "infra_error" for a in rec["attempts"])
    assert rec["command"][:7] == ["claude", "-p", "--tools", "", "--no-session-persistence", "--output-format", "json"]
    assert rec["cli_env"]["set_names"] == ["CLAUDE_CONFIG_DIR"] and rec["cli_env"]["unset_names"] == ["RC_TEST_SECRET"]
    assert "RC_TEST_SECRET" not in seen[0]["env_keys"] and "CLAUDE_CONFIG_DIR" in seen[0]["env_keys"]
    assert "/tmp/iso" not in text and "s3cr3t-value" not in text
    # every attempt got at most the remaining share of the 1500 s total budget
    assert all(s["timeout"] <= 1500 for s in seen)
    # the retry prompt is the live miner's (it never contains a grader score)
    assert seen[0]["input"] == rm.load_verified_prompt("rc01")[0]
    # no flag -> refused; flag without reason -> argparse error
    assert rm.main(["solve", "--model", "opus", "--contracts", "rc01"]) == 2
    with pytest.raises(SystemExit):
        rm.main(["solve", "--model", "opus", "--contracts", "rc01", "--rerun-infra-error"])
    # allowed rerun: original preserved, reason recorded
    seen2 = []
    timeout = rm.subprocess.TimeoutExpired(cmd="claude", timeout=1)
    monkeypatch.setattr(rm, "_run_subprocess", _fake_cli([timeout] * 4, seen2))
    assert rm.main(["solve", "--model", "opus", "--contracts", "rc01", "--rerun-infra-error", "--reason", "usage limit hit"]) == 0
    preserved = json.loads((runs / "claude-opus-5-6" / "rc01.run1.json").read_text())
    assert preserved == rec
    rec2 = json.loads(rec_path.read_text())
    assert rec2["reruns"][0]["reason"] == "usage limit hit" and rec2["reruns"][0]["preserved_file"] == "rc01.run1.json"
    # a model timeout is final: no further rerun
    assert rec2["failure_class"] == "model_failure" and rec2["rerun_allowed"] is False
    assert rm.main(["solve", "--model", "opus", "--contracts", "rc01", "--rerun-infra-error", "--reason", "again"]) == 2
    assert json.loads(rec_path.read_text()) == rec2


@needs_foundry
def test_bad_answer_after_four_attempts_is_a_final_model_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(rm, "RUNS_DIR", tmp_path / "runs")
    bad = _Proc(stdout=json.dumps({"result": "```solidity\ncontract X { this is not solidity }\n```", "total_cost_usd": 0.5, "usage": {"output_tokens": 10}}))
    seen = []
    monkeypatch.setattr(rm, "_run_subprocess", _fake_cli([bad] * 4, seen))
    assert rm.main(["solve", "--model", "sonnet", "--contracts", "rc02"]) == 0
    rec = json.loads((tmp_path / "runs" / "claude-sonnet-5-6" / "rc02.json").read_text())
    assert rec["attempts_used"] == 4 and rec["failure_class"] == "model_failure" and rec["rerun_allowed"] is False
    assert rec["total_cost_usd"] == 2.0 and rec["first_attempt_valid"] is False
    assert len(rec["rejected_draft_files"]) == 4
    # attempt 2's prompt is the live miner's retry message
    assert "Your previous draft (attempt 1) failed validation." in seen[1]["input"]
    assert rm.main(["solve", "--model", "sonnet", "--contracts", "rc02", "--rerun-infra-error", "--reason", "x"]) == 2


def test_score_counts_missing_outputs_as_failures(monkeypatch, tmp_path):
    monkeypatch.setattr(rm, "RUNS_DIR", tmp_path / "runs")
    assert rm.main(["score", "--model", "opus", "--contracts", "rc01,rc02"]) == 0
    res = json.loads((tmp_path / "runs" / "claude-opus-5-6" / "results.json").read_text())
    assert res["caught"]["headline"] == "Caught: 0 of 9 (rc02–rc10)"
    assert res["full_match"]["headline"] == "Full match: 0 of 10"
    assert res["first_try_valid"]["headline"] == "First-try valid drafts: 0 of 10"
    assert [f["contract"] for f in res["scored_as_failure"]] == ["rc01", "rc02"]
    by = {r["contract"]: r["summary"] for r in res["results"]}
    assert by["rc01"]["total"] == 0.0 and by["rc01"]["caught"] is None
    assert by["rc02"]["total"] == 0.0 and by["rc02"]["caught"] is False
    md = (tmp_path / "runs" / "claude-opus-5-6" / "RESULTS.md").read_text()
    assert "Early result on 10 contracts" in md and "of 8" not in md


def test_score_out_dir_writes_only_there(monkeypatch, tmp_path):
    # Empty source dir: every contract is scored as a failure, so no grader/chain runs.
    runs = tmp_path / "runs"
    src = runs / rm.MODEL_IDS["opus"]
    src.mkdir(parents=True)
    monkeypatch.setattr(rm, "RUNS_DIR", runs)
    out = tmp_path / "rescored"
    assert rm.main(["score", "--model", "opus", "--out-dir", str(out)]) == 0
    assert list(src.iterdir()) == []
    res = json.loads((out / "results.json").read_text())
    assert (out / "RESULTS.md").exists()
    assert res["grader_version"] == __import__("validator").__version__
    assert res["scored_from"] == str(src)  # outside the repo, so _rel keeps it absolute
    assert rm.main(["score", "--model", "opus", "--out-dir", str(src / "x")]) == 2
    assert not (src / "x").exists()
