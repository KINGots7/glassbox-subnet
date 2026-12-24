"""End-to-end grading of a single candidate source file."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import abi_matcher, anti_cheat, compiler, differential_replay, name_map as name_map_module, readability, scoring
from .sequence_generator import (
    DEFAULT_SEQUENCE_SEED,
    backdoor_types_from_metadata,
    generate_sequence,
    infer_backdoor_type,
)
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
    metadata: dict = field(default_factory=dict)
    sequence_seed: str = DEFAULT_SEQUENCE_SEED
    source: str = ""
    generator_seed: str | None = None
    task_id: str = "MysteryToken"
    # v0.7.0: difficulty tier the ORIGINAL was compiled with. Grading is the
    # same for both tiers (revert vs non-revert, return data of successful
    # calls, logs, state); only the original's bytecode differs.
    difficulty: str = compiler.DEFAULT_DIFFICULTY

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
    sequence_seed: str = DEFAULT_SEQUENCE_SEED
    scenario: list[dict] = field(default_factory=list)
    backdoor_type: str = "none"
    name_map: dict | None = None


def _mystery_metadata() -> dict:
    return {"backdoor_type": "freeze", "total_supply": 1_000_000 * 10**18}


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
            metadata=_mystery_metadata(),
            source=ORIGINAL_SOURCE.read_text(encoding="utf-8"),
            task_id="MysteryToken",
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
        metadata=_mystery_metadata(),
        source=source,
        task_id="MysteryToken",
    )


def original_from_runtime_task(task: RuntimeTask, *, source: str = "") -> OriginalArtifact:
    """Build an OriginalArtifact whose original is a runtime+storage snapshot."""
    metadata = dict(task.metadata or {})
    if not metadata.get("backdoor_types") and not metadata.get("backdoor_type"):
        inferred = infer_backdoor_type(task.abi)
        if inferred != "none":
            metadata["backdoor_type"] = inferred
    return OriginalArtifact(
        creation_bytecode="",
        deployed_bytecode=task.runtime_bytecode,
        abi=task.abi,
        selectors=abi_matcher.selectors_from_abi(task.abi),
        runtime_task=task,
        metadata=metadata,
        source=source or task.source,
        task_id=task.task_id,
    )


def load_runtime_original(path: str | Path | None = None) -> OriginalArtifact:
    """Load the MysteryToken (or given) runtime task JSON as an original."""
    task = load_runtime_task(path or RUNTIME_TASK_PATH)
    source = ""
    if path is None and task.task_id == "MysteryToken" and ORIGINAL_SOURCE.exists():
        source = ORIGINAL_SOURCE.read_text(encoding="utf-8")
    return original_from_runtime_task(task, source=source)


def task_audit_metadata(original: OriginalArtifact, *, sequence_seed: str | None = None) -> dict:
    """Build the task half of the post-reveal audit bundle.

    Contains the task source, ABI, bytecode, generator seed (if procedural),
    the secret sequence seed and the exact derived replay scenario.
    """
    seed = sequence_seed if sequence_seed is not None else original.sequence_seed
    backdoor_types = backdoor_types_from_metadata(original.metadata, original.abi)
    backdoor_type = str(
        original.metadata.get("backdoor_type")
        or (backdoor_types[0] if backdoor_types else infer_backdoor_type(original.abi))
        or "none"
    )
    scenario = generate_sequence(original.abi, seed, original.metadata)
    meta = {
        "task_id": original.task_id,
        "task_type": "runtime" if original.runtime_task is not None else "creation",
        "source": original.source,
        "abi": original.abi,
        "creation_bytecode": original.creation_bytecode,
        "deployed_bytecode": original.deployed_bytecode,
        "generator_seed": original.generator_seed,
        "sequence_seed": seed,
        "backdoor_type": backdoor_type,
        "backdoor_types": backdoor_types,
        "metadata": dict(original.metadata),
        "scenario": scenario,
        "difficulty": compiler.normalise_difficulty(getattr(original, "difficulty", None)),
        "original_compile_settings": compiler.original_compile_settings(
            getattr(original, "difficulty", None)
        ),
    }
    if original.runtime_task is not None:
        meta.update(
            {
                "runtime_bytecode": original.runtime_task.runtime_bytecode,
                "storage": dict(original.runtime_task.storage),
                "address": original.runtime_task.address,
                "deployer": original.runtime_task.deployer,
            }
        )
    return meta


def grade_source(
    fixture_name: str,
    source: str,
    original: OriginalArtifact,
    *,
    run_replay: bool = True,
    runtime_task: RuntimeTask | None = None,
    sequence_seed: str | None = None,
) -> GradeResult:
    comp = compiler.compile_source(source, file_stem=fixture_name)
    # AST inspection is authoritative; regex checks still run as defence in
    # depth (and when compilation fails and no AST exists).
    anti = anti_cheat.scan_source(source, ast=comp.ast if comp.ok else None)
    read = readability.readability_score(source)

    nmap = None
    if comp.ok:
        cand_selectors = abi_matcher.selectors_from_abi(comp.abi)
        # In-source @glassbox-fn / @glassbox-event annotations map original
        # selectors/topic0 hashes to renamed candidate ABI entries. They live
        # inside the committed source, so the existing commit hash covers the
        # map; with no annotation lines build_name_map returns None and
        # grading is exactly as before.
        nmap = name_map_module.build_name_map(source, original.abi, comp.abi)
        abi_details = abi_matcher.f1_score(
            original.selectors,
            cand_selectors,
            selector_map=(nmap.fn_map if nmap is not None else None),
        )
    else:
        cand_selectors = {}
        abi_details = abi_matcher.f1_score(original.selectors, cand_selectors)
    abi_f1 = abi_details["f1"]

    backdoor_types = backdoor_types_from_metadata(original.metadata, original.abi)
    backdoor_type = str(
        original.metadata.get("backdoor_type")
        or (backdoor_types[0] if backdoor_types else infer_backdoor_type(original.abi))
        or "none"
    )
    active_seed = sequence_seed if sequence_seed is not None else original.sequence_seed
    scenario = generate_sequence(original.abi, active_seed, original.metadata)

    replay_result = None
    behaviour_raw = 0.0
    revert_base = 0.0
    backdoor_ok = False
    backdoor_checks: dict = {}
    original_has_backdoor = bool(backdoor_types)
    runtime_integrity_ok = True
    violations = list(anti.violations)
    error = ""
    critical_invariant_failed = False
    critical_failures: list[str] = []

    if anti.passed and comp.ok:
        if run_replay:
            try:
                active_runtime = runtime_task or original.runtime_task
                common = dict(
                    scenario=scenario,
                    backdoor_type=backdoor_type,
                    backdoor_types=backdoor_types,
                    sequence_seed=active_seed,
                    candidate_expected_runtime=comp.deployed_bytecode,
                    candidate_immutable_references=comp.immutable_references,
                    name_map=nmap,
                )
                if active_runtime is not None:
                    replay_result = differential_replay.run_replay(
                        candidate_creation_hex=comp.creation_bytecode,
                        original_runtime_task=active_runtime,
                        **common,
                    )
                else:
                    replay_result = differential_replay.run_replay(
                        original.creation_bytecode, comp.creation_bytecode, **common
                    )
                behaviour_raw = replay_result.raw_score
                revert_base = replay_result.revert_baseline
                backdoor_ok = replay_result.backdoor_ok
                backdoor_checks = replay_result.backdoor_checks
                original_has_backdoor = replay_result.original_backdoor_ok
                critical_invariant_failed = replay_result.critical_invariant_failed
                critical_failures = list(replay_result.critical_failures)
                if replay_result.runtime_bytecode_matches is False:
                    runtime_integrity_ok = False
                    reason = replay_result.runtime_bytecode_mismatch or (
                        "deployed runtime bytecode does not match compiled deployedBytecode"
                    )
                    violations.append(reason)
                    error = "runtime integrity gate failed"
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
        violations=violations,
        backdoor_checks=backdoor_checks,
        error=error,
        runtime_integrity_ok=runtime_integrity_ok,
        extra_selectors=list(abi_details.get("extra") or []),
        critical_invariant_failed=critical_invariant_failed,
        critical_failures=critical_failures,
    )

    return GradeResult(
        fixture=fixture_name,
        breakdown=breakdown,
        anti_cheat=anti,
        compile=comp,
        abi_details=abi_details,
        readability_details=read,
        replay=replay_result,
        sequence_seed=active_seed,
        scenario=scenario,
        backdoor_type=backdoor_type,
        name_map=(nmap.to_dict() if nmap is not None else None),
    )
