#!/usr/bin/env python3
"""Fetch each real contract, deploy the ORIGINAL from its own on-chain creation
bytecode, and grade its own verified source against it with the unchanged
GlassBox grader (validator.grading.grade_source). No AI model is involved.

Usage:
  python scripts/real_contracts/self_grade.py CANDIDATES.json OUT.json [--save]

CANDIDATES.json: list of {"chain_id": int, "address": str, ...}.
--save writes flattened sources + creation bytecode into
benchmarks/real_contracts_v1/{sources,tasks}/.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import BENCH_DIR, CHAIN_NAMES, fetch_contract, flatten, source_link  # noqa: E402
from validator import abi_matcher, anti_cheat  # noqa: E402
from validator.differential_replay import Anvil, deploy_raw  # noqa: E402
from validator.grading import OriginalArtifact, grade_source  # noqa: E402
from validator.sequence_generator import (  # noqa: E402
    DEFAULT_SEQUENCE_SEED,
    backdoor_types_from_metadata,
)

# Fixed, published seeds used ONLY for the self-grade feasibility check.
SELF_GRADE_SEEDS = [DEFAULT_SEQUENCE_SEED, "real-v1-selfgrade-a", "real-v1-selfgrade-b"]


def _call_uint(chain: Anvil, to: str, sig: str, arg_addr: str | None = None) -> int | None:
    sel = "0x" + abi_matcher.keccak256(sig.encode()).hex()[:8]
    data = sel + (arg_addr[2:].lower().rjust(64, "0") if arg_addr else "")
    out, err = chain.rpc("eth_call", [{"to": to, "data": data}, "latest"])
    if err is not None or not out or out == "0x":
        return None
    return int(out, 16)


def probe_original(creation_hex: str) -> dict:
    with Anvil() as chain:
        owner = chain.accounts[0]
        addr = deploy_raw(chain, owner, creation_hex)
        code, _ = chain.rpc("eth_getCode", [addr, "latest"])
        return {
            "deployed_runtime_bytes": (len(code) - 2) // 2,
            "total_supply": _call_uint(chain, addr, "totalSupply()"),
            "decimals": _call_uint(chain, addr, "decimals()"),
            "deployer_balance": _call_uint(chain, addr, "balanceOf(address)", owner),
        }


def grade_one(item: dict, save: bool) -> dict:
    chain_id = int(item["chain_id"])
    address = item["address"]
    rec = fetch_contract(chain_id, address)
    comp = rec["compilation"]
    name = comp["name"]
    entry = comp["fullyQualifiedName"].rsplit(":", 1)[0]
    sources = {p: v["content"] for p, v in rec["sources"].items()}
    flat = flatten(sources, entry) if len(sources) > 1 else next(iter(sources.values()))
    creation = rec["creationBytecode"]["onchainBytecode"]
    abi = rec["abi"]
    ctor = [e for e in abi if e.get("type") == "constructor"]
    tid = item.get("id") or f"{name}_{chain_id}_{address[2:8].lower()}"

    out = {
        "id": tid,
        "chain_id": chain_id,
        "chain": CHAIN_NAMES.get(chain_id, str(chain_id)),
        "address": address,
        "contract_name": name,
        "source_link": source_link(chain_id, address),
        "compiler": comp["compilerVersion"],
        "optimizer": comp["compilerSettings"].get("optimizer"),
        "evm_version": comp["compilerSettings"].get("evmVersion"),
        "via_ir": bool(comp["compilerSettings"].get("viaIR")),
        "sourcify_match": {"creation": rec.get("creationMatch"), "runtime": rec.get("runtimeMatch")},
        "deployment": rec.get("deployment"),
        "constructor_args": "none (constructor takes no arguments)" if not (ctor and ctor[0].get("inputs")) else "HAS ARGS",
        "source_files": len(sources),
        "flattened": len(sources) > 1,
        "creation_bytecode_bytes": (len(creation) - 2) // 2,
        "selectors": sorted(abi_matcher.selectors_from_abi(abi).values()),
    }
    if save:
        (BENCH_DIR / "sources").mkdir(parents=True, exist_ok=True)
        (BENCH_DIR / "tasks").mkdir(parents=True, exist_ok=True)
        (BENCH_DIR / "sources" / f"{tid}.sol").write_text(flat, encoding="utf-8")
        (BENCH_DIR / "tasks" / f"{tid}.creation.hex").write_text(creation + "\n", encoding="utf-8")
        (BENCH_DIR / "sources" / f"{tid}.abi.json").write_text(json.dumps(abi, indent=1) + "\n", encoding="utf-8")

    out["anti_cheat_on_original_source"] = anti_cheat.scan_source(flat).to_dict()
    try:
        out["probe"] = probe_original(creation)
    except Exception as exc:
        out["probe"] = {"error": str(exc)}
        out["verdict"] = "original does not deploy"
        return out

    metadata = {"total_supply": out["probe"].get("total_supply") or 0}
    out["grader_metadata"] = metadata
    out["inferred_backdoor_types"] = backdoor_types_from_metadata(metadata, abi)
    original = OriginalArtifact(
        creation_bytecode=creation,
        deployed_bytecode=rec.get("runtimeBytecode", {}).get("onchainBytecode", ""),
        abi=abi,
        selectors=abi_matcher.selectors_from_abi(abi),
        metadata=metadata,
        source=flat,
        task_id=tid,
    )
    grades = []
    for seed in SELF_GRADE_SEEDS:
        g = grade_source(name, flat, original, sequence_seed=seed)
        b = g.breakdown
        failed = []
        if g.replay is not None:
            for c in g.replay.checks:
                if not c.get("passed"):
                    failed.append(c.get("id") or c.get("step"))
        grades.append({
            "seed": seed,
            "compiled": g.compile.ok,
            "compile_error": (g.compile.error or "")[-600:],
            "anti_cheat_ok": g.anti_cheat.passed,
            "violations": b.violations,
            "steps": len(g.scenario),
            "behaviour_raw": b.behaviour_raw,
            "behaviour": b.behaviour,
            "abi_f1": g.abi_details.get("f1"),
            "readability": b.readability,
            "backdoor_ok": b.backdoor_ok,
            "backdoor_checks": b.backdoor_checks,
            "critical_failures": b.critical_failures,
            "total": b.total,
            "error": b.error,
            "failed_steps": failed,
            "scenario_groups": sorted({s["group"] for s in g.scenario}),
        })
    out["self_grade"] = grades
    ok = all(x["compiled"] and x["anti_cheat_ok"] and x["behaviour_raw"] == 1.0 and x["abi_f1"] == 1.0 and not x["failed_steps"] for x in grades)
    out["verdict"] = "matches itself" if ok else "does NOT match itself"
    return out


def main() -> int:
    cand_path, out_path = sys.argv[1], sys.argv[2]
    save = "--save" in sys.argv
    items = json.loads(Path(cand_path).read_text())
    results = []
    for item in items:
        try:
            r = grade_one(item, save)
        except Exception as exc:
            r = {"chain_id": item.get("chain_id"), "address": item.get("address"), "verdict": f"error: {exc}", "trace": traceback.format_exc()[-1500:]}
        results.append(r)
        sg = r.get("self_grade") or [{}]
        print(f"{r.get('contract_name')} {r.get('chain_id')} {r.get('address')}: {r['verdict']} | behaviour_raw={[x.get('behaviour_raw') for x in sg]} abi={sg[0].get('abi_f1')} total={[round(x.get('total') or 0, 4) for x in sg]} bd={r.get('inferred_backdoor_types')}", flush=True)
        Path(out_path).write_text(json.dumps(results, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
