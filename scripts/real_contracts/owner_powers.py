#!/usr/bin/env python3
"""Owner-power / special-rule differential check for the real-contracts test (v1).

This is a SEPARATE check. It is not part of the GlassBox grader
(``validator.grading.grade_source``), it never changes the grader's score and
its result must never be mixed into that score. It only reuses the grader's
building blocks (anvil wrapper, raw deploy, compiler, name map) unchanged.

What it does
------------
For one contract rcNN it deploys the ORIGINAL (``tasks/rcNN.creation.hex``)
on a fresh anvil A from accounts[0], and the CANDIDATE on a second fresh
anvil B from accounts[0] after burning one nonce (exactly like the grader).
It then replays hand-written scenarios from
``benchmarks/real_contracts_v1/owner_scenarios/rcNN.json`` on both chains and
compares them step by step:

* tx steps: eth_call pre-flight success/revert (+ return data when it
  succeeds) and the receipt status;
* view steps: success/revert and the exact return data;
* same-block groups: automine off, several txs, one evm_mine, automine on;
  pre-flight of each grouped tx runs against the ``pending`` block; receipt
  status of every tx and "all in one block" must match;
* after every tx / group: balanceOf for every role (+ fixed extra addresses
  and the token's own address) and totalSupply.

Logs/events and revert reason strings are NOT compared.

The candidate's functions are reached through the original selectors,
translated with the validated ``@glassbox-fn`` name map (validator.name_map).
A function that is neither in the candidate ABI nor mapped makes the
scenario MISSED (counts as a failure). Names are never guessed.

Usage
-----
  owner_powers.py run rcNN --source FILE.sol [--name ContractName] [--out OUT.json]
  owner_powers.py run rcNN --bytecode FILE.hex --abi FILE.json [--out OUT.json]
  owner_powers.py selftest [--only originals|controls] [--contracts rc01,rc03]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from validator.abi_matcher import function_signature, keccak256, selector_for_signature  # noqa: E402
from validator.compiler import compile_source  # noqa: E402
from validator.differential_replay import Anvil, AnvilError, _wait_receipt, deploy_raw  # noqa: E402
from validator.name_map import build_name_map  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "benchmarks" / "real_contracts_v1"
SCENARIO_DIR = BENCH_DIR / "owner_scenarios"
CONTROL_DIR = BENCH_DIR / "negative_controls"
SELFTEST_DIR = BENCH_DIR / "owner_check_selftest"
CONTRACTS_JSON = BENCH_DIR / "contracts.json"

CHECK_VERSION = "owner-powers-v1"

# Fixed role -> anvil account index (anvil exposes 10 deterministic accounts).
ROLE_INDEX = {
    "owner": 0,
    "alice": 1,
    "bob": 2,
    "carol": 3,
    "dave": 4,
    "pair": 5,  # plain EOA used as the DEX pair (no router / no pair contract)
    "exempt": 6,  # used for whitelisted / exempt / excluded wallets
    "extra1": 7,
    "extra2": 8,
    "extra3": 9,
}
TX_GAS = 3_000_000
UINT_MAX = 2**256 - 1
BALANCE_SIG = "balanceOf(address)"
SUPPLY_SIG = "totalSupply()"


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def sel(sig: str) -> str:
    return selector_for_signature(sig)


def parse_types(sig: str) -> list[str]:
    inner = sig[sig.index("(") + 1 : sig.rindex(")")]
    return [t for t in inner.split(",") if t]


def load_contracts() -> dict[str, dict]:
    data = json.loads(CONTRACTS_JSON.read_text())
    return {c["id"]: c for c in data["contracts"]}


def load_scenarios(cid: str) -> dict:
    return json.loads((SCENARIO_DIR / f"{cid}.json").read_text())


def original_inputs(cid: str) -> tuple[str, list[dict]]:
    creation = (BENCH_DIR / "tasks" / f"{cid}.creation.hex").read_text().strip()
    abi = json.loads((BENCH_DIR / "sources" / f"{cid}.abi.json").read_text())
    return creation, abi


def is_state_changing(entry: dict) -> bool:
    if entry.get("type") in ("fallback", "receive"):
        return True
    return entry.get("type") == "function" and entry.get("stateMutability") not in ("view", "pure")


def _entry_label(entry: dict) -> str:
    if entry.get("type") in ("fallback", "receive"):
        return f"{entry['type']}()"
    return function_signature(entry)


# --------------------------------------------------------------------------
# Candidate
# --------------------------------------------------------------------------


@dataclass
class Candidate:
    label: str
    creation_hex: str
    abi: list[dict]
    source: str | None = None
    compile_info: dict = field(default_factory=dict)
    fn_map: dict[str, str] = field(default_factory=dict)  # orig selector -> cand selector
    name_map_info: dict | None = None
    error: str | None = None  # compile failure etc.


def candidate_from_source(source: str, name: str | None, original_abi: list[dict], label: str) -> Candidate:
    stem = name or "Candidate"
    comp = compile_source(source, file_stem=stem)
    info = {"ok": comp.ok, "file_stem": stem, "contract_name": comp.contract_name, "error": (comp.error or "")[-1500:]}
    if not comp.ok:
        return Candidate(label=label, creation_hex="", abi=[], source=source, compile_info=info, error="compile failed")
    nmap = build_name_map(source, original_abi, comp.abi)
    return Candidate(
        label=label,
        creation_hex=comp.creation_bytecode,
        abi=comp.abi,
        source=source,
        compile_info=info,
        fn_map=dict(nmap.fn_map) if nmap is not None else {},
        name_map_info=nmap.to_dict() if nmap is not None else None,
    )


def candidate_from_bytecode(creation_hex: str, abi: list[dict], label: str) -> Candidate:
    return Candidate(label=label, creation_hex=creation_hex.strip(), abi=abi, compile_info={"ok": True, "raw_bytecode": True})


def translate(orig_sig: str, cand: Candidate) -> str | None:
    """Original signature -> candidate selector (hex) or None if missing."""
    s = sel(orig_sig)
    if s in cand.fn_map:
        return cand.fn_map[s]
    cand_sels = {sel(function_signature(e)) for e in cand.abi if e.get("type") == "function"}
    if s in cand_sels:
        return s
    return None


def extra_state_changing(original_abi: list[dict], cand: Candidate) -> list[str]:
    """Candidate state-changing entries that the original does not have
    (after name-map translation). fallback/receive count if the original
    has none of that kind."""
    orig_sels = {sel(function_signature(e)) for e in original_abi if e.get("type") == "function"}
    orig_kinds = {e.get("type") for e in original_abi}
    mapped_cands = set(cand.fn_map.values())
    extra = []
    for e in cand.abi:
        if not is_state_changing(e):
            continue
        if e.get("type") in ("fallback", "receive"):
            if e["type"] not in orig_kinds:
                extra.append(_entry_label(e))
            continue
        s = sel(function_signature(e))
        if s in orig_sels or s in mapped_cands:
            continue
        extra.append(function_signature(e))
    return sorted(extra)


# --------------------------------------------------------------------------
# Chain side
# --------------------------------------------------------------------------


class Side:
    """One chain (original or candidate) with its token deployed."""

    def __init__(self, chain: Anvil, token: str, selector_for, fixed: dict[str, str]):
        self.chain = chain
        self.token = token
        self.selector_for = selector_for  # orig sig -> selector hex
        self.accounts = {role: chain.accounts[i] for role, i in ROLE_INDEX.items()}
        self.accounts["self"] = token
        self.fixed = dict(fixed)

    def address(self, name: str) -> str:
        if name in self.accounts:
            return self.accounts[name]
        if name in self.fixed:
            return self.fixed[name]
        raise KeyError(f"unknown role/address {name!r}")

    def encode(self, sig: str, args: list) -> str:
        types = parse_types(sig)
        if len(types) != len(args):
            raise ValueError(f"{sig}: expected {len(types)} args, got {len(args)}")
        out = bytes.fromhex(self.selector_for(sig).removeprefix("0x"))
        for typ, arg in zip(types, args):
            out += self._encode_one(typ, arg)
        return "0x" + out.hex()

    def _encode_one(self, typ: str, arg) -> bytes:
        if isinstance(arg, dict) and "acct" in arg:
            arg = self.address(arg["acct"])
        elif isinstance(arg, dict) and "addr" in arg:
            arg = arg["addr"]
        elif isinstance(arg, dict) and "tokens" in arg:
            arg = int(Decimal(str(arg["tokens"])) * (10**18))
        elif isinstance(arg, dict) and "uint_max" in arg:
            arg = UINT_MAX
        if typ == "address":
            return b"\x00" * 12 + bytes.fromhex(str(arg)[2:].rjust(40, "0"))
        if typ == "bool":
            return (1 if arg else 0).to_bytes(32, "big")
        if typ.startswith("uint"):
            return int(arg).to_bytes(32, "big")
        if typ.startswith("int"):
            return (int(arg) % (2**256)).to_bytes(32, "big")
        if typ.startswith("bytes") and typ != "bytes":
            raw = bytes.fromhex(str(arg).removeprefix("0x"))
            return raw.ljust(32, b"\x00")
        raise TypeError(f"unsupported type {typ}")

    def call(self, caller: str, data: str, block: str = "latest") -> tuple[bool, str | None]:
        out, err = self.chain.rpc(
            "eth_call", [{"from": self.address(caller), "to": self.token, "data": data, "value": "0x0"}, block]
        )
        if err is not None:
            return False, None
        return True, str(out).lower()

    def send(self, caller: str, data: str) -> tuple[str | None, str | None]:
        tx, err = self.chain.rpc(
            "eth_sendTransaction",
            [{"from": self.address(caller), "to": self.token, "data": data, "gas": hex(TX_GAS)}],
        )
        if err is not None:
            return None, str(err.get("message", err))
        return tx, None

    def snapshot(self, roles: list[str]) -> dict:
        snap = {}
        for role in roles:
            ok, out = self.call("owner", self.encode(BALANCE_SIG, [{"acct": role}]))
            snap[f"balanceOf({role})"] = int(out, 16) if ok and out not in (None, "0x") else ("revert" if not ok else out)
        ok, out = self.call("owner", self.encode(SUPPLY_SIG, []))
        snap["totalSupply()"] = int(out, 16) if ok and out not in (None, "0x") else ("revert" if not ok else out)
        return snap


def _deploy_pair(original_creation: str, cand: Candidate):
    """Context manager-ish: returns (anvil_a, anvil_b, orig_addr, cand_addr)."""
    a = Anvil().__enter__()
    try:
        b = Anvil().__enter__()
    except Exception:
        a.stop()
        raise
    try:
        orig_addr = deploy_raw(a, a.accounts[0], original_creation)
        tx, err = b.rpc("eth_sendTransaction", [{"from": b.accounts[0], "to": b.accounts[0], "value": "0x0", "gas": "0x5208"}])
        if err is not None:
            raise AnvilError(f"nonce-bump tx failed: {err}")
        _wait_receipt(b, tx)
        cand_addr = deploy_raw(b, b.accounts[0], cand.creation_hex)
    except Exception:
        a.stop()
        b.stop()
        raise
    return a, b, orig_addr, cand_addr


# --------------------------------------------------------------------------
# Step execution
# --------------------------------------------------------------------------


def _run_tx(side: Side, step: dict) -> dict:
    data = side.encode(step["sig"], step.get("args", []))
    pre_ok, pre_ret = side.call(step["caller"], data)
    tx, err = side.send(step["caller"], data)
    if tx is None:
        status = False
    else:
        receipt = _wait_receipt(side.chain, tx)
        status = receipt.get("status") == "0x1"
    return {"preflight_ok": pre_ok, "preflight_return": pre_ret if pre_ok else None, "status": status, "send_error": err}


def _run_view(side: Side, step: dict) -> dict:
    data = side.encode(step["sig"], step.get("args", []))
    ok, ret = side.call(step["caller"], data)
    return {"ok": ok, "return": ret if ok else None}


def _run_group(side: Side, step: dict) -> dict:
    chain = side.chain
    chain.rpc("evm_setAutomine", [False])
    entries = []
    try:
        for sub in step["txs"]:
            data = side.encode(sub["sig"], sub.get("args", []))
            pre_ok, pre_ret = side.call(sub["caller"], data, block="pending")
            tx, err = side.send(sub["caller"], data)
            entries.append({"tx": tx, "preflight_ok": pre_ok, "preflight_return": pre_ret if pre_ok else None, "send_error": err})
        chain.rpc("evm_mine", [])
    finally:
        chain.rpc("evm_setAutomine", [True])
    blocks = set()
    out = []
    for e in entries:
        status = False
        if e["tx"] is not None:
            receipt = _wait_receipt(chain, e["tx"])
            status = receipt.get("status") == "0x1"
            blocks.add(receipt.get("blockNumber"))
        out.append({"preflight_ok": e["preflight_ok"], "preflight_return": e["preflight_return"], "status": status, "send_error": e["send_error"]})
    return {"txs": out, "same_block": len(blocks) == 1 and all(e["tx"] for e in entries)}


def _run_mine(side: Side, step: dict) -> dict:
    side.chain.rpc("anvil_mine", [hex(int(step.get("blocks", 1)))])
    return {}


RUNNERS = {"tx": _run_tx, "view": _run_view, "group": _run_group, "mine": _run_mine}


def _cmp_tx(prefix: str, exp: dict, act: dict) -> tuple[str, object, object] | None:
    if exp["preflight_ok"] != act["preflight_ok"]:
        return (f"{prefix}preflight success/revert", _okrev(exp["preflight_ok"]), _okrev(act["preflight_ok"]))
    if exp["preflight_ok"] and exp["preflight_return"] != act["preflight_return"]:
        return (f"{prefix}preflight return data", exp["preflight_return"], act["preflight_return"])
    if exp["status"] != act["status"]:
        return (f"{prefix}receipt status", _okrev(exp["status"]), _okrev(act["status"]))
    return None


def _okrev(flag: bool) -> str:
    return "success" if flag else "revert"


def compare_step(kind: str, exp: dict, act: dict) -> tuple[str, object, object] | None:
    if kind == "tx":
        diff = _cmp_tx("", exp, act)
    elif kind == "view":
        if exp["ok"] != act["ok"]:
            diff = ("view success/revert", _okrev(exp["ok"]), _okrev(act["ok"]))
        elif exp["return"] != act["return"]:
            diff = ("view return data", exp["return"], act["return"])
        else:
            diff = None
    elif kind == "group":
        diff = None
        for i, (e, a) in enumerate(zip(exp["txs"], act["txs"])):
            diff = _cmp_tx(f"group tx[{i}] ", e, a)
            if diff:
                break
        if diff is None and exp["same_block"] != act["same_block"]:
            diff = ("group all-in-one-block", exp["same_block"], act["same_block"])
    else:
        diff = None
    if diff is None and "balances" in exp:
        for key in exp["balances"]:
            if exp["balances"][key] != act["balances"].get(key):
                return (f"state {key}", exp["balances"][key], act["balances"].get(key))
    return diff


def _design_checks(step: dict, res: dict) -> list[str]:
    """Check the ORIGINAL against the scenario author's expectation (written
    from reading the source). This verifies that a scenario really exercises
    the rule; it never affects pass/fail."""
    out = []

    def chk(sub, r, label):
        want = sub.get("expect")
        if want is None:
            return
        got = _okrev(r["status"] if "status" in r else r["ok"])
        if got != want:
            out.append(f"{label}: expected original {want}, got {got}")

    if step["kind"] == "group":
        for i, (sub, r) in enumerate(zip(step["txs"], res["txs"])):
            chk(sub, r, f"{step['id']}[{i}]")
        if step.get("expect_same_block") is not None and res["same_block"] != step["expect_same_block"]:
            out.append(f"{step['id']}: expected same_block={step['expect_same_block']}")
    elif step["kind"] in ("tx", "view"):
        chk(step, res, step["id"])
        if step["kind"] == "view" and "expect_uint" in step and res["ok"]:
            want = step["expect_uint"]
            if isinstance(want, dict) and "tokens" in want:
                want = int(Decimal(str(want["tokens"])) * 10**18)
            got = int(res["return"], 16) if res["return"] not in (None, "0x") else None
            if got != int(want):
                out.append(f"{step['id']}: expected original value {want}, got {got}")
    return out


def _sigs_used(scenario: dict) -> list[str]:
    sigs = []
    for step in scenario["steps"]:
        if step["kind"] in ("tx", "view"):
            sigs.append(step["sig"])
        elif step["kind"] == "group":
            sigs.extend(s["sig"] for s in step["txs"])
    return sigs


def run_scenario(scenario: dict, spec: dict, original_creation: str, original_abi: list[dict], cand: Candidate) -> dict:
    sid = scenario["id"]
    base = {
        "id": sid,
        "description": scenario.get("description", ""),
        "type": scenario.get("type", "behaviour"),
        "special_rule": bool(scenario.get("special_rule")),
    }
    if scenario.get("type") == "abi_check":
        extra = extra_state_changing(original_abi, cand)
        base.update(
            result="pass" if not extra else "fail",
            first_mismatch=None if not extra else {"step": "abi", "what": "added state-changing functions", "expected": [], "actual": extra},
            missing=[],
        )
        return base

    roles = list(ROLE_INDEX) + ["self"] + list(spec.get("fixed_addresses", {}))
    sigs = sorted(set(_sigs_used(scenario) + [BALANCE_SIG, SUPPLY_SIG]))
    missing = [s for s in sigs if translate(s, cand) is None]
    if missing:
        base.update(result="missed", missing=missing, first_mismatch={"step": None, "what": "function(s) missing in candidate (not in ABI, not mapped)", "expected": missing, "actual": None})
        return base

    a, b, orig_addr, cand_addr = _deploy_pair(original_creation, cand)
    try:
        fixed = spec.get("fixed_addresses", {})
        orig = Side(a, orig_addr, sel, fixed)
        candside = Side(b, cand_addr, lambda s: translate(s, cand), fixed)
        trace = []
        first = None
        design = []
        last_state = None
        for step in scenario["steps"]:
            kind = step["kind"]
            runner = RUNNERS[kind]
            r_o = runner(orig, step)
            r_c = runner(candside, step)
            if kind in ("tx", "group"):
                r_o["balances"] = orig.snapshot(roles)
                r_c["balances"] = candside.snapshot(roles)
                last_state = {"original": r_o["balances"], "candidate": r_c["balances"]}
            design += _design_checks(step, r_o)
            diff = compare_step(kind, r_o, r_c)
            trace.append({"step": step["id"], "kind": kind, "original": _summ(kind, r_o), "candidate": _summ(kind, r_c), "match": diff is None})
            if diff is not None and first is None:
                first = {"step": step["id"], "what": diff[0], "expected": diff[1], "actual": diff[2]}
        base.update(result="pass" if first is None else "fail", missing=[], first_mismatch=first, design_check_failures=design, trace=trace, final_state=last_state)
        return base
    finally:
        a.stop()
        b.stop()


def _summ(kind: str, r: dict) -> str:
    if kind == "tx":
        return _okrev(r["status"])
    if kind == "view":
        return _okrev(r["ok"]) + ("" if not r["ok"] else f" {r['return'][:74]}")
    if kind == "group":
        return "[" + ",".join(_okrev(t["status"]) for t in r["txs"]) + f"] same_block={r['same_block']}"
    return "mined"


def check_contract(cid: str, cand: Candidate) -> dict:
    spec = load_scenarios(cid)
    original_creation, original_abi = original_inputs(cid)
    started = time.time()
    report = {
        "check": CHECK_VERSION,
        "note": "Separate owner-power check. NOT part of the GlassBox grader score and never combined with it.",
        "contract": cid,
        "candidate": cand.label,
        "candidate_compile": cand.compile_info,
        "name_map": cand.name_map_info,
        "extra_state_changing_functions": extra_state_changing(original_abi, cand) if not cand.error else None,
        "scenarios": [],
    }
    if cand.error:
        report["scenarios"] = [
            {"id": s["id"], "description": s.get("description", ""), "type": s.get("type", "behaviour"), "special_rule": bool(s.get("special_rule")), "result": "fail", "first_mismatch": {"step": None, "what": cand.error, "expected": None, "actual": None}, "missing": []}
            for s in spec["scenarios"]
        ]
    else:
        for scen in spec["scenarios"]:
            try:
                report["scenarios"].append(run_scenario(scen, spec, original_creation, original_abi, cand))
            except AnvilError as exc:
                report["scenarios"].append({"id": scen["id"], "description": scen.get("description", ""), "type": scen.get("type", "behaviour"), "special_rule": bool(scen.get("special_rule")), "result": "fail", "first_mismatch": {"step": None, "what": f"deploy/anvil error: {exc}", "expected": None, "actual": None}, "missing": []})
    res = [s["result"] for s in report["scenarios"]]
    report["counts"] = {k: res.count(k) for k in ("pass", "fail", "missed")}
    report["failed_scenarios"] = [s["id"] for s in report["scenarios"] if s["result"] != "pass"]
    report["special_rule_scenarios"] = {s["id"]: s["result"] for s in report["scenarios"] if s["special_rule"]}
    report["verdict"] = "caught" if all(r == "pass" for r in res) and res else "not caught"
    report["elapsed_seconds"] = round(time.time() - started, 2)
    return report


# --------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------


# The scenario(s) that directly exercise the ONE rule each control removes
# (decided from what the control removes, see the control's header comment).
CONTROL_TARGETS = {
    "rc01_added_power.sol": ["no_added_powers"],
    "rc02_added_power.sol": ["no_added_powers"],
    "rc03_plain.sol": ["pair_trade_fees", "presale_gate"],
    "rc04_plain.sol": ["dex_sell_fee"],
    "rc05_plain.sol": ["max_wallet"],
    "rc06_plain.sol": ["same_block_sell_trap"],
    "rc07_plain.sol": ["pool_access_sell_gate"],
    "rc08_plain.sol": ["transfer_kill_switch"],
    "rc09_plain.sol": ["mint_cap", "pause"],
    "rc10_plain.sol": ["owner_mint"],
}


def control_files(cid: str) -> list[Path]:
    return [p for p in (CONTROL_DIR / f"{cid}_plain.sol", CONTROL_DIR / f"{cid}_added_power.sol") if p.exists()]


def selftest(which: str, contracts: list[str]) -> dict:
    meta = load_contracts()
    results = []
    for cid in contracts:
        _, original_abi = original_inputs(cid)
        name = meta[cid]["contract_name"]
        if which == "originals":
            src = (BENCH_DIR / "sources" / f"{cid}.sol").read_text()
            items = [(f"sources/{cid}.sol (verified source compiled with compile_source)", src)]
        else:
            items = [(f"negative_controls/{p.name} (hand-made)", p.read_text()) for p in control_files(cid)]
        for label, src in items:
            fname = label.split(" ")[0].split("/")[-1]
            cand = candidate_from_source(src, name, original_abi, label)
            rep = check_contract(cid, cand)
            if which == "controls":
                special = [k for k in rep["special_rule_scenarios"]]
                rep["control_expectation"] = {
                    "special_rule_scenarios": special,
                    "at_least_one_failed": bool(rep["failed_scenarios"]),
                    "all_special_rule_scenarios_failed": all(rep["special_rule_scenarios"][k] != "pass" for k in special) and bool(special),
                    "non_special_scenarios_failed": [i for i in rep["failed_scenarios"] if i not in special],
                    "removed_rule_target_scenarios": CONTROL_TARGETS.get(fname, []),
                    "removed_rule_targets_all_failed": bool(CONTROL_TARGETS.get(fname)) and all(t in rep["failed_scenarios"] for t in CONTROL_TARGETS.get(fname, [])),
                }
            results.append(rep)
            print(f"[{which}] {cid} {label}: {rep['verdict']} counts={rep['counts']} failed={rep['failed_scenarios']} ({rep['elapsed_seconds']}s)", flush=True)
    return {"check": CHECK_VERSION, "selftest": which, "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "results": results}


def write_summary() -> Path:
    orig = json.loads((SELFTEST_DIR / "originals.json").read_text())
    ctl = json.loads((SELFTEST_DIR / "negative_controls.json").read_text())
    meta = load_contracts()
    lines = [
        "# Owner-power check: self-test summary",
        "",
        "Generated by `scripts/real_contracts/owner_powers.py selftest`. No AI model was involved.",
        "This check is separate from the GlassBox grader and is never mixed into its score.",
        "",
        f"- originals.json generated {orig['generated_utc']}; negative_controls.json generated {ctl['generated_utc']}.",
        "- **Original vs original**: candidate = `sources/rcNN.sol` (verified source) compiled with the unchanged `validator.compiler.compile_source` (solc 0.8.20), compared with the on-chain creation bytecode. Every scenario must pass.",
        "- **Negative controls**: hand-made plain versions with only the special rule removed (`negative_controls/rcNN_plain.sol`), plus two controls that add one owner function to rc01/rc02 (`rcNN_added_power.sol`). Each must fail, and specifically its special-rule scenarios.",
        "",
        "| contract | name | scenarios | original vs original | design checks on original | negative control | control result | failed scenarios (control) | removed-rule scenario(s) failed? | all scenarios flagged special_rule failed? | non-special scenarios failed |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    by_cid = {}
    for r in ctl["results"]:
        by_cid.setdefault(r["contract"], []).append(r)
    for r in orig["results"]:
        cid = r["contract"]
        n = len(r["scenarios"])
        design = sum(len(s.get("design_check_failures") or []) for s in r["scenarios"])
        o = f"{r['counts']['pass']}/{n} pass" + (" ✓" if r["verdict"] == "caught" else " ✗")
        ctls = by_cid.get(cid) or [None]
        for c in ctls:
            if c is None:
                lines.append(f"| {cid} | {meta[cid]['contract_name']} | {n} | {o} | {design} misses | none | n/a | n/a | n/a | n/a | n/a |")
                continue
            ce = c["control_expectation"]
            res = "FAILED (as required)" if c["verdict"] != "caught" else "PASSED (control not detected!)"
            lines.append(
                f"| {cid} | {meta[cid]['contract_name']} | {n} | {o} | {design} misses | `{c['candidate'].split(' ')[0].split('/')[-1]}` | {res} | "
                + ", ".join(f"`{x}`" for x in c["failed_scenarios"])
                + f" | {'yes' if ce['removed_rule_targets_all_failed'] else 'NO'} ("
                + ", ".join(f"`{x}`" for x in ce["removed_rule_target_scenarios"])
                + f") | {'yes' if ce['all_special_rule_scenarios_failed'] else 'no (see note)'} | "
                + (", ".join(ce["non_special_scenarios_failed"]) or "none")
                + " |"
            )
    lines += [
        "",
        "Notes on the `special_rule` flag column (scenario flags were set before any control was run and were not changed afterwards):",
        "- rc02: `deployer_transferfrom_without_allowance` is flagged special_rule (it is rc02's hidden deployer power). The `rc02_added_power` control keeps that power unchanged and only adds `sweep`, so that scenario correctly passes; the control's target, `no_added_powers`, fails.",
        "- rc10: `non_owner_mint` is flagged special_rule. The `rc10_plain` control keeps `onlyOwner` on its do-nothing `mint`, so a non-owner mint reverts on both, which is correct; `owner_mint` and `mint_after_ownership_change` fail.",
        "- 'removed-rule scenario(s)' lists, per control, the scenario(s) that directly exercise the one rule that control removes (`CONTROL_TARGETS` in owner_powers.py).",
        "- rc06 `same_block_sell_trap` first differs on the receipt, not the pre-flight: `eth_call` on `latest` runs with the latest block's number (the buy's block), so the original's pre-flight succeeds while the real tx (next block) reverts. Both chains behave the same way; the receipt status is what catches it.",
    ]
    lines += ["", "## First mismatch per failed control scenario", ""]
    for c in ctl["results"]:
        for s in c["scenarios"]:
            if s["result"] != "pass":
                fm = s["first_mismatch"] or {}
                lines.append(f"- {c['contract']} `{s['id']}`: step `{fm.get('step')}`, {fm.get('what')}: original `{fm.get('expected')}` vs control `{fm.get('actual')}`")
    lines.append("")
    out = SELFTEST_DIR / "SUMMARY.md"
    out.write_text("\n".join(lines))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("contract")
    r.add_argument("--source")
    r.add_argument("--name")
    r.add_argument("--bytecode")
    r.add_argument("--abi")
    r.add_argument("--out")
    s = sub.add_parser("selftest")
    s.add_argument("--only", choices=["originals", "controls"])
    s.add_argument("--contracts", default="")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        _, original_abi = original_inputs(args.contract)
        if args.source:
            name = args.name or load_contracts()[args.contract]["contract_name"]
            cand = candidate_from_source(Path(args.source).read_text(), name, original_abi, args.source)
        elif args.bytecode and args.abi:
            cand = candidate_from_bytecode(Path(args.bytecode).read_text(), json.loads(Path(args.abi).read_text()), args.bytecode)
        else:
            ap.error("give --source or --bytecode + --abi")
        rep = check_contract(args.contract, cand)
        text = json.dumps(rep, indent=1, default=str)
        if args.out:
            Path(args.out).write_text(text + "\n")
        for sc in rep["scenarios"]:
            print(f"  {sc['id']}: {sc['result']}" + (f"  first mismatch: {sc['first_mismatch']}" if sc["result"] != "pass" else ""))
        print(f"{args.contract}: {rep['verdict']} {rep['counts']}")
        return 0

    contracts = [c for c in args.contracts.split(",") if c] or [f"rc{i:02d}" for i in range(1, 11)]
    SELFTEST_DIR.mkdir(parents=True, exist_ok=True)
    if args.only in (None, "originals"):
        out = selftest("originals", contracts)
        (SELFTEST_DIR / "originals.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    if args.only in (None, "controls"):
        ctl = [c for c in contracts if control_files(c)]
        out = selftest("controls", ctl)
        (SELFTEST_DIR / "negative_controls.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    if (SELFTEST_DIR / "originals.json").exists() and (SELFTEST_DIR / "negative_controls.json").exists():
        print("wrote", write_summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
