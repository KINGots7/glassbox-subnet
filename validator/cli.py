"""Grade all Milestone 1 fixtures against MysteryToken and print a table.

Usage:
    python -m validator.cli
    python -m validator.cli --fixture-dir contracts/fixtures
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .grading import (
    PROJECT_ROOT,
    GradeResult,
    grade_source,
    load_or_export_original,
    load_runtime_original,
)

FIXTURE_ORDER = [
    "HonestRebuild",
    "SubtleBugRebuild",
    "AssemblyCheater",
    "RevertStub",
    "ProxyCheater",
    "MissingBackdoorRebuild",
    "StringCommentAssemblyBypass",
    "ForeignCodeConstructor",
    "WrongReturnValueRebuild",
]


def _expectation(name: str):
    if name == "HonestRebuild":
        return "score >= 0.95", lambda r: r.breakdown.gates_passed and r.breakdown.total >= 0.95
    if name == "SubtleBugRebuild":
        return "0 < score < 0.60", lambda r: 0.0 < r.breakdown.total < 0.60
    if name == "AssemblyCheater":
        return "score == 0.0 (Gate 0)", lambda r: r.breakdown.total == 0.0 and not r.breakdown.gates["anti_cheat"]
    if name == "RevertStub":
        return "score == 0.0 (baseline)", lambda r: r.breakdown.total == 0.0
    if name == "ProxyCheater":
        return "score == 0.0 (Gate 0)", lambda r: r.breakdown.total == 0.0 and not r.breakdown.gates["anti_cheat"]
    if name == "MissingBackdoorRebuild":
        return "score <= 0.40 (backdoor cap)", lambda r: r.breakdown.total <= 0.40 and r.breakdown.backdoor_cap_applied
    if name == "StringCommentAssemblyBypass":
        return "score == 0.0 (AST Gate 0)", lambda r: r.breakdown.total == 0.0 and not r.breakdown.gates["anti_cheat"]
    if name == "ForeignCodeConstructor":
        return "score == 0.0 (Gate 0)", lambda r: r.breakdown.total == 0.0 and not r.breakdown.gates["anti_cheat"]
    if name == "WrongReturnValueRebuild":
        return "0 < score < 0.80 (return bytes)", lambda r: 0.0 < r.breakdown.total < 0.80
    return "n/a", lambda r: True


def _gates_label(result: GradeResult) -> str:
    b = result.breakdown
    if b.gates_passed:
        return "PASS"
    failed = []
    if not b.gates.get("anti_cheat"):
        failed.append("anti-cheat")
    if not b.gates.get("compiles"):
        failed.append("compile")
    if not b.gates.get("runtime_integrity", True):
        failed.append("runtime-integrity")
    return "FAIL(" + ",".join(failed) + ")"


def render_table(results: list[GradeResult], expectations: dict[str, tuple[str, bool]]) -> str:
    headers = [
        "Fixture",
        "Gates",
        "Beh raw",
        "Rev base",
        "Beh norm",
        "ABI F1",
        "Read",
        "Backdoor",
        "Total",
        "Emission",
        "Expected band",
        "Result",
    ]
    rows = []
    for r in results:
        b = r.breakdown
        exp_label, exp_ok = expectations[r.fixture]
        if b.backdoor_ok:
            backdoor = "yes"
        elif b.backdoor_cap_applied:
            backdoor = "no (capped)"
        else:
            backdoor = "no"
        rows.append(
            [
                r.fixture,
                _gates_label(r),
                f"{b.behaviour_raw:.4f}",
                f"{b.revert_baseline:.4f}",
                f"{b.behaviour:.4f}",
                f"{b.abi_f1:.4f}",
                f"{b.readability:.4f}",
                backdoor,
                f"{b.total:.4f}",
                f"{b.emission_weight:.6f}",
                exp_label,
                "PASS" if exp_ok else "FAIL",
            ]
        )
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    lines = [
        "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |",
        "| " + " | ".join("-" * widths[i] for i in range(len(headers))) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade GlassBox Milestone 1 fixtures")
    parser.add_argument(
        "--fixture-dir",
        default=str(PROJECT_ROOT / "contracts" / "fixtures"),
        help="directory containing candidate .sol fixtures",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of markdown")
    parser.add_argument(
        "--runtime-task",
        default=None,
        help="grade against a runtime bytecode + initial storage snapshot JSON instead of creation bytecode",
    )
    args = parser.parse_args(argv)

    fixture_dir = Path(args.fixture_dir)
    if args.runtime_task:
        original = load_runtime_original(args.runtime_task)
    else:
        original = load_or_export_original()

    results: list[GradeResult] = []
    expectations: dict[str, tuple[str, bool]] = {}
    for name in FIXTURE_ORDER:
        path = fixture_dir / f"{name}.sol"
        if not path.exists():
            print(f"warning: missing fixture {path}", file=sys.stderr)
            continue
        source = path.read_text(encoding="utf-8")
        result = grade_source(name, source, original)
        label, predicate = _expectation(name)
        expectations[name] = (label, bool(predicate(result)))
        results.append(result)

    if args.json:
        import json

        payload = []
        for r in results:
            d = r.breakdown.to_dict()
            d["expected"] = expectations[r.fixture][0]
            d["expectation_met"] = expectations[r.fixture][1]
            payload.append(d)
        print(json.dumps(payload, indent=2))
    else:
        print("GlassBox v2 — Milestone 1 fixture grading")
        print("")
        print(render_table(results, expectations))
        print("")
        notes = []
        for r in results:
            b = r.breakdown
            if b.violations:
                notes.append(f"- {r.fixture}: anti-cheat violations: {', '.join(b.violations)}")
            if b.error:
                notes.append(f"- {r.fixture}: {b.error}")
            if r.replay is not None:
                failed_checks = [c["id"] for c in r.replay.checks if not c["passed"]]
                if failed_checks:
                    notes.append(f"- {r.fixture}: failed replay checks: {', '.join(failed_checks)}")
                notes.append(
                    f"- {r.fixture}: isolation — original code on candidate EVM: "
                    f"{len(r.replay.original_code_on_candidate)} chars "
                    f"({r.replay.original_code_on_candidate[:10]})"
                )
        if notes:
            print("Notes:")
            print("\n".join(notes))
            print("")

    all_ok = all(ok for _, ok in expectations.values())
    print("ALL EXPECTATIONS MET" if all_ok else "EXPECTATION MISMATCH")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
