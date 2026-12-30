#!/usr/bin/env python3
"""For each selected contract, run the grader's own sequence (default seed) on
the ORIGINAL only and count how many transaction steps succeed vs revert.

This shows how much of the real token the unchanged sequence actually
exercises (e.g. if a transfer lock makes every transfer revert, the test is
weak). Read-only analysis; no AI model, no grader change.

Usage: python scripts/real_contracts/probe_paths.py benchmarks/real_contracts_v1/contracts.json OUT.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from validator.differential_replay import Anvil, deploy_raw, execute_scenario  # noqa: E402
from validator.sequence_generator import DEFAULT_SEQUENCE_SEED, generate_sequence  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    items = json.loads(Path(sys.argv[1]).read_text())["contracts"]
    out = []
    for item in items:
        creation = (ROOT / item["task_file"]).read_text().strip()
        abi = json.loads((ROOT / item["abi_file"]).read_text())
        scenario = generate_sequence(abi, DEFAULT_SEQUENCE_SEED, item["grader_metadata"])
        with Anvil() as chain:
            addr = deploy_raw(chain, chain.accounts[0], creation)
            res = execute_scenario(chain, addr, scenario)
        tx = [s for s in scenario if s["kind"] == "tx"]
        ok = [s["id"] for s in tx if res[s["id"]].ok]
        rev = [s["id"] for s in tx if not res[s["id"]].ok]
        row = {"id": item["id"], "steps": len(scenario), "tx_steps": len(tx), "tx_ok": len(ok), "tx_reverted": len(rev), "reverted_ids": rev, "groups": sorted({s["group"] for s in scenario})}
        out.append(row)
        print(f"{item['id']} {item['contract_name']}: steps={row['steps']} tx ok={row['tx_ok']} reverted={row['tx_reverted']}", flush=True)
    Path(sys.argv[2]).write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
