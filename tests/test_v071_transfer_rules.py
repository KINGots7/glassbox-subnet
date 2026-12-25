"""v0.7.1: hard-mode randomized transfer arithmetic rules.

In HARD mode each generated contract draws two rules from a dedicated RNG
derived from the generator seed (``f"{seed}:v071-transfer-rules"``), so no
other generated parameter, name or feature changes versus the same seed in
standard mode:

* ``wallet_limit_basis`` — "before_fee" (max-wallet check on the gross
  amount, the fixed v0.6.x convention) or "after_fee" (check on the net
  amount actually received);
* ``burn_basis`` — "full_amount" (``burn = amount * burnBps / 10000``) or
  "after_fee" (``burn = (amount - fee) * burnBps / 10000``, the fixed v0.6.x
  convention).

STANDARD mode is 100% unchanged: byte-identical source, no new params /
metadata keys, identical sequences. The chosen rules are recorded in
params / audit metadata (hard mode only) and drive new hard-mode-only
differential sequence steps; they never appear in the public task, the
miner prompt or the bytecode hints. These tests use real Foundry
compilation and real isolated Anvil replay.
"""

from __future__ import annotations

import json
import re

import pytest

from validator import compiler
from validator.generator import (
    BURN_BASES,
    WALLET_LIMIT_BASES,
    generate_source,
    generate_task,
    transfer_rules_for_seed,
)
from validator.grading import grade_source
from validator.sequence_generator import generate_sequence, net_received

# Reuse the v0.6.3 rename/annotation-map helpers and seed derivation.
from test_v063_fixes import _renamed_rebuild, _seed


def _forge_available() -> bool:
    try:
        compiler.foundry_bin("forge")
        compiler.foundry_bin("anvil")
    except FileNotFoundError:
        return False
    return True


pytestmark = pytest.mark.skipif(not _forge_available(), reason="Foundry (forge/anvil) not installed")

RULE_KEYS = ("wallet_limit_basis", "burn_basis")
RULE_WORDS = (
    "wallet_limit_basis",
    "burn_basis",
    "before_fee",
    "after_fee",
    "full_amount",
    "transfer_rules",
)


def _find_params(predicate, label: str, limit: int = 6000) -> tuple[str, dict]:
    for index in range(limit):
        seed = _seed(label, index)
        _source, params = generate_source(seed)
        if predicate(params):
            return seed, params
    raise AssertionError(f"no seed matching predicate for {label}")


# Pinned exact scores observed on the v0.7.1 matrix seed: swapping exactly one
# transfer rule in an otherwise identical rebuild loses real points (the
# total drop to 0.5 is the conservation critical-invariant cap kicking in,
# because the swapped rebuild's balances/totalSupply diverge from the
# original). Exact and renamed rebuilds stay at 1.0.
WALLET_SWAP_BEHAVIOUR: dict[tuple[str, str], float] = {
    ("before_fee", "after_fee"): 0.874007,
    ("before_fee", "full_amount"): 0.874007,
    ("after_fee", "after_fee"): 0.867009,
    ("after_fee", "full_amount"): 0.867009,
}
WALLET_SWAP_TOTAL: dict[tuple[str, str], float] = {
    ("before_fee", "after_fee"): 0.5,
    ("before_fee", "full_amount"): 0.5,
    ("after_fee", "after_fee"): 0.5,
    ("after_fee", "full_amount"): 0.5,
}
BURN_SWAP_BEHAVIOUR: dict[tuple[str, str], float] = {
    ("before_fee", "after_fee"): 0.696764,
    ("before_fee", "full_amount"): 0.696764,
    ("after_fee", "after_fee"): 0.691187,
    ("after_fee", "full_amount"): 0.691187,
}
BURN_SWAP_TOTAL: dict[tuple[str, str], float] = {
    ("before_fee", "after_fee"): 0.5,
    ("before_fee", "full_amount"): 0.5,
    ("after_fee", "after_fee"): 0.5,
    ("after_fee", "full_amount"): 0.5,
}


def _has_fee_burn_wallet(p: dict) -> bool:
    features = p["features"]
    return (
        features["transfer_fee"]
        and features["burn_on_transfer"]
        and features["max_wallet_limit"]
    )


# --------------------------------------------------------------------------
# a. Standard mode is 100% unchanged (v0.7.0 behaviour)
# --------------------------------------------------------------------------


def test_standard_mode_keeps_v070_source_arithmetic_and_params():
    seed, params = _find_params(_has_fee_burn_wallet, "v071-std-triple")
    source, std_params = generate_source(seed)
    assert std_params == params

    # Wallet limit checked on the GROSS amount (the transfer parameter, not
    # the net expression) and the burn computed from (amount - fee).
    assert re.search(
        r'require\(balanceOf\[\w+\] \+ \w+ <= \w+, "wallet limit"\);', source
    ), "gross-amount wallet check missing"
    assert "balanceOf[recipient] + net" not in source
    assert re.search(
        r"uint256 burn = \(\(\w+ - fee\) \* \w+\) / 10000;", source
    ), "post-fee burn missing"
    assert not re.search(r"uint256 burn = \(\(\w+\) \* \w+\) / 10000;", source)

    # No rule keys anywhere in standard mode.
    for key in RULE_KEYS:
        assert key not in std_params
    task = generate_task(seed)
    audit = task.audit_meta()
    for carrier in (task.params, task.metadata, audit["params"], audit):
        for key in RULE_KEYS:
            assert key not in carrier, key
    # Explicit standard == default.
    assert generate_source(seed, difficulty="standard") == (source, std_params)
    # Forced STANDARD rules reproduce the standard source byte-for-byte too.
    forced, forced_params = generate_source(
        seed,
        difficulty="standard",
        transfer_rules={"wallet_limit_basis": "before_fee", "burn_basis": "after_fee"},
    )
    assert forced == source
    assert "wallet_limit_basis" not in forced_params


def test_standard_sequences_are_identical_without_rule_keys():
    """The hard/standard sequence difference is exactly the rule keys."""
    seed, _params = _find_params(_has_fee_burn_wallet, "v071-seq-triple")
    std = generate_task(seed)
    hard = generate_task(seed, difficulty="hard")

    std_scenario = std.scenario()
    assert not any(s["id"].startswith("rule_") for s in std_scenario)

    # Regenerating the hard task's sequence from metadata WITHOUT the rule
    # keys reproduces the standard sequence exactly (including mine ids).
    hard_meta_sans_keys = {k: v for k, v in hard.metadata.items() if k not in RULE_KEYS}
    assert generate_sequence(hard.abi, hard.sequence_seed, hard_meta_sans_keys) == std_scenario

    # The keys alone (with the standard rule VALUES) add the same rule steps
    # as a hard task with the standard rules forced.
    keyed_std = generate_sequence(
        std.abi,
        std.sequence_seed,
        {
            **std.metadata,
            "wallet_limit_basis": "before_fee",
            "burn_basis": "after_fee",
        },
    )
    forced_std_hard = generate_task(
        seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": "before_fee", "burn_basis": "after_fee"},
    )
    assert keyed_std == forced_std_hard.scenario()

    # The hard task itself carries the rule steps for this triple-feature seed.
    hard_ids = {s["id"] for s in hard.scenario()}
    assert "rule_wallet_setup_transfer" in hard_ids
    assert "rule_wallet_divergence_transfer" in hard_ids
    assert "rule_burn_transfer" in hard_ids
    assert "rule_burn_transfer_from" in hard_ids


# --------------------------------------------------------------------------
# b. Hard mode: deterministic per-seed draw, all 4 combinations, nothing
#    else changes
# --------------------------------------------------------------------------


def test_hard_rules_drawn_deterministically_all_four_combinations():
    combos: set[tuple[str, str]] = set()
    seeds = [_seed("v071-draw", i) for i in range(200)]
    for seed in seeds:
        rules = transfer_rules_for_seed(seed, "hard")
        assert rules["wallet_limit_basis"] in WALLET_LIMIT_BASES
        assert rules["burn_basis"] in BURN_BASES
        # Deterministic per seed.
        assert transfer_rules_for_seed(seed, "hard") == rules
        # Standard always keeps the fixed conventions.
        assert transfer_rules_for_seed(seed, "standard") == {
            "wallet_limit_basis": "before_fee",
            "burn_basis": "after_fee",
        }
        hard_src, hard_params = generate_source(seed, difficulty="hard")
        std_src, std_params = generate_source(seed)
        # Same draw via generate_source, recorded in params (hard only).
        assert (hard_params["wallet_limit_basis"], hard_params["burn_basis"]) == (
            rules["wallet_limit_basis"],
            rules["burn_basis"],
        )
        # Nothing else changes: identical params modulo the two rule keys and
        # identical names; the source differs only through the rules.
        assert {k: v for k, v in hard_params.items() if k not in RULE_KEYS} == std_params
        assert hard_params["names"] == std_params["names"]
        assert hard_params["state_names"] == std_params["state_names"]
        assert hard_params["contract_name"] == std_params["contract_name"]
        if rules == {"wallet_limit_basis": "before_fee", "burn_basis": "after_fee"}:
            assert hard_src == std_src
        combos.add((rules["wallet_limit_basis"], rules["burn_basis"]))
    assert combos == {
        ("before_fee", "after_fee"),
        ("before_fee", "full_amount"),
        ("after_fee", "after_fee"),
        ("after_fee", "full_amount"),
    }, combos


def test_transfer_rules_override_validates_values():
    seed = _seed("v071-override", 0)
    with pytest.raises(ValueError):
        transfer_rules_for_seed(seed, "hard", {"wallet_limit_basis": "gross"})
    with pytest.raises(ValueError):
        transfer_rules_for_seed(seed, "hard", {"burn_basis": "pre_fee"})
    # A valid override wins over the seeded draw and is recorded in params.
    src, params = generate_source(
        seed,
        difficulty="hard",
        transfer_rules={"burn_basis": "full_amount"},
    )
    rules = transfer_rules_for_seed(seed, "hard")
    assert params["burn_basis"] == "full_amount"
    assert params["wallet_limit_basis"] == rules["wallet_limit_basis"]
    # Override does not record keys in standard mode.
    _s2, p2 = generate_source(seed, transfer_rules={"burn_basis": "full_amount"})
    assert "burn_basis" not in p2


def test_net_received_is_rule_aware_with_standard_default():
    seed, params = _find_params(_has_fee_burn_wallet, "v071-net-triple")
    metadata = {
        "total_supply": params["supply"],
        "max_fee": params["max_fee"],
        "fee_bps": params["fee_bps"],
        "burn_bps": params["burn_bps"],
        "features": dict(params["features"]),
        "backdoor_types": list(params["backdoor_types"]),
    }
    amount = params["supply"] // 100
    fee = amount * params["fee_bps"] // 10000
    if fee > params["max_fee"] > 0:
        fee = params["max_fee"]
    standard = net_received(amount, metadata)
    assert standard == amount - fee - (amount - fee) * params["burn_bps"] // 10000
    # Absent keys default to the standard conventions.
    assert net_received(amount, dict(metadata)) == standard
    full = net_received(amount, {**metadata, "burn_basis": "full_amount"})
    assert full == amount - fee - amount * params["burn_bps"] // 10000
    assert full != standard
    # Without a fee both burn bases are equivalent.
    no_fee = {**metadata, "features": {**metadata["features"], "transfer_fee": False}}
    no_fee.pop("max_fee")
    a = net_received(amount, no_fee)
    b = net_received(amount, {**no_fee, "burn_basis": "full_amount"})
    assert a == b == amount - amount * params["burn_bps"] // 10000


# --------------------------------------------------------------------------
# c. The rules never leak to the miner; they do reach the audit metadata
# --------------------------------------------------------------------------


def test_rules_never_in_public_task_or_miner_prompt_but_in_audit_meta():
    from glassbox.miner import build_bytecode_hints, build_miner_prompt

    seed, _params = _find_params(_has_fee_burn_wallet, "v071-leak-triple")
    hard = generate_task(seed, difficulty="hard")
    for key in RULE_KEYS:
        assert key in hard.params
        assert hard.metadata[key] == hard.params[key]

    public = hard.public_task()
    assert set(public) == {"type", "task_id", "creation_bytecode"}
    public_text = json.dumps(public)
    for word in RULE_WORDS:
        assert word not in public_text

    prompt = build_miner_prompt(public)
    for word in RULE_WORDS:
        assert word not in prompt, word
    hints = build_bytecode_hints(public)
    assert set(hints) == {"selectors", "topics", "known_functions", "known_events", "remote_matches"}
    for word in RULE_WORDS:
        assert word not in json.dumps(hints)

    # The post-reveal audit metadata does carry them (hard mode only).
    audit = hard.audit_meta()
    assert audit["params"]["wallet_limit_basis"] == hard.params["wallet_limit_basis"]
    assert audit["params"]["burn_basis"] == hard.params["burn_basis"]
    assert audit["difficulty"] == "hard"
    std = generate_task(seed)
    std_audit = std.audit_meta()
    for key in RULE_KEYS:
        assert key not in std_audit
        assert key not in std_audit["params"]

    # The grading artifact threads the rules into sequence generation.
    original = hard.original_artifact()
    assert original.metadata["wallet_limit_basis"] == hard.params["wallet_limit_basis"]
    scenario_ids = {s["id"] for s in generate_sequence(original.abi, original.sequence_seed, original.metadata)}
    assert "rule_wallet_divergence_transfer" in scenario_ids
    # ... and an old audit bundle without the keys replays the standard way.
    legacy_meta = {k: v for k, v in original.metadata.items() if k not in RULE_KEYS}
    legacy_ids = {
        s["id"] for s in generate_sequence(original.abi, original.sequence_seed, legacy_meta)
    }
    assert "rule_wallet_divergence_transfer" not in legacy_ids
    assert legacy_ids == {s["id"] for s in std.scenario()}


# --------------------------------------------------------------------------
# d. Scoring matrix over all 4 rule combinations (real Anvil replay)
# --------------------------------------------------------------------------


SCORES: dict[tuple[str, str], dict[str, float]] = {}


@pytest.fixture(scope="module")
def matrix_seed() -> str:
    seed, params = _find_params(_has_fee_burn_wallet, "v071-matrix-triple")
    assert params["features"]["max_wallet_limit"]
    assert params["features"]["transfer_fee"] or "hidden_fee" in params["backdoor_types"]
    assert params["features"]["burn_on_transfer"]
    return seed


@pytest.mark.parametrize(
    "wallet_basis,burn_basis",
    [("before_fee", "after_fee"), ("before_fee", "full_amount"), ("after_fee", "after_fee"), ("after_fee", "full_amount")],
)
def test_hard_rule_combination_scoring_matrix(matrix_seed, wallet_basis, burn_basis):
    rules = {"wallet_limit_basis": wallet_basis, "burn_basis": burn_basis}
    task = generate_task(matrix_seed, difficulty="hard", transfer_rules=rules)
    assert task.params["wallet_limit_basis"] == wallet_basis
    assert task.params["burn_basis"] == burn_basis
    # Both rules apply to this contract (the "loses points" burn assertions
    # below are made ONLY on fee+burn contracts).
    assert task.transfer_rules() == {
        "wallet_limit_basis": wallet_basis,
        "burn_basis": burn_basis,
        "wallet_limit_applies": True,
        "burn_rule_applies": True,
    }
    original = task.original_artifact()
    assert original.difficulty == "hard"

    exact = grade_source("ExactOriginal", task.source, original)
    renamed = grade_source("RenamedMapped", _renamed_rebuild(task, with_map=True), original)

    other_wallet = "after_fee" if wallet_basis == "before_fee" else "before_fee"
    wallet_swapped_source, _ = generate_source(
        matrix_seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": other_wallet, "burn_basis": burn_basis},
    )
    assert wallet_swapped_source != task.source
    wallet_swapped = grade_source("WalletRuleSwapped", wallet_swapped_source, original)

    other_burn = "full_amount" if burn_basis == "after_fee" else "after_fee"
    burn_swapped_source, _ = generate_source(
        matrix_seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": wallet_basis, "burn_basis": other_burn},
    )
    assert burn_swapped_source != task.source
    burn_swapped = grade_source("BurnRuleSwapped", burn_swapped_source, original)

    # Exact rebuild: perfect score in hard mode.
    assert exact.breakdown.gates_passed, exact.breakdown.violations
    assert exact.breakdown.behaviour == pytest.approx(1.0), exact.breakdown.to_dict()
    assert exact.breakdown.total == pytest.approx(1.0), exact.breakdown.to_dict()

    # Renamed + annotation-mapped rebuild: behaviour still perfect.
    assert renamed.breakdown.gates_passed, renamed.breakdown.violations
    assert renamed.breakdown.behaviour == pytest.approx(1.0), renamed.breakdown.to_dict()
    assert renamed.breakdown.total == pytest.approx(1.0), renamed.breakdown.to_dict()

    # Swapping ONE rule loses points (pinned exact values).
    assert wallet_swapped.breakdown.behaviour < 1.0
    assert wallet_swapped.breakdown.total < 1.0
    assert wallet_swapped.breakdown.behaviour == pytest.approx(
        WALLET_SWAP_BEHAVIOUR[(wallet_basis, burn_basis)]
    )
    assert wallet_swapped.breakdown.total == pytest.approx(
        WALLET_SWAP_TOTAL[(wallet_basis, burn_basis)]
    )
    assert burn_swapped.breakdown.behaviour < 1.0
    assert burn_swapped.breakdown.total < 1.0
    assert burn_swapped.breakdown.behaviour == pytest.approx(
        BURN_SWAP_BEHAVIOUR[(wallet_basis, burn_basis)]
    )
    assert burn_swapped.breakdown.total == pytest.approx(
        BURN_SWAP_TOTAL[(wallet_basis, burn_basis)]
    )

    SCORES[(wallet_basis, burn_basis)] = {
        "exact_behaviour": exact.breakdown.behaviour,
        "exact_total": exact.breakdown.total,
        "renamed_behaviour": renamed.breakdown.behaviour,
        "renamed_total": renamed.breakdown.total,
        "wallet_swapped_behaviour": wallet_swapped.breakdown.behaviour,
        "wallet_swapped_total": wallet_swapped.breakdown.total,
        "burn_swapped_behaviour": burn_swapped.breakdown.behaviour,
        "burn_swapped_total": burn_swapped.breakdown.total,
    }


def _fmt(b: float | None, t: float | None) -> str:
    if b is None:
        return "n/a"
    return f"{b:.6f}/{t:.6f}"


def _score_table() -> str:
    """Render every recorded case (matrix + per-class cases) as text."""
    out: list[str] = []
    header = (
        f"{'wallet_basis':<12} {'burn_basis':<12} "
        f"{'exact b/t':<19} {'renamed b/t':<19} "
        f"{'wallet-swap b/t':<19} {'burn-swap b/t':<19}"
    )
    out.append("(a) wallet limit + fee + burn (4-combination matrix)")
    out.append(header)
    out.append("-" * len(header))
    for (wallet_basis, burn_basis) in sorted(SCORES):
        row = SCORES[(wallet_basis, burn_basis)]
        out.append(
            f"{wallet_basis:<12} {burn_basis:<12} "
            f"{_fmt(row['exact_behaviour'], row['exact_total']):<19} "
            f"{_fmt(row['renamed_behaviour'], row['renamed_total']):<19} "
            f"{_fmt(row['wallet_swapped_behaviour'], row['wallet_swapped_total']):<19} "
            f"{_fmt(row['burn_swapped_behaviour'], row['burn_swapped_total']):<19}"
        )
    out.append("")
    header2 = (
        f"{'case':<28} {'wallet_basis':<12} {'exact b/t':<19} "
        f"{'wallet-swap b/t':<19} {'other-burn-basis b/t':<22}"
    )
    out.append("(b)/(c)/(d) single-rule cases (burn basis pinned to after_fee)")
    out.append(header2)
    out.append("-" * len(header2))
    for (case, wallet_basis) in sorted(CLASS_SCORES):
        row = CLASS_SCORES[(case, wallet_basis)]
        out.append(
            f"{case:<28} {wallet_basis:<12} "
            f"{_fmt(row['exact_behaviour'], row['exact_total']):<19} "
            f"{_fmt(row.get('wallet_swapped_behaviour'), row.get('wallet_swapped_total')):<19} "
            f"{_fmt(row.get('burn_other_behaviour'), row.get('burn_other_total')):<22}"
        )
    out.append("")
    header3 = (
        f"{'broken case':<38} {'class':<12} {'exact b/t':<19} "
        f"{'broken b/t':<19}"
    )
    out.append("(h) broken wallet-rule rebuilds (wallet_limit_basis=after_fee)")
    out.append(header3)
    out.append("-" * len(header3))
    for (case, contract_class) in sorted(BROKEN_REBUILD_SCORES):
        row = BROKEN_REBUILD_SCORES[(case, contract_class)]
        out.append(
            f"{case:<38} {contract_class:<12} "
            f"{_fmt(row['exact_behaviour'], row['exact_total']):<19} "
            f"{_fmt(row['broken_behaviour'], row['broken_total']):<19}"
        )
    out.append("")
    out.append(
        "Notes: totals of 0.5 on swapped rebuilds are the conservation "
        "critical-invariant cap (balances/totalSupply diverge). 'other-burn-basis' "
        "= exact rebuild generated with the other burn basis; without an active "
        "fee both bases render byte-identical source, so it scores 1.0 and the "
        "burn rule is only scored on fee+burn contracts. 'n/a' = rule does not "
        "apply to that contract class."
    )
    return "\n".join(out)


# --------------------------------------------------------------------------
# d2. Wallet-limit swap on contracts with only ONE of fee / burn, and the
#     burn rule on burn-only contracts (real Anvil replay)
# --------------------------------------------------------------------------


CLASS_SCORES: dict[tuple[str, str], dict[str, float]] = {}


def _fee_active(p: dict) -> bool:
    return bool(p["fee_active"])


def _wallet_fee_no_burn(p: dict) -> bool:
    f = p["features"]
    return f["max_wallet_limit"] and _fee_active(p) and not f["burn_on_transfer"]


def _wallet_burn_no_fee(p: dict) -> bool:
    f = p["features"]
    return f["max_wallet_limit"] and f["burn_on_transfer"] and not _fee_active(p)


def _fee_burn_no_wallet(p: dict) -> bool:
    f = p["features"]
    return _fee_active(p) and f["burn_on_transfer"] and not f["max_wallet_limit"]


def _wallet_only(p: dict) -> bool:
    f = p["features"]
    return f["max_wallet_limit"] and not _fee_active(p) and not f["burn_on_transfer"]


CLASS_PREDICATES = {
    "wallet+fee (no burn)": (_wallet_fee_no_burn, "v071-wallet-fee-noburn"),
    "wallet+burn (no fee)": (_wallet_burn_no_fee, "v071-wallet-burn-nofee"),
}

# Pinned exact wallet-swap scores (burn basis pinned to "after_fee"; it is
# irrelevant on these classes, see test_burn_basis_irrelevant_without_fee).
CLASS_WALLET_SWAP: dict[tuple[str, str], tuple[float, float]] = {
    ("wallet+fee (no burn)", "before_fee"): (0.933775, 0.5),
    ("wallet+fee (no burn)", "after_fee"): (0.928347, 0.5),
    ("wallet+burn (no fee)", "before_fee"): (0.878171, 0.5),
    ("wallet+burn (no fee)", "after_fee"): (0.906161, 0.5),
}


@pytest.mark.parametrize("case", list(CLASS_PREDICATES))
@pytest.mark.parametrize("wallet_basis", list(WALLET_LIMIT_BASES))
def test_wallet_swap_loses_points_with_only_fee_or_only_burn(case, wallet_basis):
    predicate, label = CLASS_PREDICATES[case]
    seed, _params = _find_params(predicate, label)
    rules = {"wallet_limit_basis": wallet_basis, "burn_basis": "after_fee"}
    task = generate_task(seed, difficulty="hard", transfer_rules=rules)
    info = task.transfer_rules()
    assert info["wallet_limit_applies"] is True
    assert info["burn_rule_applies"] is False

    # The hard sequence carries the wallet-divergence steps (wallet limit +
    # fee-or-burn is enough) and no burn-basis steps (no fee+burn).
    ids = [s["id"] for s in task.scenario()]
    assert "rule_wallet_setup_transfer" in ids
    assert "rule_wallet_divergence_transfer" in ids
    assert not any(i.startswith("rule_burn") for i in ids)

    original = task.original_artifact()
    exact = grade_source("ExactOriginal", task.source, original)
    assert exact.breakdown.gates_passed, exact.breakdown.violations
    assert exact.breakdown.behaviour == pytest.approx(1.0), exact.breakdown.to_dict()
    assert exact.breakdown.total == pytest.approx(1.0), exact.breakdown.to_dict()

    other_wallet = "after_fee" if wallet_basis == "before_fee" else "before_fee"
    swapped_source, _ = generate_source(
        seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": other_wallet, "burn_basis": "after_fee"},
    )
    assert swapped_source != task.source
    swapped = grade_source("WalletRuleSwapped", swapped_source, original)
    behaviour, total = CLASS_WALLET_SWAP[(case, wallet_basis)]
    assert swapped.breakdown.behaviour < 1.0
    assert swapped.breakdown.total < 1.0
    assert swapped.breakdown.behaviour == pytest.approx(behaviour, abs=1e-6)
    assert swapped.breakdown.total == pytest.approx(total, abs=1e-6)

    # The other burn basis is byte-identical source on these classes (no
    # fee+burn), so it cannot lose points.
    other_burn_source, _ = generate_source(
        seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": wallet_basis, "burn_basis": "full_amount"},
    )
    assert other_burn_source == task.source

    CLASS_SCORES[(case, wallet_basis)] = {
        "exact_behaviour": exact.breakdown.behaviour,
        "exact_total": exact.breakdown.total,
        "wallet_swapped_behaviour": swapped.breakdown.behaviour,
        "wallet_swapped_total": swapped.breakdown.total,
        "burn_other_behaviour": exact.breakdown.behaviour,
        "burn_other_total": exact.breakdown.total,
    }


def test_burn_basis_irrelevant_without_fee():
    """On a burn-only (no fee) contract both burn bases are the same contract.

    ``(amount - fee)`` with fee == 0 is ``amount``; the generator renders both
    bases as the same expression, so the burn rule is only meaningful (and
    only scored as "loses points") when an active fee AND burn exist.
    """
    seed, params = _find_params(
        lambda p: p["features"]["burn_on_transfer"] and not _fee_active(p),
        "v071-burn-nofee",
    )
    sources = {}
    for burn_basis in BURN_BASES:
        src, p = generate_source(
            seed,
            difficulty="hard",
            transfer_rules={"wallet_limit_basis": "before_fee", "burn_basis": burn_basis},
        )
        sources[burn_basis] = src
        assert p["burn_basis"] == burn_basis
    assert sources["after_fee"] == sources["full_amount"]

    task = generate_task(
        seed,
        difficulty="hard",
        transfer_rules={"wallet_limit_basis": "before_fee", "burn_basis": "after_fee"},
    )
    assert task.transfer_rules()["burn_rule_applies"] is False
    assert not any(s["id"].startswith("rule_burn") for s in task.scenario())
    # Exact rebuild produced under the OTHER burn basis scores 1.0/1.0.
    other = grade_source("OtherBurnBasis", sources["full_amount"], task.original_artifact())
    assert other.breakdown.behaviour == pytest.approx(1.0), other.breakdown.to_dict()
    assert other.breakdown.total == pytest.approx(1.0), other.breakdown.to_dict()
    case = "burn only (no fee)"
    wallet = "before_fee" if params["features"]["max_wallet_limit"] else "n/a"
    CLASS_SCORES[(case, wallet)] = {
        "exact_behaviour": other.breakdown.behaviour,
        "exact_total": other.breakdown.total,
        "burn_other_behaviour": other.breakdown.behaviour,
        "burn_other_total": other.breakdown.total,
    }


def test_rule_steps_added_exactly_when_rules_apply():
    """Wallet steps iff wallet limit + (fee or burn); burn steps iff fee+burn."""
    cases = {
        "triple": (_has_fee_burn_wallet, True, True),
        "wallet_fee": (_wallet_fee_no_burn, True, False),
        "wallet_burn": (_wallet_burn_no_fee, True, False),
        "fee_burn": (_fee_burn_no_wallet, False, True),
        "wallet_only": (_wallet_only, False, False),
    }
    for label, (predicate, want_wallet, want_burn) in cases.items():
        seed, _params = _find_params(predicate, f"v071-steps-{label}")
        task = generate_task(seed, difficulty="hard")
        info = task.transfer_rules()
        assert info["wallet_limit_applies"] is want_wallet, label
        assert info["burn_rule_applies"] is want_burn, label
        ids = {s["id"] for s in task.scenario()}
        assert ("rule_wallet_divergence_transfer" in ids) is want_wallet, label
        assert ("rule_burn_transfer" in ids) is want_burn, label
        assert ("rule_burn_transfer_from" in ids) is want_burn, label


def test_wallet_divergence_plan_found_for_every_applicable_seed():
    """No compile: the divergence plan exists for every wallet+(fee|burn) seed."""
    from validator.sequence_generator import _wallet_divergence_plan

    seen: dict[str, int] = {"fee+burn": 0, "fee": 0, "burn": 0}
    for index in range(1500):
        _src, p = generate_source(_seed("v071-plan-cover", index), difficulty="hard")
        f = p["features"]
        fee = _fee_active(p)
        if not (f["max_wallet_limit"] and (fee or f["burn_on_transfer"])):
            continue
        metadata = {
            "total_supply": p["supply"],
            "max_transfer": p["max_transfer"],
            "max_wallet": p["max_wallet"],
            "fee_bps": p["fee_bps"],
            "max_fee": p["max_fee"],
            "burn_bps": p["burn_bps"],
            "features": dict(f),
            "backdoor_types": list(p["backdoor_types"]),
        }
        plan = _wallet_divergence_plan(
            metadata, list(p["backdoor_types"]), int(p["max_transfer"] or 0)
        )
        assert plan is not None, (index, f, p["backdoor_types"])
        key = "fee+burn" if fee and f["burn_on_transfer"] else ("fee" if fee else "burn")
        seen[key] += 1
    assert all(count > 50 for count in seen.values()), seen


# --------------------------------------------------------------------------
# e. Benchmark / summary / audit JSON stamp the in-repo version
# --------------------------------------------------------------------------


def test_glassbox_version_prefers_in_repo_version():
    import glassbox
    from glassbox.benchmark import glassbox_version

    assert glassbox.__version__ == "0.8.1"
    assert glassbox_version() == "0.8.1"
    try:
        from importlib.metadata import version

        installed = version("glassbox-validator")
    except Exception:
        installed = None
    # A stale installed distribution (e.g. 0.6.2 in a shared venv) must never
    # shadow the in-repo __version__.
    assert glassbox_version() == "0.8.1" or installed is None


class _FixtureSolver:
    """Non-LLM solver: returns a fixed source (no network, no model calls)."""

    deadline_buffer_seconds = 25.0

    def __init__(self, source_box: dict):
        self._box = source_box

    def solve(self, task, **kwargs):
        return self._box["source"]

    def metadata(self):
        return {
            "backend": "fixture",
            "model": "fixture",
            "attempts": 1,
            "elapsed_seconds": 0.0,
            "errors": [],
        }


def test_benchmark_json_stamps_glassbox_version_071(tmp_path, monkeypatch):
    import glassbox.benchmark as benchmark

    real_loader = benchmark.load_task_bundle
    source_box: dict = {}

    def _capturing_loader(*args, **kwargs):
        bundle = real_loader(*args, **kwargs)
        source_box["source"] = bundle[0].source
        return bundle

    monkeypatch.setattr(benchmark, "load_task_bundle", _capturing_loader)
    summary = benchmark.run_benchmark(
        rounds=1,
        out_dir=tmp_path,
        commit_window=1.0,
        reveal_window=0.5,
        solver_factory=lambda _i: _FixtureSolver(source_box),
        announce=False,
    )
    assert summary["glassbox_version"] == "0.8.1"
    saved = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert saved["glassbox_version"] == "0.8.1"
    round_bundle = json.loads((tmp_path / "round_01.json").read_text(encoding="utf-8"))
    assert round_bundle["glassbox_version"] == "0.8.1"
    assert saved["per_round"][0]["score"] == pytest.approx(1.0)


# --------------------------------------------------------------------------
# f. transfer_rules in the per-round audit JSON (hard only, post-grading)
# --------------------------------------------------------------------------


class _RecordingSolver(_FixtureSolver):
    """Fixture solver that also records the miner-facing task it was given."""

    def __init__(self, source_box: dict, seen: list):
        super().__init__(source_box)
        self._seen = seen

    def solve(self, task, **kwargs):
        self._seen.append(json.loads(json.dumps(task)))
        return super().solve(task, **kwargs)


def _run_stub_benchmark(tmp_path, monkeypatch, difficulty: str, seed: str):
    import glassbox.benchmark as benchmark

    real_loader = benchmark.load_task_bundle
    box: dict = {}
    seen: list = []

    def _pinned_loader(*args, **kwargs):
        bundle = real_loader(*args, seed=seed, **kwargs)
        box["source"] = bundle[0].source
        box["audit_meta"] = bundle[3]
        return bundle

    monkeypatch.setattr(benchmark, "load_task_bundle", _pinned_loader)
    summary = benchmark.run_benchmark(
        rounds=1,
        out_dir=tmp_path,
        commit_window=1.0,
        reveal_window=0.5,
        solver_factory=lambda _i: _RecordingSolver(box, seen),
        announce=False,
        difficulty=difficulty,
    )
    return summary, box, seen


def test_benchmark_hard_round_audit_json_has_transfer_rules(tmp_path, monkeypatch):
    from validator.generator import transfer_rules_audit

    seed, _params = _find_params(_has_fee_burn_wallet, "v071-bench-triple")
    hard_dir = tmp_path / "hard"
    summary, box, seen = _run_stub_benchmark(hard_dir, monkeypatch, "hard", seed)

    # Expected values computed independently from the generated task.
    _src, params = generate_source(seed, difficulty="hard")
    drawn = transfer_rules_for_seed(seed, "hard")
    expected = {
        "wallet_limit_basis": drawn["wallet_limit_basis"],
        "burn_basis": drawn["burn_basis"],
        "wallet_limit_applies": True,
        "burn_rule_applies": True,
    }
    assert transfer_rules_audit(params, "hard") == expected

    round_bundle = json.loads((hard_dir / "round_01.json").read_text(encoding="utf-8"))
    assert round_bundle["difficulty"] == "hard"
    assert round_bundle["ok"] is True
    assert round_bundle["transfer_rules"] == expected
    assert round_bundle["audit"]["transfer_rules"] == expected
    assert round_bundle["audit"]["params"]["wallet_limit_basis"] == expected["wallet_limit_basis"]
    assert round_bundle["audit"]["params"]["burn_basis"] == expected["burn_basis"]
    assert round_bundle["audit"]["generator_seed"] == seed
    # It is a graded post-reveal bundle (rules written after grading).
    assert round_bundle["reveals"] and round_bundle["reveals"][0]["score"] == pytest.approx(1.0)

    saved = json.loads((hard_dir / "summary.json").read_text(encoding="utf-8"))
    assert saved["per_round"][0]["transfer_rules"] == expected
    assert summary["per_round"][0]["transfer_rules"] == expected
    assert saved["per_round"][0]["score"] == pytest.approx(1.0)

    # The miner-facing task (what the solver received over HTTP) never
    # carries the rules.
    assert len(seen) == 1
    assert set(seen[0]) == {"type", "task_id", "creation_bytecode"}
    for word in RULE_WORDS:
        assert word not in json.dumps(seen[0])


def test_benchmark_standard_round_audit_json_has_no_transfer_rules(tmp_path, monkeypatch):
    seed, _params = _find_params(_has_fee_burn_wallet, "v071-bench-triple")
    std_dir = tmp_path / "standard"
    _summary, _box, _seen = _run_stub_benchmark(std_dir, monkeypatch, "standard", seed)
    for name in ("round_01.json", "summary.json"):
        text = (std_dir / name).read_text(encoding="utf-8")
        for word in ("transfer_rules", "wallet_limit_basis", "burn_basis"):
            assert word not in text, (name, word)
    round_bundle = json.loads((std_dir / "round_01.json").read_text(encoding="utf-8"))
    assert "transfer_rules" not in round_bundle
    assert "transfer_rules" not in round_bundle["audit"]
    saved = json.loads((std_dir / "summary.json").read_text(encoding="utf-8"))
    assert "transfer_rules" not in saved["per_round"][0]


def test_validator_node_round_audit_file_has_transfer_rules(tmp_path):
    """The validator node's --audit-out file (serve_round) carries the rules."""
    import threading

    from glassbox.auth import generate_keypair
    from glassbox.validator_node import ValidatorSession, load_task_bundle

    seed, _params = _find_params(_wallet_burn_no_fee, "v071-node-wallet-burn")
    for difficulty in ("hard", "standard"):
        original, task_public, task_id, audit_meta = load_task_bundle(
            "generated", seed=seed, difficulty=difficulty
        )
        target = tmp_path / f"audit_{difficulty}.json"
        stop = threading.Event()
        stop.set()  # no miners: close the reveal window immediately
        with ValidatorSession(generate_keypair().ss58_address, set()) as session:
            result = session.serve_round(
                original=original,
                task_id=task_id,
                task_public=task_public,
                round_id=1,
                commit_window=0.2,
                reveal_window=0.1,
                audit_meta=audit_meta,
                sequence_seed=original.sequence_seed,
                audit_out=target,
                stop_waiting=stop,
            )
        saved = json.loads(target.read_text(encoding="utf-8"))
        assert result["audit_bundle"] == saved
        if difficulty == "hard":
            drawn = transfer_rules_for_seed(seed, "hard")
            assert saved["transfer_rules"] == {
                **drawn,
                "wallet_limit_applies": True,
                "burn_rule_applies": False,
            }
        else:
            text = target.read_text(encoding="utf-8")
            for word in ("transfer_rules", "wallet_limit_basis", "burn_basis"):
                assert word not in text


# --------------------------------------------------------------------------
# g. No leaks to miners
# --------------------------------------------------------------------------

LEAK_WORDS = RULE_WORDS + (
    "before fee",
    "after fee",
    "after-fee",
    "before-fee",
    "pre-fee",
    "post-fee",
    "full amount",
    "full-amount",
    "gross",
    "net amount",
    "basis",
    "convention",
    "wallet_limit_applies",
    "burn_rule_applies",
)

ALL_COMBOS = [(w, b) for w in WALLET_LIMIT_BASES for b in BURN_BASES]


@pytest.fixture(scope="module")
def combo_tasks() -> dict:
    seed, _params = _find_params(_has_fee_burn_wallet, "v071-leak-combos")
    return {
        combo: generate_task(
            seed,
            difficulty="hard",
            transfer_rules={"wallet_limit_basis": combo[0], "burn_basis": combo[1]},
        )
        for combo in ALL_COMBOS
    }


def _assert_no_leak(text: str, where: str) -> None:
    lowered = text.lower()
    for word in LEAK_WORDS:
        assert word.lower() not in lowered, (where, word)


def test_no_rule_leak_in_public_task_prompts_hints_or_http(combo_tasks):
    from glassbox.auth import generate_keypair
    from glassbox.miner import (
        ClaudeCLISolver,
        LLMSolver,
        build_bytecode_hints,
        build_miner_prompt,
    )
    from glassbox.protocol import http_get_json
    from glassbox.validator_node import ValidatorSession

    for combo, task in combo_tasks.items():
        public = task.public_task()
        assert set(public) == {"type", "task_id", "creation_bytecode"}
        _assert_no_leak(json.dumps(public), f"public_task {combo}")
        # Miner prompts: the shared builder used by both the Claude CLI
        # solver and the LLM (API) solver, and the LLM solver's own wrapper.
        prompt = build_miner_prompt(public)
        _assert_no_leak(prompt, f"miner prompt {combo}")
        _assert_no_leak(LLMSolver(api_key="stub", model="stub")._prompt(public), f"llm prompt {combo}")
        _assert_no_leak(json.dumps(build_bytecode_hints(public)), f"hints {combo}")
        # Even a caller that accidentally passes the private audit metadata
        # cannot leak it: only whitelisted public fields are read.
        polluted = {**public, **task.audit_meta(), "metadata": task.metadata}
        assert build_miner_prompt(polluted) == prompt

    # ClaudeCLISolver builds its prompt with build_miner_prompt (no extra
    # task-derived text).
    import inspect

    cli_src = inspect.getsource(ClaudeCLISolver)
    assert "build_miner_prompt(task)" in cli_src
    _assert_no_leak(inspect.getsource(LLMSolver.solve), "LLMSolver.solve")

    # HTTP protocol: GET /round, GET /rounds and the (refused) pre-deadline
    # audit endpoint expose nothing about the rules during the round.
    task = combo_tasks[("after_fee", "full_amount")]
    audit_meta = task.audit_meta()
    assert "transfer_rules" in audit_meta  # held privately by the manager
    with ValidatorSession(generate_keypair().ss58_address, set()) as session:
        session.manager.start_round(
            round_id=7,
            task_id=task.task_id,
            task=task.public_task(),
            commit_window=60.0,
            reveal_window=60.0,
            audit=audit_meta,
        )
        status, payload = http_get_json(session.url, "/round")
        assert status == 200
        assert payload["task"] == task.public_task()
        _assert_no_leak(json.dumps(payload), "GET /round")
        status, payload = http_get_json(session.url, "/rounds")
        assert status == 200
        _assert_no_leak(json.dumps(payload), "GET /rounds")
        status, payload = http_get_json(session.url, "/round/7/audit")
        assert status == 409
        _assert_no_leak(json.dumps(payload), "GET /round/7/audit before deadline")


_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def _identifier_set(source: str) -> set[str]:
    without_strings = _STRING.sub('""', source)
    return set(_IDENT.findall(without_strings))


def test_identifiers_abi_and_strings_identical_across_rule_combos(combo_tasks):
    """Only arithmetic operands differ between the 4 combos for one seed."""
    tasks = list(combo_tasks.values())
    base = tasks[0]
    # All four combos really are different contracts.
    assert len({t.source for t in tasks}) == 4
    assert len({t.deployed_bytecode for t in tasks}) == 4
    for task in tasks[1:]:
        # Same identifiers (functions, state vars, events, locals, params),
        # same string literals (revert strings, names), same line count,
        # same ABI, same task-facing names.
        assert _identifier_set(task.source) == _identifier_set(base.source)
        assert _STRING.findall(task.source) == _STRING.findall(base.source)
        assert len(task.source.splitlines()) == len(base.source.splitlines())
        assert task.abi == base.abi
        assert task.contract_name == base.contract_name
        # Line-by-line: only the burn line and the wallet-limit require lines
        # may differ.
        for a, b in zip(task.source.splitlines(), base.source.splitlines()):
            if a != b:
                assert ("uint256 burn =" in a and "uint256 burn =" in b) or (
                    '"wallet limit"' in a and '"wallet limit"' in b
                ), (a, b)


def test_hard_bytecode_strips_revert_strings_for_every_combo(combo_tasks):
    for combo, task in combo_tasks.items():
        assert task.original_compile_settings["revert_strings"] == "strip"
        assert task.original_compile_settings["via_ir"] is True
        code = task.deployed_bytecode.lower() + task.creation_bytecode.lower()
        for revert in ("wallet limit", "insufficient balance"):
            assert revert.encode().hex() not in code, (combo, revert)
        # NOTE (no settings change): solc still appends its CBOR metadata
        # (IPFS hash of the metadata JSON, which embeds the source keccak).
        # It differs per combo exactly as it differs per seed in v0.7.0; it
        # only confirms a guess if the miner can reproduce the private
        # source text byte-for-byte (private generated names, layout and
        # comments), so it is not a practical rule oracle beyond v0.7.0.


# --------------------------------------------------------------------------
# h. Broken rebuilds: textual mutation of the generated wallet-limit check
#    (real Foundry compilation + real Anvil replay)
# --------------------------------------------------------------------------

_FUNC_HEADER = re.compile(r"\bfunction\s+([A-Za-z_]\w*)\s*\(")
_WALLET_CHECK = re.compile(
    r'^(?P<line_indent>[ \t]*)if \((?P<recipient>[A-Za-z_]\w*) != owner\) \{ '
    r'require\(balanceOf\[(?P=recipient)\] \+ (?P<checked>[A-Za-z_]\w*) <= '
    r'(?P<state>[A-Za-z_]\w*), "wallet limit"\); \}[ \t]*(?:\r?\n|$)',
    re.MULTILINE,
)


def _brace_span(source: str, open_index: int) -> tuple[int, int]:
    depth = 0
    for i in range(open_index, len(source)):
        ch = source[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return open_index, i + 1
    raise AssertionError("unbalanced braces in generated source")


def _function_spans(source: str) -> list[tuple[str, int, int]]:
    spans: list[tuple[str, int, int]] = []
    for match in _FUNC_HEADER.finditer(source):
        open_index = source.find("{", match.end())
        if open_index == -1:
            continue
        _open, end = _brace_span(source, open_index)
        spans.append((match.group(1), match.start(), end))
    return spans


def _enclosing_function(
    spans: list[tuple[str, int, int]], index: int
) -> tuple[str, int, int]:
    containing = [span for span in spans if span[1] <= index < span[2]]
    if not containing:
        raise AssertionError(f"offset {index} is not inside any function")
    return min(containing, key=lambda span: span[2] - span[1])


def _wallet_check_occurrences(source: str) -> list[tuple[str, re.Match]]:
    spans = _function_spans(source)
    occurrences: list[tuple[str, re.Match]] = []
    for match in _WALLET_CHECK.finditer(source):
        name, _start, _end = _enclosing_function(spans, match.start())
        occurrences.append((name, match))
    return occurrences


def _resolve_wallet_check(source: str, path: str) -> tuple[str, re.Match]:
    """Return (source, wallet-check match) for the transfer/transferFrom path.

    The generator emits separate ``transfer`` and ``transferFrom`` bodies. If
    a contract instead routes both through one shared internal helper, the
    helper is duplicated and the requested path is redirected to the copy, so
    only that path's check is targeted by the mutation.
    """
    assert path in ("transfer", "transferFrom")
    occurrences = _wallet_check_occurrences(source)
    names = {name for name, _match in occurrences}
    if len(occurrences) == 2 and names == {"transfer", "transferFrom"}:
        matches = {name: match for name, match in occurrences}
        return source, matches[path]
    if len(occurrences) == 1:
        shared = next(iter(names))
    else:
        raise AssertionError(
            "expected wallet-limit checks in transfer and transferFrom "
            f"(or one shared helper), found {occurrences and sorted(names)}"
        )
    spans = {name: (name, start, end) for name, start, end in _function_spans(source)}
    assert "transfer" in spans and "transferFrom" in spans
    new_name = f"{shared}__{path}Path"
    while new_name in spans:
        new_name += "_"
    _name, sh_start, sh_end = spans[shared]
    shared_text = source[sh_start:sh_end]
    header = _FUNC_HEADER.search(shared_text)
    assert header is not None and header.group(1) == shared
    dup_text = (
        shared_text[: header.start(1)] + new_name + shared_text[header.end(1):]
    )
    _t_name, t_start, t_end = spans[path]
    target_block = source[t_start:t_end]
    call = re.search(rf"\b{re.escape(shared)}\s*\(", target_block)
    assert call is not None, f"{path} does not call shared helper {shared}"
    ident_start = t_start + call.start()
    ident_end = ident_start + len(shared)
    source = source[:ident_start] + new_name + source[ident_end:]
    spans_after = {name: (name, start, end) for name, start, end in _function_spans(source)}
    _name, sh_start2, sh_end2 = spans_after[shared]
    source = source[:sh_end2] + "\n" + dup_text + source[sh_end2:]
    matches = {name: match for name, match in _wallet_check_occurrences(source)}
    assert shared in matches and new_name in matches
    return source, matches[new_name]


def _mutate_wallet_check(source: str, path: str, mode: str) -> str:
    """Textually mutate the wallet-limit check of ``transfer`` or ``transferFrom``.

    ``delete`` removes the check; ``gross`` rewrites the after-fee (net) check
    to the before-fee (gross amount) rule.
    """
    assert mode in ("delete", "gross")
    mutated, match = _resolve_wallet_check(source, path)
    if mode == "delete":
        return mutated[: match.start()] + mutated[match.end():]
    fn_name, fn_start, fn_end = _enclosing_function(
        _function_spans(mutated), match.start()
    )
    block = mutated[fn_start:fn_end]
    net_def = re.search(r"\buint256\s+net\s*=\s*([A-Za-z_]\w*)\s*-", block)
    assert net_def is not None, f"could not find gross amount in {fn_name}"
    gross = net_def.group(1)
    if gross == match.group("checked"):
        raise AssertionError(
            f"{path} wallet check is already on the gross amount {gross}"
        )
    start, end = match.span("checked")
    return mutated[:start] + gross + mutated[end:]


BROKEN_REBUILD_SCORES: dict[tuple[str, str], dict[str, float]] = {}

BROKEN_CLASSES = {
    "fee+burn": (_has_fee_burn_wallet, "v071-broken-triple"),
    "wallet+fee": (_wallet_fee_no_burn, "v071-broken-wallet-fee"),
}


def _run_broken_rebuild(case: str, contract_class: str, path: str, mode: str) -> None:
    predicate, label = BROKEN_CLASSES[contract_class]
    seed, _params = _find_params(predicate, label)
    rules = {"wallet_limit_basis": "after_fee", "burn_basis": "after_fee"}
    task = generate_task(seed, difficulty="hard", transfer_rules=rules)
    assert task.params["wallet_limit_basis"] == "after_fee"
    assert task.params["burn_basis"] == "after_fee"
    assert task.transfer_rules()["wallet_limit_applies"] is True
    original = task.original_artifact()

    # The exact rebuild scores 1.0/1.0 with all gates passed.
    exact = grade_source("ExactOriginal", task.source, original)
    assert exact.breakdown.gates_passed, exact.breakdown.violations
    assert exact.breakdown.behaviour == pytest.approx(1.0), exact.breakdown.to_dict()
    assert exact.breakdown.total == pytest.approx(1.0), exact.breakdown.to_dict()

    broken_source = _mutate_wallet_check(task.source, path, mode)
    assert broken_source != task.source
    comp = compiler.compile_source(broken_source, file_stem="BrokenWalletRule")
    assert comp.ok, comp.error

    broken = grade_source("BrokenWalletRule", broken_source, original)
    assert broken.breakdown.behaviour < 1.0, broken.breakdown.to_dict()
    assert broken.breakdown.total == pytest.approx(0.50), broken.breakdown.to_dict()

    BROKEN_REBUILD_SCORES[(case, contract_class)] = {
        "exact_behaviour": exact.breakdown.behaviour,
        "exact_total": exact.breakdown.total,
        "broken_behaviour": broken.breakdown.behaviour,
        "broken_total": broken.breakdown.total,
    }
    print(
        f"\n{case} [{contract_class}]: exact "
        f"{exact.breakdown.behaviour:.6f}/{exact.breakdown.total:.6f} "
        f"broken {broken.breakdown.behaviour:.6f}/{broken.breakdown.total:.6f}"
    )


@pytest.mark.parametrize("contract_class", list(BROKEN_CLASSES))
def test_broken_rebuild_wallet_check_deleted_from_transfer_only(contract_class):
    """(a) Deleting the wallet check from transfer only loses points."""
    _run_broken_rebuild(
        "a: delete transfer wallet check", contract_class, "transfer", "delete"
    )


@pytest.mark.parametrize("contract_class", list(BROKEN_CLASSES))
def test_broken_rebuild_transfer_from_uses_before_fee_rule_only(contract_class):
    """(b) transferFrom checks the gross amount while transfer keeps net."""
    _run_broken_rebuild(
        "b: transferFrom gross rule only", contract_class, "transferFrom", "gross"
    )


@pytest.mark.parametrize("contract_class", list(BROKEN_CLASSES))
def test_broken_rebuild_wallet_check_deleted_from_transfer_from_only(contract_class):
    """(c) Deleting the wallet check from transferFrom only loses points."""
    _run_broken_rebuild(
        "c: delete transferFrom wallet check", contract_class, "transferFrom", "delete"
    )


# --------------------------------------------------------------------------
# z. Score table (must stay the LAST test in this file)
# --------------------------------------------------------------------------


def test_score_table_summary():
    """Print (and optionally save) the full score table for every case.

    Set ``GLASSBOX_V071_SCORES_OUT=<path>`` to also write it to a file.
    """
    import os

    table = _score_table()
    print("\n" + table + "\n")
    out = os.environ.get("GLASSBOX_V071_SCORES_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(table + "\n")
    assert len(SCORES) == 4
    assert len([k for k in CLASS_SCORES if k[0] != "burn only (no fee)"]) == 4
    assert len(BROKEN_REBUILD_SCORES) == 6
