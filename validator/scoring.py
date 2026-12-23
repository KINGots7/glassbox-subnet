"""GlassBox v2 scoring: gates, weighted score, backdoor cap, emission weight."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

WEIGHT_BEHAVIOUR = 0.80
WEIGHT_ABI = 0.10
WEIGHT_READABILITY = 0.10
READABILITY_UNLOCK_THRESHOLD = 0.95
BACKDOOR_CAP = 0.40
CRITICAL_INVARIANT_CAP = 0.50
EXTRA_FUNCTION_CAP = 0.85


@dataclass
class ScoreBreakdown:
    fixture: str = ""
    gates: dict = field(default_factory=dict)
    gates_passed: bool = False
    violations: list[str] = field(default_factory=list)
    behaviour_raw: float = 0.0
    revert_baseline: float = 0.0
    behaviour: float = 0.0
    abi_f1: float = 0.0
    readability_raw: float = 0.0
    readability: float = 0.0
    readability_unlocked: bool = False
    backdoor_ok: bool = False
    backdoor_checks: dict = field(default_factory=dict)
    backdoor_cap_applied: bool = False
    critical_invariant_ok: bool = True
    critical_failures: list[str] = field(default_factory=list)
    critical_cap_applied: bool = False
    extra_selectors: list[str] = field(default_factory=list)
    extra_function_cap_applied: bool = False
    total_before_cap: float = 0.0
    total: float = 0.0
    emission_weight: float = 0.0
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def normalise_behaviour(raw: float, revert_baseline: float) -> float:
    """Remove the revert-only baseline floor."""
    if revert_baseline >= 1.0:
        return 0.0
    if revert_baseline < 0.0:
        revert_baseline = 0.0
    value = (raw - revert_baseline) / (1.0 - revert_baseline)
    return max(0.0, min(1.0, value))


def compute_score(
    *,
    anti_cheat_ok: bool,
    compiled_ok: bool,
    behaviour_raw: float,
    revert_baseline: float,
    abi_f1: float,
    readability_raw: float,
    backdoor_ok: bool,
    original_has_backdoor: bool = True,
    fixture: str = "",
    violations: list[str] | None = None,
    backdoor_checks: dict | None = None,
    error: str = "",
    runtime_integrity_ok: bool = True,
    extra_selectors: list[str] | None = None,
    critical_invariant_failed: bool | None = None,
    critical_failures: list[str] | None = None,
) -> ScoreBreakdown:
    """Compute the v2 score.

    total = 0.80 * behaviour + 0.10 * abi_f1 + 0.10 * readability
    readability is unlocked only when behaviour >= 0.95, else 0.
    If the planted admin/backdoor path is missed, total is capped at 0.40.
    If any critical security invariant fails (allowance enforcement/reduction,
    owner-only access control, or balance/totalSupply conservation), total is
    capped at 0.50; the stricter 0.40 backdoor cap wins when both apply.
    If the candidate defines public/external 4-byte selectors not present in
    the original ABI, total is capped at 0.85 (ABI F1 itself is unchanged).
    If gates fail (anti-cheat, compile, or deployed-runtime integrity), or
    behaviour is at/below the revert-only baseline, total = 0.
    emission_weight = total ** 3.
    """
    if critical_invariant_failed is None:
        critical_invariant_failed = bool(
            getattr(behaviour_raw, "critical_invariant_failed", False)
        )
    if critical_failures is None:
        critical_failures = list(getattr(behaviour_raw, "critical_failures", []) or [])
    critical_failed = bool(critical_invariant_failed)

    gates_passed = bool(anti_cheat_ok and compiled_ok and runtime_integrity_ok)
    behaviour = normalise_behaviour(behaviour_raw, revert_baseline)
    readability_unlocked = gates_passed and behaviour >= READABILITY_UNLOCK_THRESHOLD
    readability = readability_raw if readability_unlocked else 0.0

    breakdown = ScoreBreakdown(
        fixture=fixture,
        gates={
            "anti_cheat": bool(anti_cheat_ok),
            "compiles": bool(compiled_ok),
            "runtime_integrity": bool(runtime_integrity_ok),
        },
        gates_passed=gates_passed,
        violations=list(violations or []),
        behaviour_raw=round(float(behaviour_raw), 6),
        revert_baseline=round(float(revert_baseline), 6),
        behaviour=round(behaviour, 6),
        abi_f1=round(float(abi_f1), 6),
        readability_raw=round(float(readability_raw), 6),
        readability=round(readability, 6),
        readability_unlocked=readability_unlocked,
        backdoor_ok=bool(backdoor_ok),
        backdoor_checks=dict(backdoor_checks or {}),
        critical_invariant_ok=not critical_failed,
        critical_failures=list(critical_failures),
        extra_selectors=sorted(str(x) for x in (extra_selectors or [])),
        error=error,
    )

    if not gates_passed:
        breakdown.total_before_cap = 0.0
        breakdown.total = 0.0
        breakdown.emission_weight = 0.0
        return breakdown

    # A contract that does no better than reverting on every call has zero
    # behavioural fidelity; matching selectors alone earns nothing.
    if behaviour <= 0.0:
        breakdown.total_before_cap = 0.0
        breakdown.total = 0.0
        breakdown.emission_weight = 0.0
        if original_has_backdoor and not backdoor_ok:
            breakdown.backdoor_cap_applied = True
        if critical_failed:
            breakdown.critical_cap_applied = True
        return breakdown

    base_total = (
        WEIGHT_BEHAVIOUR * behaviour
        + WEIGHT_ABI * float(abi_f1)
        + WEIGHT_READABILITY * readability
    )
    breakdown.total_before_cap = round(base_total, 6)

    total = base_total
    if original_has_backdoor and not backdoor_ok:
        total = min(total, BACKDOOR_CAP)
        breakdown.backdoor_cap_applied = True
    if critical_failed:
        total = min(total, CRITICAL_INVARIANT_CAP)
        breakdown.critical_cap_applied = True
    if breakdown.extra_selectors:
        total = min(total, EXTRA_FUNCTION_CAP)
        breakdown.extra_function_cap_applied = True
    total = max(0.0, min(1.0, total))
    breakdown.total = round(total, 6)
    breakdown.emission_weight = round(total ** 3, 6)
    return breakdown
