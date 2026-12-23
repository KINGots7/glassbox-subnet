"""End-to-end grading of a single candidate source file."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import abi_matcher, anti_cheat, compiler, differential_replay, readability, scoring
from .state_snapshot import RuntimeTask, load_runtime_task

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
ORIGINAL_SOURCE = PROJECT_ROOT / "contracts" / "original" / "MysteryToken.sol"
RUNTIME_TASK_PATH = ARTIFACTS_DIR / "MysteryToken.runtime_task.json"


@dataclass
class OriginalArtifact:
    creation_bytecode: str
    deployed_bytecode: str
    abi: list
    selectors: dict[str, str] = field(default_factory=dict)
    runtime_task: RuntimeTask | None = None

    @property
    def is_runtime(self) -> bool:
        return self.runtime_task is not None


@dataclass
class GradeResult:
    fixture: str
    breakdown: scoring.ScoreBreakdown
    anti_cheat: anti_cheat.AntiCheatResult
    compile: compiler.CompileResult
    abi_details: dict
    readability_details: dict
    replay: differential_replay.ReplayResult | None = None


def load_or_export_original(force_recompile: bool = False) -> OriginalArtifact:
    """Load original raw bytecode/ABI from artifacts/, compiling if missing."""
    creation_path = ARTIFACTS_DIR / "MysteryToken.creation.hex"
    deployed_path = ARTIFACTS_DIR / "MysteryToken.deployed.hex"
    abi_path = ARTIFACTS_DIR / "MysteryToken.abi.json"

    if not force_recompile and creation_path.exists() and abi_path.exists():
        creation = creation_path.read_text(encoding="utf-8").strip()
        deployed = deployed_path.read_text(encoding="utf-8").strip() if deployed_path.exists() else ""
        abi = json.loads(abi_path.read_text(encoding="utf-8"))
        return OriginalArtifact(
            creation_bytecode=creation,
            deployed_bytecode=deployed,
            abi=abi,
            selectors=abi_matcher.selectors_from_abi(abi),
        )

    source = ORIGINAL_SOURCE.read_text(encoding="utf-8")
    result = compiler.compile_source(source, file_stem="MysteryToken")
    if not result.ok:
        raise RuntimeError(f"failed to compile original MysteryToken: {result.error}")

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    creation_path.write_text("0x" + result.creation_bytecode + "\n", encoding="utf-8")
    deployed_path.write_text("0x" + result.deployed_bytecode + "\n", encoding="utf-8")
    abi_path.write_text(json.dumps(result.abi, indent=2) + "\n", encoding="utf-8")
    return OriginalArtifact(
        creation_bytecode="0x" + result.creation_bytecode,
        deployed_bytecode="0x" + result.deployed_bytecode,
        abi=result.abi,
        selectors=abi_matcher.selectors_from_abi(result.abi),
    )


def original_from_runtime_task(task: RuntimeTask) -> OriginalArtifact:
    """Build an OriginalArtifact whose original is a runtime+storage snapshot."""
    return OriginalArtifact(
        creation_bytecode="",
        deployed_bytecode=task.runtime_bytecode,
        abi=task.abi,
        selectors=abi_matcher.selectors_from_abi(task.abi),
        runtime_task=task,
    )


def load_runtime_original(path: str | Path | None = None) -> OriginalArtifact:
    """Load the MysteryToken (or given) runtime task JSON as an original."""
    task = load_runtime_task(path or RUNTIME_TASK_PATH)
    return original_from_runtime_task(task)


def grade_source(
    fixture_name: str,
    source: str,
    original: OriginalArtifact,
    *,
    run_replay: bool = True,
    runtime_task: RuntimeTask | None = None,
) -> GradeResult:
    anti = anti_cheat.scan_source(source)
    comp = compiler.compile_source(source, file_stem=fixture_name)
    read = readability.readability_score(source)

    if comp.ok:
        cand_selectors = abi_matcher.selectors_from_abi(comp.abi)
        abi_details = abi_matcher.f1_score(original.selectors, cand_selectors)
    else:
        cand_selectors = {}
        abi_details = abi_matcher.f1_score(original.selectors, cand_selectors)
    abi_f1 = abi_details["f1"]

    replay_result = None
    behaviour_raw = 0.0
    revert_base = 0.0
    backdoor_ok = False
    backdoor_checks: dict = {}
    original_has_backdoor = True
    error = ""

    if anti.passed and comp.ok:
        if run_replay:
            try:
                active_runtime = runtime_task or original.runtime_task
                if active_runtime is not None:
                    replay_result = differential_replay.run_replay(
                        candidate_creation_hex=comp.creation_bytecode,
                        original_runtime_task=active_runtime,
                    )
                else:
                    replay_result = differential_replay.run_replay(
                        original.creation_bytecode, comp.creation_bytecode
                    )
                behaviour_raw = replay_result.raw_score
                revert_base = replay_result.revert_baseline
                backdoor_ok = replay_result.backdoor_ok
                backdoor_checks = replay_result.backdoor_checks
                original_has_backdoor = replay_result.original_backdoor_ok
            except Exception as exc:  # pragma: no cover - defensive
                error = f"replay error: {exc}"
                behaviour_raw = 0.0
                revert_base = 0.0
                backdoor_ok = False
        else:
            error = "replay skipped"
    elif not anti.passed:
        error = "anti-cheat gate failed"
    elif not comp.ok:
        error = "compile gate failed"

    breakdown = scoring.compute_score(
        anti_cheat_ok=anti.passed,
        compiled_ok=comp.ok,
        behaviour_raw=behaviour_raw,
        revert_baseline=revert_base,
        abi_f1=abi_f1,
        readability_raw=read["score"],
        backdoor_ok=backdoor_ok,
        original_has_backdoor=original_has_backdoor,
        fixture=fixture_name,
        violations=anti.violations,
        backdoor_checks=backdoor_checks,
        error=error,
    )

    return GradeResult(
        fixture=fixture_name,
        breakdown=breakdown,
        anti_cheat=anti,
        compile=comp,
        abi_details=abi_details,
        readability_details=read,
        replay=replay_result,
    )
