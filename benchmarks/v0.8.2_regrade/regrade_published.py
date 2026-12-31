#!/usr/bin/env python3
"""Regrade every published GlassBox answer with a given grader checkout.

Usage:
  python regrade_published.py --repo <checkout> --data <repo with benchmarks/> \
      --out <json> [--live-audit <bundle.json>]... [--only <path suffix>]...

The original is rebuilt as glassbox/validator_node.py:load_task_bundle does,
and each answer is graded with
grade_source(task_id, source, original, sequence_seed=audit sequence_seed).
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import re
import sys
import traceback
from pathlib import Path

TOL = 2e-6


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True, help="grader checkout to import validator from")
    p.add_argument("--data", required=True, help="repo dir whose benchmarks/ to read")
    p.add_argument("--out", required=True, help="output JSON path")
    p.add_argument("--live-audit", action="append", default=[], help="extra audit bundle JSON (repeatable)")
    p.add_argument("--only", action="append", default=[], help="only inputs whose path ends with this suffix (repeatable)")
    return p.parse_args()


def import_grader(repo: Path):
    sys.path.insert(0, str(repo))
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.dont_write_bytecode = True
    import validator  # noqa: E402
    import validator.generator  # noqa: E402
    import validator.grading  # noqa: E402

    vfile = Path(validator.__file__).resolve()
    assert str(vfile).startswith(str(repo) + os.sep), f"validator imported from {vfile}, not under {repo}"
    print(f"validator {getattr(validator, '__version__', '?')} from {vfile}")
    return validator


def norm_hex(v) -> str:
    s = str(v or "").strip().lower()
    return s[2:] if s.startswith("0x") else s


def load_inputs(data: Path, live: list[str], only: list[str]):
    items = []
    for path in sorted((data / "benchmarks").rglob("round_*.json")):
        items.append((str(path.relative_to(data)), path))
    for lp in live:
        p = Path(lp).resolve()
        items.append((str(p), p))
    if only:
        items = [(lbl, p) for lbl, p in items if any(lbl.endswith(s) or str(p).endswith(s) for s in only)]
    return items


def reveal_list(bundle: dict) -> list[dict]:
    r = bundle.get("reveals") or []
    if isinstance(r, dict):
        out = []
        for hk, v in r.items():
            if isinstance(v, dict):
                v = dict(v)
                v.setdefault("hotkey", hk)
                out.append(v)
        return out
    return [x for x in r if isinstance(x, dict)]


def rebuild_original(validator, bundle: dict, audit: dict):
    """Return (original, task_id, info dict)."""
    gen = validator.generator
    grading = validator.grading
    seq = audit.get("sequence_seed")
    info: dict = {"generator_seed": audit.get("generator_seed"), "sequence_seed": seq}
    if audit.get("generator_seed"):
        difficulty = audit.get("difficulty") or bundle.get("difficulty") or "standard"
        info["difficulty"] = difficulty
        kwargs = {"sequence_seed": seq}
        params = inspect.signature(gen.generate_task).parameters
        if "difficulty" in params:
            kwargs["difficulty"] = difficulty
        elif difficulty != "standard":
            info["warning"] = f"generate_task has no difficulty param; requested {difficulty} ignored"
        task = gen.generate_task(audit["generator_seed"], **kwargs)
        original = task.original_artifact()
        task_id = task.task_id
        info["kind"] = "generated"
    else:
        original = grading.load_or_export_original()
        if seq is not None:
            original.sequence_seed = seq
        task_id = getattr(original, "task_id", None) or bundle.get("task_id") or "MysteryToken"
        info["kind"] = "fixture"
    expected_tid = bundle.get("task_id") or audit.get("task_id")
    info["rebuilt_task_id"] = task_id
    info["bundle_task_id"] = expected_tid
    info["task_id_match"] = (task_id == expected_tid) if expected_tid else None
    pub_bc = audit.get("creation_bytecode")
    info["bytecode_match"] = (norm_hex(original.creation_bytecode) == norm_hex(pub_bc)) if pub_bc else None
    return original, task_id, info


_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_CONTRACT_RE = re.compile(r"(?<![\w$])(abstract\s+)?contract\s+([A-Za-z_$][\w$]*)")


def count_deployable_contracts(source: str) -> int:
    src = _COMMENT_RE.sub(" ", source or "")
    src = re.sub(r'"(?:\\.|[^"\\])*"' + r"|'(?:\\.|[^'\\])*'", '""', src)
    return sum(1 for m in _CONTRACT_RE.finditer(src) if not m.group(1))


def grade_answer(validator, task_id, original, seq, reveal, label):
    rec = {
        "label": label,
        "hotkey": reveal.get("hotkey"),
        "published": {
            k: reveal.get(k)
            for k in ("score", "behaviour", "abi_f1", "readability", "backdoor_ok", "critical_invariant_ok")
        },
        "deployable_contracts": count_deployable_contracts(reveal["source"]),
        "new": None,
        "contract_name": None,
        "equal": False,
        "error": None,
    }
    try:
        res = validator.grading.grade_source(task_id, reveal["source"], original, sequence_seed=seq)
        b = res.breakdown
        rec["new"] = {
            "total": b.total,
            "behaviour": b.behaviour,
            "abi_f1": b.abi_f1,
            "readability": b.readability,
            "backdoor_ok": b.backdoor_ok,
            "critical_invariant_ok": b.critical_invariant_ok,
            "breakdown_error": getattr(b, "error", ""),
        }
        comp = getattr(res, "compile", None)
        rec["contract_name"] = getattr(comp, "contract_name", None) if comp is not None else None
        pub = reveal.get("score")
        rec["equal"] = pub is not None and abs(float(b.total) - float(pub)) <= TOL
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=5)}"
    return rec


def main():
    args = parse_args()
    repo = Path(args.repo).resolve()
    data = Path(args.data).resolve()
    validator = import_grader(repo)

    inputs = load_inputs(data, args.live_audit, args.only)
    print(f"{len(inputs)} input bundle(s)")
    records: list[dict] = []
    bundles: list[dict] = []
    for label, path in inputs:
        binfo = {"label": label, "answers": 0, "error": None}
        bundles.append(binfo)
        try:
            bundle = json.loads(path.read_text(encoding="utf-8"))
            audit = bundle.get("audit") or {}
            answers = [r for r in reveal_list(bundle) if "score" in r and r.get("source")]
            binfo["answers"] = len(answers)
            if not answers:
                continue
            original, task_id, info = rebuild_original(validator, bundle, audit)
            binfo.update(info)
        except Exception as exc:  # noqa: BLE001
            binfo["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=5)}"
            print(f"[bundle error] {label}: {type(exc).__name__}: {exc}")
            continue
        flag = "" if info["task_id_match"] is not False and info["bytecode_match"] is not False else "  [MISMATCH]"
        print(f"{label}: {len(answers)} answer(s), task_id_match={info['task_id_match']} "
              f"bytecode_match={info['bytecode_match']}{flag}")
        for reveal in answers:
            rec = grade_answer(validator, task_id, original, audit.get("sequence_seed"), reveal, label)
            rec["task_id_match"] = info["task_id_match"]
            rec["bytecode_match"] = info["bytecode_match"]
            records.append(rec)
            new_total = rec["new"]["total"] if rec["new"] else None
            print(f"  {str(rec['hotkey'])[:12]}… published={rec['published']['score']} new={new_total} "
                  f"equal={rec['equal']}" + (" ERROR" if rec["error"] else ""))

    out = {
        "validator_version": getattr(validator, "__version__", None),
        "validator_file": str(Path(validator.__file__).resolve()),
        "repo": str(repo),
        "data": str(data),
        "bundles": bundles,
        "records": records,
    }
    Path(args.out).write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")

    unequal = [r for r in records if not r["equal"]]
    mism = [b for b in bundles if b.get("task_id_match") is False or b.get("bytecode_match") is False]
    print("\n=== summary ===")
    print(f"answers: {len(records)}  equal: {len(records) - len(unequal)}  unequal: {len(unequal)}  "
          f"errors: {sum(1 for r in records if r['error'])}")
    for r in unequal:
        nt = r["new"]["total"] if r["new"] else None
        print(f"  UNEQUAL {r['label']} {r['hotkey']} published={r['published']['score']} new={nt}"
              + (f" error={r['error'].splitlines()[0]}" if r["error"] else ""))
    print(f"bundles with task-id/bytecode mismatch: {len(mism)}")
    for b in mism:
        print(f"  {b['label']} task_id_match={b.get('task_id_match')} bytecode_match={b.get('bytecode_match')}")
    print(f"bundle load errors: {sum(1 for b in bundles if b.get('error'))}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
