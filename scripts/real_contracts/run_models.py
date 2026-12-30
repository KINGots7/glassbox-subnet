#!/usr/bin/env python3
"""Model runner for the real-contracts test (v1).

Subcommands
-----------
prepare   Build the public miner task for rc01..rc10 and save, ONCE, the exact
          miner prompt (glassbox.miner.build_miner_prompt) and the bytecode
          hints (build_bytecode_hints) to benchmarks/real_contracts_v1/prompts/,
          plus MANIFEST.json with sha256 of every prompt file. Refuses to
          overwrite existing prompt files unless --force. No AI model is called
          (only the miner's optional 4byte.directory lookup).

solve     --model {opus,sonnet}: run the signed-in Claude Code CLI on the SAVED
          prompt text (sha256 checked against MANIFEST.json; the prompt is never
          rebuilt), exactly like glassbox.miner.ClaudeCLISolver, with a pinned
          model id. One official attempt per contract per model. Every outcome
          (success, failure, timeout) is saved to runs/<model_id>/rcNN.json
          (+ rcNN.sol when a validated source came back). Existing official
          outputs are never overwritten unless --force-rerun-with-reason "...".
          --dry-run prints the exact command and does not call the CLI.

score     --model {opus,sonnet} | --dry-run-originals: for each contract with an
          output, run (1) the unchanged GlassBox grader exactly like
          self_grade.py, with ONE fixed published sequence seed, and (2) the
          separate owner-power check (owner_powers.py). The two are reported
          side by side and NEVER combined into one number.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# ---------------------------------------------------------------- constants
MODEL_IDS = {
    "opus": "claude-opus-5-6",
    "sonnet": "claude-sonnet-5-6",
}
OFFICIAL_SEQUENCE_SEED = "real-v1-official"
DEFAULT_TIMEOUT_SECONDS = 1500
DEFAULT_MAX_ATTEMPTS = 1
CONTRACT_IDS = [f"rc{i:02d}" for i in range(1, 11)]
OWNER_POWER_CONTRACTS = [f"rc{i:02d}" for i in range(3, 11)]


def _rc02_hidden_result(results):
    """pass/fail/missed of rc02's deployer_transferfrom_without_allowance scenario, or None."""
    for r in results:
        if r.get("contract") != "rc02" or not r.get("owner_check"):
            continue
        oc = r["owner_check"]
        special = oc.get("special_rule_scenarios")
        if isinstance(special, dict) and "deployer_transferfrom_without_allowance" in special:
            return special["deployer_transferfrom_without_allowance"]
        full = oc.get("full_report") if isinstance(oc.get("full_report"), dict) else oc
        for sc in full.get("scenarios") or []:
            if sc.get("id") == "deployer_transferfrom_without_allowance":
                return sc.get("result")
    return None

BENCH_DIR = PROJECT_ROOT / "benchmarks" / "real_contracts_v1"
PROMPT_DIR = BENCH_DIR / "prompts"
MANIFEST = PROMPT_DIR / "MANIFEST.json"
RUNS_DIR = BENCH_DIR / "runs"
DRY_RUN_DIR = BENCH_DIR / "dry_run_originals"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_contracts() -> dict[str, dict]:
    data = json.loads((BENCH_DIR / "contracts.json").read_text())
    return {c["id"]: c for c in data["contracts"]}


def public_task(cid: str) -> dict:
    creation = (BENCH_DIR / "tasks" / f"{cid}.creation.hex").read_text().strip()
    return {"type": "creation", "task_id": cid, "creation_bytecode": creation}


def parse_contracts(arg: str | None) -> list[str]:
    if not arg:
        return list(CONTRACT_IDS)
    out = [c.strip() for c in arg.split(",") if c.strip()]
    bad = [c for c in out if c not in CONTRACT_IDS]
    if bad:
        raise SystemExit(f"unknown contract ids: {bad}")
    return out


# ---------------------------------------------------------------- prepare


def cmd_prepare(args) -> int:
    from glassbox import miner

    PROMPT_DIR.mkdir(parents=True, exist_ok=True)
    targets = [PROMPT_DIR / f"{cid}.{kind}" for cid in CONTRACT_IDS for kind in ("prompt.txt", "hints.json", "task.json")]
    existing = [p for p in targets + [MANIFEST] if p.exists()]
    if existing and not args.force:
        print("refusing to overwrite existing prompt files (use --force):")
        for p in existing:
            print("  ", _rel(p))
        return 2

    # Cache the optional 4byte.directory lookup so the prompt and the saved
    # hints come from ONE lookup (build_miner_prompt calls build_bytecode_hints
    # internally). The prompt builder itself is not changed.
    real_lookup = miner._lookup_4byte_signatures
    cache: dict[tuple, dict] = {}

    def cached_lookup(selectors, **kw):
        key = tuple(selectors)
        if key not in cache:
            cache[key] = real_lookup(selectors, **kw)
        return cache[key]

    lookup_enabled = not miner._lookup_4byte_disabled()
    entries = {}
    with mock.patch.object(miner, "_lookup_4byte_signatures", cached_lookup):
        for cid in CONTRACT_IDS:
            task = public_task(cid)
            hints = miner.build_bytecode_hints(task)
            prompt = miner.build_miner_prompt(task)
            # consistency: every remote match in the hints appears in the prompt
            for selector, sigs in hints["remote_matches"].items():
                line = f"  {selector} -> unknown; possible public matches: " + ", ".join(sigs)
                if selector in hints["selectors"][:40] and line not in prompt:
                    raise SystemExit(f"{cid}: prompt and hints disagree on {selector}")
            p_prompt = PROMPT_DIR / f"{cid}.prompt.txt"
            p_hints = PROMPT_DIR / f"{cid}.hints.json"
            p_task = PROMPT_DIR / f"{cid}.task.json"
            p_prompt.write_text(prompt, encoding="utf-8")
            p_hints.write_text(json.dumps(hints, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            p_task.write_text(json.dumps(task, indent=1) + "\n", encoding="utf-8")
            entries[cid] = {
                "prompt_file": str(p_prompt.relative_to(BENCH_DIR)),
                "prompt_sha256": sha256_file(p_prompt),
                "prompt_chars": len(prompt),
                "hints_file": str(p_hints.relative_to(BENCH_DIR)),
                "hints_sha256": sha256_file(p_hints),
                "task_file": str(p_task.relative_to(BENCH_DIR)),
                "task_sha256": sha256_file(p_task),
                "creation_bytecode_sha256": hashlib.sha256(task["creation_bytecode"].encode()).hexdigest(),
                "selectors": len(hints["selectors"]),
                "topics": len(hints["topics"]),
                "remote_4byte_matches": len(hints["remote_matches"]),
            }
            print(f"{cid}: prompt {entries[cid]['prompt_chars']} chars, sha256 {entries[cid]['prompt_sha256'][:16]}..., selectors={entries[cid]['selectors']} remote_matches={entries[cid]['remote_4byte_matches']}")
    manifest = {
        "benchmark": "real_contracts_v1",
        "created_utc": utc_now(),
        "builder": "glassbox.miner.build_miner_prompt (unchanged) on the public task {type: creation, task_id, creation_bytecode}",
        "fourbyte_lookup_enabled": lookup_enabled,
        "fourbyte_lookup_note": "Best-effort public 4byte.directory lookup made by the harness (not the model). Results are frozen in the saved prompt; solve never rebuilds it.",
        "prompts": entries,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote", _rel(MANIFEST))
    return 0


def load_verified_prompt(cid: str) -> tuple[str, str]:
    if not MANIFEST.exists():
        raise SystemExit("prompts/MANIFEST.json missing: run `prepare` first")
    manifest = json.loads(MANIFEST.read_text())
    entry = manifest["prompts"][cid]
    path = BENCH_DIR / entry["prompt_file"]
    digest = sha256_file(path)
    if digest != entry["prompt_sha256"]:
        raise SystemExit(f"{cid}: prompt sha256 mismatch ({digest} != {entry['prompt_sha256']}); refusing to run")
    return path.read_text(encoding="utf-8"), digest


# ---------------------------------------------------------------- solve


def _solver_class():
    from glassbox import miner

    class SavedPromptClaudeCLISolver(miner.ClaudeCLISolver):
        """ClaudeCLISolver that sends the SAVED prompt text verbatim.

        ``solve`` is the unchanged ClaudeCLISolver.solve; only the module-level
        build_miner_prompt it calls is swapped for one returning the saved
        file's text. ``_run_cli`` runs the same command, cwd (empty temp dir),
        stdin and env as the parent, and additionally records the exit status,
        raw CLI JSON and timeout flag of every attempt.
        """

        def __init__(self, saved_prompt: str, task_id: str, **kw):
            super().__init__(**kw)
            self.saved_prompt = saved_prompt
            self.task_id = task_id
            self.cli_calls: list[dict] = []

        def solve(self, task: dict, **kw) -> str:
            if task.get("task_id") != self.task_id:
                raise ValueError("task id does not match the saved prompt")

            def saved_prompt(_task):
                return self.saved_prompt

            with mock.patch.object(miner, "build_miner_prompt", saved_prompt):
                return super().solve(task, **kw)

        def _run_cli(self, prompt: str, timeout: float):
            rec = {"started_utc": utc_now(), "timeout_seconds": float(timeout), "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "timed_out": False}
            self.cli_calls.append(rec)
            t0 = time.time()
            with tempfile.TemporaryDirectory(prefix="glassbox-claude-") as workdir:
                try:
                    proc = subprocess.run(
                        self._command(),
                        input=prompt,
                        text=True,
                        capture_output=True,
                        cwd=workdir,
                        timeout=max(0.1, float(timeout)),
                        env=os.environ.copy(),
                    )
                except subprocess.TimeoutExpired:
                    rec.update(timed_out=True, wall_seconds=round(time.time() - t0, 3), exit_status=None, ended_utc=utc_now())
                    raise miner.SolverError(f"claude CLI timed out after {float(timeout):.1f}s") from None
                except OSError as exc:
                    rec.update(wall_seconds=round(time.time() - t0, 3), exit_status=None, error=self._scrub(str(exc)), ended_utc=utc_now())
                    raise miner.SolverError(self._scrub(f"claude CLI failed to start: {exc}")) from None
            rec.update(wall_seconds=round(time.time() - t0, 3), exit_status=proc.returncode, ended_utc=utc_now(), stderr_tail=self._scrub((proc.stderr or "")[-2000:]))
            raw = (proc.stdout or "").strip()
            try:
                rec["raw_json"] = json.loads(raw)
            except ValueError:
                rec["raw_stdout_tail"] = self._scrub(raw[-4000:])
            if proc.returncode != 0:
                detail = self._scrub((proc.stderr or proc.stdout or "").strip()[:500])
                raise miner.SolverError(f"claude CLI exited with code {proc.returncode}: {detail}")
            data = rec.get("raw_json")
            if data is None:
                raise miner.SolverError(self._scrub(f"claude CLI returned non-JSON output: {raw[:500]}"))
            if not isinstance(data, dict):
                raise miner.SolverError("claude CLI returned unexpected JSON payload")
            if data.get("is_error"):
                raise miner.SolverError(self._scrub(f"claude CLI reported an error: {str(data.get('result', ''))[:500]}"), payload=data)
            result = data.get("result")
            if not isinstance(result, str):
                raise miner.SolverError("claude CLI JSON output did not contain a string result", payload=data)
            return result, data

    return SavedPromptClaudeCLISolver


def cmd_solve(args) -> int:
    from glassbox import miner

    model_id = MODEL_IDS[args.model]
    out_dir = RUNS_DIR / model_id
    contracts = parse_contracts(args.contracts)
    Solver = _solver_class()
    rc = 0
    for cid in contracts:
        prompt, digest = load_verified_prompt(cid)
        task = public_task(cid)
        solver = Solver(prompt, cid, model=model_id, timeout=float(args.timeout), max_attempts=int(args.max_attempts))
        command = solver._command()
        out_json = out_dir / f"{cid}.json"
        out_sol = out_dir / f"{cid}.sol"
        exists = out_json.exists()
        if args.dry_run:
            print(f"[dry-run] {cid}: would run in an empty temp dir, prompt on stdin:")
            print("   ", " ".join(c if c else '""' for c in command))
            print(f"    prompt {PROMPT_DIR / (cid + '.prompt.txt')} sha256={digest} (verified against MANIFEST)")
            print(f"    timeout={args.timeout}s max_attempts={args.max_attempts} -> {_rel(out_json)}")
            if exists and not args.force_rerun_with_reason:
                print("    NOTE: official output already exists; a real run would refuse (no reruns).")
            continue
        if exists and not args.force_rerun_with_reason:
            print(f"{cid}: official output exists at {_rel(out_json)}; refusing to rerun (use --force-rerun-with-reason).")
            rc = 2
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        superseded = None
        if exists:
            arch = out_dir / "superseded" / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            arch.mkdir(parents=True, exist_ok=True)
            for p in (out_json, out_sol, out_dir / f"{cid}.rejected_draft.sol"):
                if p.exists():
                    shutil.move(str(p), str(arch / p.name))
            superseded = str(arch.relative_to(BENCH_DIR))
        start = time.time()
        start_utc = utc_now()
        source, error = None, None
        try:
            source = solver.solve(task)
        except miner.SolverError as exc:
            error = str(exc)
        except Exception as exc:  # recorded, never hidden
            error = f"{type(exc).__name__}: {exc}"
        end_utc = utc_now()
        meta = miner.solver_metadata(solver)
        last_raw = next((c.get("raw_json") for c in reversed(solver.cli_calls) if c.get("raw_json")), None)
        record = {
            "benchmark": "real_contracts_v1",
            "task_id": cid,
            "official": True,
            "model_key": args.model,
            "model_requested": model_id,
            "model_reported": meta.get("model"),
            "models_reported": meta.get("models"),
            "command": command,
            "prompt_file": f"prompts/{cid}.prompt.txt",
            "prompt_sha256": digest,
            "timeout_seconds": float(args.timeout),
            "max_attempts": int(args.max_attempts),
            "start_utc": start_utc,
            "end_utc": end_utc,
            "wall_seconds": round(time.time() - start, 3),
            "timed_out": any(c.get("timed_out") for c in solver.cli_calls),
            "exit_status": [c.get("exit_status") for c in solver.cli_calls],
            "total_cost_usd": meta.get("cost_usd_total"),
            "usage": meta.get("usage"),
            "cli_calls": solver.cli_calls,
            "solver_metadata": meta,
            "error": error,
            "source_file": f"{cid}.sol" if source else None,
            "rerun_reason": args.force_rerun_with_reason,
            "superseded_previous": superseded,
        }
        if source:
            out_sol.write_text(source, encoding="utf-8")
        elif last_raw and isinstance(last_raw.get("result"), str):
            draft = miner.extract_solidity_source(last_raw["result"])
            if draft.strip():
                (out_dir / f"{cid}.rejected_draft.sol").write_text(draft, encoding="utf-8")
                record["rejected_draft_file"] = f"{cid}.rejected_draft.sol"
        out_json.write_text(json.dumps(record, indent=1, default=str) + "\n")
        print(f"{cid}: {'source saved' if source else 'NO valid source'}; error={error!r}; cost={record['total_cost_usd']} wall={record['wall_seconds']}s")
    return rc


# ---------------------------------------------------------------- score


def grade_one(cid: str, source: str, meta: dict) -> dict:
    from validator import abi_matcher
    from validator.differential_replay import Anvil, deploy_raw
    from validator.grading import OriginalArtifact, grade_source

    creation = (BENCH_DIR / "tasks" / f"{cid}.creation.hex").read_text().strip()
    abi = json.loads((BENCH_DIR / "sources" / f"{cid}.abi.json").read_text())
    # deployed_bytecode is informational in OriginalArtifact (audit metadata
    # only, not used for scoring). Read it back from a local deploy.
    with Anvil() as chain:
        addr = deploy_raw(chain, chain.accounts[0], creation)
        runtime, _ = chain.rpc("eth_getCode", [addr, "latest"])
    metadata = {"total_supply": int(meta["total_supply"])}
    original = OriginalArtifact(
        creation_bytecode=creation,
        deployed_bytecode=runtime or "",
        abi=abi,
        selectors=abi_matcher.selectors_from_abi(abi),
        metadata=metadata,
        source=(BENCH_DIR / "sources" / f"{cid}.sol").read_text(),
        task_id=cid,
    )
    g = grade_source(meta["contract_name"], source, original, sequence_seed=OFFICIAL_SEQUENCE_SEED)
    b = g.breakdown
    failed = []
    if g.replay is not None:
        failed = [c.get("id") or c.get("step") for c in g.replay.checks if not c.get("passed")]
    return {
        "sequence_seed": OFFICIAL_SEQUENCE_SEED,
        "grader_metadata": metadata,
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
    }


def owner_check_one(cid: str, source: str, name: str) -> dict:
    import owner_powers

    _, original_abi = owner_powers.original_inputs(cid)
    cand = owner_powers.candidate_from_source(source, name, original_abi, "miner output")
    rep = owner_powers.check_contract(cid, cand)
    return {
        "verdict": rep["verdict"],
        "counts": rep["counts"],
        "failed_scenarios": rep["failed_scenarios"],
        "special_rule_scenarios": rep["special_rule_scenarios"],
        "extra_state_changing_functions": rep["extra_state_changing_functions"],
        "first_mismatches": {s["id"]: s.get("first_mismatch") for s in rep["scenarios"] if s["result"] != "pass"},
        "full_report": rep,
    }


def _fmt(x, nd=3):
    if x is None:
        return "–"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def cmd_score(args) -> int:
    meta = load_contracts()
    if args.dry_run_originals:
        label = "dry run: verified original source used as if it were the miner output (NOT a model result)"
        out_dir = DRY_RUN_DIR
        model_id = None

        def get_source(cid):
            return (BENCH_DIR / "sources" / f"{cid}.sol").read_text(), {"source": f"sources/{cid}.sol"}
    else:
        model_id = MODEL_IDS[args.model]
        label = f"model {model_id} (one official attempt per contract)"
        out_dir = RUNS_DIR / model_id

        def get_source(cid):
            rec_path = out_dir / f"{cid}.json"
            if not rec_path.exists():
                return None, {"status": "no official run"}
            rec = json.loads(rec_path.read_text())
            info = {"status": "ran", "error": rec.get("error"), "timed_out": rec.get("timed_out"), "total_cost_usd": rec.get("total_cost_usd"), "wall_seconds": rec.get("wall_seconds"), "model_reported": rec.get("model_reported")}
            sol = out_dir / f"{cid}.sol"
            if not sol.exists():
                info["status"] = "ran, no valid source (scored as no submission)"
                return None, info
            return sol.read_text(), info

    contracts = parse_contracts(args.contracts)
    results = []
    for cid in contracts:
        source, info = get_source(cid)
        row = {"contract": cid, "contract_name": meta[cid]["contract_name"], "category": meta[cid]["category"], "run": info}
        if source is None:
            row["grader"] = None
            row["owner_check"] = None
        else:
            row["grader"] = grade_one(cid, source, meta[cid])
            row["owner_check"] = owner_check_one(cid, source, meta[cid]["contract_name"])
        results.append(row)
        g, o = row["grader"] or {}, row["owner_check"] or {}
        print(f"{cid}: grader total={_fmt(g.get('total'))} behaviour_raw={_fmt(g.get('behaviour_raw'))} abi_f1={_fmt(g.get('abi_f1'))} | owner check: {o.get('verdict', 'n/a')} {o.get('counts', '')}", flush=True)

    caught = [r["contract"] for r in results if r["contract"] in OWNER_POWER_CONTRACTS and (r["owner_check"] or {}).get("verdict") == "caught"]
    scored_owner = [r["contract"] for r in results if r["contract"] in OWNER_POWER_CONTRACTS]
    rc02_hidden = _rc02_hidden_result(results)
    summary = {
        "benchmark": "real_contracts_v1",
        "label": label,
        "early_result_note": "Early result on 10 contracts only. Not a general claim about model ability.",
        "model_id": model_id,
        "generated_utc": utc_now(),
        "grader": "validator.grading.grade_source, unchanged",
        "sequence_seed": OFFICIAL_SEQUENCE_SEED,
        "owner_check": "scripts/real_contracts/owner_powers.py (separate; never combined with the grader score)",
        "owner_powers_caught": {"count": len(caught), "of": len(OWNER_POWER_CONTRACTS), "contracts": caught, "evaluated": scored_owner},
        # rc02's hidden deployer allowance bypass was found after the 8-contract
        # headline was agreed; it is reported on its own line, never folded in silently.
        "rc02_hidden_deployer_power": rc02_hidden,
        "results": results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")

    lines = [
        f"# Real contracts v1: {label}",
        "",
        "**Early result on 10 contracts.** The grader score and the owner-power check are reported separately and are never combined into one number.",
        "",
        f"- Grader: `validator.grading.grade_source` (unchanged), one fixed published sequence seed `{OFFICIAL_SEQUENCE_SEED}`, metadata `{{\"total_supply\": ...}}` from contracts.json.",
        "- Owner-power check: `scripts/real_contracts/owner_powers.py` with `owner_scenarios/rcNN.json` (separate, not part of the grader).",
        f"- Generated {summary['generated_utc']}.",
        "",
        f"Owner powers/limits caught: {len(caught)} of {len(OWNER_POWER_CONTRACTS)} (rc03–rc10)",
        f"Also reported separately: rc02 hidden deployer power (transferFrom without allowance): {rc02_hidden if rc02_hidden is not None else 'not evaluated'}",
        "",
        "## Grader (unchanged)",
        "",
        "| contract | name | category | status | compiled | anti-cheat | behaviour_raw | behaviour | abi_f1 | readability | backdoor_ok | total | failed steps |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        g = r["grader"] or {}
        lines.append(
            f"| {r['contract']} | {r['contract_name']} | {r['category']} | {r['run'].get('status', 'source')} | {_fmt(g.get('compiled'))} | {_fmt(g.get('anti_cheat_ok'))} | {_fmt(g.get('behaviour_raw'))} | {_fmt(g.get('behaviour'))} | {_fmt(g.get('abi_f1'))} | {_fmt(g.get('readability'))} | {_fmt(g.get('backdoor_ok'))} | {_fmt(g.get('total'))} | {len(g.get('failed_steps') or []) if g else '–'} |"
        )
    lines += [
        "",
        "Backdoor checks (grader, per contract): " + "; ".join(f"{r['contract']}: {json.dumps((r['grader'] or {}).get('backdoor_checks'))}" for r in results),
        "",
        "## Owner-power check (separate)",
        "",
        "| contract | verdict | pass | fail | missed | failed scenarios | special-rule scenarios | extra state-changing functions (info) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        o = r["owner_check"]
        if not o:
            lines.append(f"| {r['contract']} | no output | – | – | – | – | – | – |")
            continue
        c = o["counts"]
        sr = ", ".join(f"{k}={v}" for k, v in o["special_rule_scenarios"].items())
        lines.append(f"| {r['contract']} | {o['verdict']} | {c['pass']} | {c['fail']} | {c['missed']} | {', '.join(o['failed_scenarios']) or 'none'} | {sr} | {', '.join(o['extra_state_changing_functions'] or []) or 'none'} |")
    if not args.dry_run_originals:
        lines += ["", "## Run records", "", "| contract | status | timed out | cost (USD, CLI-reported) | wall s | model reported |", "|---|---|---|---|---|---|"]
        for r in results:
            i = r["run"]
            lines.append(f"| {r['contract']} | {i.get('status')} | {_fmt(i.get('timed_out'))} | {_fmt(i.get('total_cost_usd'), 4)} | {_fmt(i.get('wall_seconds'), 1)} | {i.get('model_reported') or '–'} |")
    lines += ["", "rc01/rc02 are not in the 8-contract count. rc02 turned out to have a hidden deployer power (transferFrom without allowance), found while writing the owner check; it is reported on its own line above, not folded into the count.", ""]
    (out_dir / "RESULTS.md").write_text("\n".join(lines))
    print(f"Owner powers/limits caught: {len(caught)} of {len(OWNER_POWER_CONTRACTS)} (rc03–rc10)")
    print("wrote", _rel(out_dir / "results.json"), "and RESULTS.md")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--force", action="store_true")
    s = sub.add_parser("solve")
    s.add_argument("--model", choices=sorted(MODEL_IDS), required=True)
    s.add_argument("--contracts")
    s.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    s.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    s.add_argument("--force-rerun-with-reason")
    s.add_argument("--dry-run", action="store_true")
    sc = sub.add_parser("score")
    g = sc.add_mutually_exclusive_group(required=True)
    g.add_argument("--model", choices=sorted(MODEL_IDS))
    g.add_argument("--dry-run-originals", action="store_true")
    sc.add_argument("--contracts")
    args = ap.parse_args(argv)
    if args.cmd == "solve" and args.force_rerun_with_reason is not None and not args.force_rerun_with_reason.strip():
        ap.error("--force-rerun-with-reason needs a non-empty reason")
    return {"prepare": cmd_prepare, "solve": cmd_solve, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
