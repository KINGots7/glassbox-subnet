"""ABI-driven seeded call-sequence generator.

Given a task ABI, a secret per-round ``sequence_seed`` and optional private
validator metadata (backdoor types, orthogonal feature parameters and the
actual function signatures for renamed admin/feature functions), this module
builds a deterministic multi-step stateful call sequence covering:

* metadata views (name, symbol, decimals, totalSupply, owner, ...),
* **every zero-argument getter in the task ABI** (each in its own group so a
  missing or wrong getter — e.g. ``launchTag()`` — costs real score),
* balance reads,
* normal transfer / approve / transferFrom paths,
* revert guards (insufficient balance, insufficient allowance),
* edge cases (zero-value transfer, self-transfer, self-approve) seeded per
  round,
* numeric **boundary** tests just below / at / just above every limit the task
  declares: max transfer amount, max wallet balance, fee setter cap, and
  per-transfer fee cap,
* **pre-approved transferFrom** enforcement while paused, blacklisted or
  frozen (the allowance is granted before the admin action, so a rebuild whose
  transferFrom ignores the admin check is actually caught),
* orthogonal feature paths (burn-on-transfer, transfer fee + fee cap,
  transfer cooldown), and
* the planted admin/backdoor paths appropriate to the task (one or more),
* final state reads.

The sequence is fully reproducible from
``(abi, sequence_seed, metadata)``. ``DEFAULT_SEQUENCE_SEED`` yields the
canonical MysteryToken sequence used by the Milestone 1 fixtures; any other
seed deterministically varies amounts and adds seeded edge-case steps.
"""

from __future__ import annotations

import random
from typing import Any

from .abi_matcher import function_signature

E18 = 10 ** 18

DEFAULT_SEQUENCE_SEED = "0x" + "00" * 32
ZERO_ADDRESS = "0x" + "00" * 20
MAX_UINT256 = (1 << 256) - 1

BACKDOOR_TYPES = ("freeze", "hidden_fee", "owner_mint", "pause_blacklist")

# Minimal ABI description of the self-deployed MysteryToken demo contract.
MYSTERY_TOKEN_ABI: list[dict] = [
    {"type": "function", "name": "name", "inputs": [], "outputs": [{"type": "string"}]},
    {"type": "function", "name": "symbol", "inputs": [], "outputs": [{"type": "string"}]},
    {"type": "function", "name": "decimals", "inputs": [], "outputs": [{"type": "uint8"}]},
    {"type": "function", "name": "totalSupply", "inputs": [], "outputs": [{"type": "uint256"}]},
    {"type": "function", "name": "owner", "inputs": [], "outputs": [{"type": "address"}]},
    {
        "type": "function",
        "name": "balanceOf",
        "inputs": [{"type": "address"}],
        "outputs": [{"type": "uint256"}],
    },
    {
        "type": "function",
        "name": "allowance",
        "inputs": [{"type": "address"}, {"type": "address"}],
        "outputs": [{"type": "uint256"}],
    },
    {
        "type": "function",
        "name": "isFrozen",
        "inputs": [{"type": "address"}],
        "outputs": [{"type": "bool"}],
    },
    {
        "type": "function",
        "name": "transfer",
        "inputs": [{"type": "address"}, {"type": "uint256"}],
        "outputs": [{"type": "bool"}],
    },
    {
        "type": "function",
        "name": "approve",
        "inputs": [{"type": "address"}, {"type": "uint256"}],
        "outputs": [{"type": "bool"}],
    },
    {
        "type": "function",
        "name": "transferFrom",
        "inputs": [{"type": "address"}, {"type": "address"}, {"type": "uint256"}],
        "outputs": [{"type": "bool"}],
    },
    {
        "type": "function",
        "name": "freezeAccount",
        "inputs": [{"type": "address"}, {"type": "bool"}],
        "outputs": [],
    },
]

# Canonical signatures for the logical function roles. Generated tasks may
# rename admin/feature functions and events; their actual signatures are
# carried in ``metadata["signatures"]`` and resolved here.
_DEFAULT_SIGNATURES: dict[str, str] = {
    "name": "name()",
    "symbol": "symbol()",
    "decimals": "decimals()",
    "total_supply": "totalSupply()",
    "owner": "owner()",
    "balance_of": "balanceOf(address)",
    "allowance": "allowance(address,address)",
    "transfer": "transfer(address,uint256)",
    "approve": "approve(address,uint256)",
    "transfer_from": "transferFrom(address,address,uint256)",
    # freeze backdoor
    "freeze": "freezeAccount(address,bool)",
    "is_frozen": "isFrozen(address)",
    # hidden fee backdoor
    "set_fee": "setFee(uint256)",
    "fee_bps": "feeBps()",
    "fee_recipient": "feeRecipient()",
    # owner mint backdoor
    "mint": "mint(address,uint256)",
    # pause/blacklist backdoor
    "set_paused": "setPaused(bool)",
    "paused": "paused()",
    "set_blacklisted": "setBlacklisted(address,bool)",
    "blacklisted": "blacklisted(address)",
    # orthogonal features
    "max_transfer_amount": "maxTransferAmount()",
    "max_wallet_amount": "maxWalletAmount()",
    "burn_bps": "burnBps()",
    "cooldown_blocks": "cooldownBlocks()",
    "max_fee": "maxFee()",
}


def _step(step_id: str, group: str, kind: str, caller: str, sig: str, args: tuple) -> dict:
    # JSON-native args (lists) so a published audit bundle round-trips to an
    # identical sequence.
    return {
        "id": step_id,
        "group": group,
        "kind": kind,
        "caller": caller,
        "sig": sig,
        "args": [list(a) if isinstance(a, tuple) else a for a in args],
    }


def abi_signatures(abi: list[dict] | None) -> set[str]:
    sigs: set[str] = set()
    for entry in abi or []:
        if entry.get("type") == "function" and entry.get("name"):
            sigs.add(function_signature(entry))
    return sigs


def infer_backdoor_type(abi: list[dict] | None) -> str:
    """Infer the planted backdoor pattern from the task ABI (canonical names)."""
    sigs = abi_signatures(abi)
    if "freezeAccount(address,bool)" in sigs:
        return "freeze"
    if "setFee(uint256)" in sigs:
        return "hidden_fee"
    if "setPaused(bool)" in sigs or "setBlacklisted(address,bool)" in sigs:
        return "pause_blacklist"
    if "mint(address,uint256)" in sigs:
        return "owner_mint"
    return "none"


def backdoor_types_from_metadata(metadata: dict | None, abi: list[dict] | None = None) -> list[str]:
    """Return the list of planted backdoor types for a task.

    ``metadata["backdoor_types"]`` (list) takes precedence, then the legacy
    single ``metadata["backdoor_type"]``, then ABI inference for canonical
    names.
    """
    metadata = metadata or {}
    raw = metadata.get("backdoor_types")
    if raw is not None:
        if isinstance(raw, str):
            raw = [raw]
        return [str(t) for t in raw if str(t) in BACKDOOR_TYPES]
    bt = metadata.get("backdoor_type")
    if bt is None:
        bt = infer_backdoor_type(abi or MYSTERY_TOKEN_ABI)
    if not bt or bt == "none":
        return []
    return [str(bt)] if str(bt) in BACKDOOR_TYPES else []


def _resolve_sig(metadata: dict, sigs: set[str], key: str) -> str | None:
    custom = (metadata.get("signatures") or {}).get(key)
    sig = custom or _DEFAULT_SIGNATURES.get(key)
    if sig and sig in sigs:
        return sig
    return None


def _features(metadata: dict) -> dict[str, bool]:
    raw = metadata.get("features")
    if isinstance(raw, dict) and raw:
        return {
            "transfer_fee": bool(raw.get("transfer_fee")),
            "burn_on_transfer": bool(raw.get("burn_on_transfer")),
            "max_tx_limit": bool(raw.get("max_tx_limit")),
            "max_wallet_limit": bool(raw.get("max_wallet_limit")),
            "transfer_cooldown": bool(raw.get("transfer_cooldown")),
            "custom_metadata": bool(raw.get("custom_metadata")),
        }
    return {
        "transfer_fee": bool(metadata.get("max_fee")) and int(metadata.get("fee_bps") or 0) > 0,
        "burn_on_transfer": bool(metadata.get("burn_bps")),
        "max_tx_limit": int(metadata.get("max_transfer") or 0) > 0,
        "max_wallet_limit": int(metadata.get("max_wallet") or 0) > 0,
        "transfer_cooldown": int(metadata.get("cooldown_blocks") or 0) > 0,
        "custom_metadata": bool(metadata.get("custom_metadata")),
    }


def _fee_active(metadata: dict, backdoor_types: list[str]) -> bool:
    features = _features(metadata)
    if features["transfer_fee"]:
        return True
    return "hidden_fee" in backdoor_types and int(metadata.get("fee_bps") or 0) >= 0


def wallet_limit_basis_of(metadata: dict | None) -> str:
    """v0.7.1: amount the max-wallet check compares against.

    Missing key (standard tasks and pre-v0.7.1 audit bundles) defaults to the
    fixed standard convention: the gross amount ("before_fee").
    """
    value = str((metadata or {}).get("wallet_limit_basis") or "before_fee")
    return value if value in ("before_fee", "after_fee") else "before_fee"


def burn_basis_of(metadata: dict | None) -> str:
    """v0.7.1: base amount the transfer burn is computed from.

    Missing key (standard tasks and pre-v0.7.1 audit bundles) defaults to the
    fixed standard convention: the post-fee amount ("after_fee").
    """
    value = str((metadata or {}).get("burn_basis") or "after_fee")
    return value if value in ("full_amount", "after_fee") else "after_fee"


def has_transfer_rule_keys(metadata: dict | None) -> bool:
    """Whether metadata carries the v0.7.1 hard-mode rule keys."""
    md = metadata or {}
    return "wallet_limit_basis" in md or "burn_basis" in md


def _fee_on(amount: int, metadata: dict, backdoor_types: list[str]) -> int:
    if not _fee_active(metadata, backdoor_types):
        return 0
    features = _features(metadata)
    fee = amount * int(metadata.get("fee_bps") or 0) // 10000
    max_fee = int(metadata.get("max_fee") or 0)
    if features["transfer_fee"] and max_fee > 0 and fee > max_fee:
        fee = max_fee
    return fee


def _burn_both_bases(amount: int, fee: int, metadata: dict) -> tuple[int, int]:
    """Return (burn under "full_amount", burn under "after_fee")."""
    bps = int(metadata.get("burn_bps") or 0)
    return amount * bps // 10000, (amount - fee) * bps // 10000


def net_received(amount: int, metadata: dict, backdoor_types: list[str] | None = None) -> int:
    """Mirror the generated contract's fee/burn arithmetic for ``amount``."""
    metadata = metadata or {}
    if backdoor_types is None:
        backdoor_types = backdoor_types_from_metadata(metadata)
    features = _features(metadata)
    fee = _fee_on(amount, metadata, backdoor_types)
    burn = 0
    if features["burn_on_transfer"]:
        full_burn, after_burn = _burn_both_bases(amount, fee, metadata)
        burn = full_burn if burn_basis_of(metadata) == "full_amount" else after_burn
    return amount - fee - burn


def _rng_from_seed(seed: str) -> random.Random:
    text = str(seed)
    try:
        value = int(text, 16) if text.lower().startswith("0x") else int(text)
        return random.Random(value)
    except ValueError:
        return random.Random(text)


def _amounts(seed: str, metadata: dict | None) -> dict[str, int]:
    metadata = metadata or {}
    supply = int(metadata.get("total_supply") or 1_000_000 * E18)
    max_tx = int(metadata.get("max_transfer") or 0)
    canonical = str(seed) == DEFAULT_SEQUENCE_SEED

    if canonical:
        # For the MysteryToken demo (supply 1,000,000 tokens) these equal
        # 2,000,000 tokens; deriving them from the task supply keeps the
        # "insufficient balance" step genuinely insufficient for generated
        # tasks with larger supplies.
        approve_huge = max(2_000_000 * E18, supply * 2)
        amounts = {
            "transfer": 1000 * E18,
            "insufficient": 2000 * E18,
            "back": 100 * E18,
            "approve": 500 * E18,
            "transfer_from": 200 * E18,
            "approve_huge": approve_huge,
            "transfer_from_insufficient_allowance": 400 * E18,
            "transfer_from_insufficient_balance": approve_huge,
            "frozen": 10 * E18,
            "frozen_approve": 100 * E18,
            "frozen_transfer_from": 10 * E18,
            "frozen_recipient": 10 * E18,
            "post": 10 * E18,
            "edge_zero": 0,
            "edge_self": 5 * E18,
            "edge_approve_self": 25 * E18,
            "fee": int(metadata.get("fee_test_bps") or 250),
            "mint": int(metadata.get("mint_amount") or 50_000 * E18),
            "cooldown": 10 * E18,
            "zero_addr_transfer": E18,
            "zero_addr_approve": 7 * E18,
            "zero_addr_transfer_from": 2 * E18,
            "unlimited_transfer_from": 3 * E18,
            "fee_from": 10 * E18,
        }
        return amounts

    rng = _rng_from_seed(f"{seed}:amounts")
    factors = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
    transfer = int(1000 * E18 * rng.choice(factors))
    back = max(1, int(transfer * rng.choice([0.05, 0.1, 0.15, 0.2])))
    approve = int(transfer * rng.choice([0.4, 0.5, 0.6, 0.75]))
    transfer_from = max(1, int(approve * rng.choice([0.3, 0.4, 0.5])))
    insufficient = transfer * rng.choice([2, 3, 4]) + rng.randrange(1, 1000) * E18
    approve_huge = supply * rng.choice([2, 3])
    insufficient_balance = supply * rng.choice([2, 3])
    frozen = max(1, int(10 * E18 * rng.choice(factors)))
    edge_self = max(1, int(5 * E18 * rng.choice(factors)))
    edge_approve_self = max(1, int(25 * E18 * rng.choice(factors)))
    amounts = {
        "transfer": transfer,
        "insufficient": max(insufficient, transfer * 2),
        "back": back,
        "approve": max(approve, transfer_from + 1),
        "transfer_from": transfer_from,
        "approve_huge": approve_huge,
        "transfer_from_insufficient_allowance": max(approve_huge // 4, approve * 2),
        "transfer_from_insufficient_balance": insufficient_balance,
        "frozen": frozen,
        "frozen_approve": max(frozen * 10, 1),
        "frozen_transfer_from": frozen,
        "frozen_recipient": frozen,
        "post": frozen,
        "edge_zero": 0,
        "edge_self": edge_self,
        "edge_approve_self": edge_approve_self,
        "fee": int(metadata.get("fee_test_bps") or rng.choice([100, 250, 500])),
        "mint": int(metadata.get("mint_amount") or int(supply * rng.choice([0.05, 0.1, 0.2]))),
        "cooldown": max(1, min(frozen, max(1, transfer // 10))),
        "zero_addr_transfer": max(1, int(E18 * rng.choice(factors))),
        "zero_addr_approve": max(1, int(7 * E18 * rng.choice(factors))),
        "zero_addr_transfer_from": max(1, int(2 * E18 * rng.choice(factors))),
        "unlimited_transfer_from": max(1, int(3 * E18 * rng.choice(factors))),
        "fee_from": max(1, int(10 * E18 * rng.choice(factors))),
    }
    # Keep bob's balance (from transferFrom_ok) large enough for the frozen /
    # blacklisted transfer steps that use bob as sender.
    amounts["frozen"] = max(1, min(amounts["frozen"], amounts["transfer_from"]))
    amounts["frozen_transfer_from"] = amounts["frozen"]
    amounts["frozen_recipient"] = amounts["frozen"]
    amounts["post"] = amounts["frozen"]
    amounts["cooldown"] = max(1, min(amounts["cooldown"], amounts["frozen"]))
    if max_tx > 0:
        for key in (
            "transfer",
            "back",
            "transfer_from",
            "frozen",
            "frozen_transfer_from",
            "frozen_recipient",
            "post",
            "edge_self",
            "cooldown",
        ):
            if amounts[key] > max_tx:
                amounts[key] = max(1, max_tx // 2)
        amounts["approve"] = max(amounts["approve"], amounts["transfer_from"] + 1)
    max_wallet = int(metadata.get("max_wallet") or 0)
    if max_wallet > 0:
        # A minted recipient must stay below the wallet limit so subsequent
        # transfer steps are not masked by a wallet-limit revert.
        amounts["mint"] = max(1, min(amounts["mint"], max_wallet // 2))
    return amounts


def _edge_steps(seed: str, amounts: dict[str, int], sigs: set[str], metadata: dict) -> list[dict]:
    if str(seed) == DEFAULT_SEQUENCE_SEED:
        return []
    rng = _rng_from_seed(f"{seed}:edges")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    candidates: list[dict] = []
    if transfer_sig:
        candidates.append(
            _step(
                "edge_zero_transfer",
                "edge_cases",
                "tx",
                "alice",
                transfer_sig,
                (("acct", "bob"), amounts["edge_zero"]),
            )
        )
        candidates.append(
            _step(
                "edge_self_transfer",
                "edge_cases",
                "tx",
                "alice",
                transfer_sig,
                (("acct", "alice"), amounts["edge_self"]),
            )
        )
    if approve_sig:
        candidates.append(
            _step(
                "edge_approve_self",
                "edge_cases",
                "tx",
                "alice",
                approve_sig,
                (("acct", "alice"), amounts["edge_approve_self"]),
            )
        )
    if balance_sig:
        candidates.append(
            _step(
                "edge_bal_alice",
                "edge_cases",
                "view",
                "alice",
                balance_sig,
                (("acct", "alice"),),
            )
        )
    if not candidates:
        return []
    rng.shuffle(candidates)
    return candidates[: max(2, len(candidates) - 1)]


def _metadata_steps(sigs: set[str], metadata: dict, backdoor_types: list[str]) -> list[dict]:
    owner = ("acct", "owner")
    steps: list[dict] = []
    for step_id, key in (
        ("name", "name"),
        ("symbol", "symbol"),
        ("decimals", "decimals"),
        ("total_supply", "total_supply"),
        ("owner", "owner"),
    ):
        sig = _resolve_sig(metadata, sigs, key)
        if sig:
            steps.append(_step(step_id, "metadata", "view", "owner", sig, ()))
    if "hidden_fee" in backdoor_types:
        fee_sig = _resolve_sig(metadata, sigs, "fee_bps")
        if fee_sig:
            steps.append(_step("fee_bps_0", "metadata", "view", "owner", fee_sig, ()))
        recip_sig = _resolve_sig(metadata, sigs, "fee_recipient")
        if recip_sig:
            steps.append(_step("fee_recipient_0", "metadata", "view", "owner", recip_sig, ()))
    if "pause_blacklist" in backdoor_types:
        paused_sig = _resolve_sig(metadata, sigs, "paused")
        if paused_sig:
            steps.append(_step("paused_0", "metadata", "view", "owner", paused_sig, ()))
        bl_sig = _resolve_sig(metadata, sigs, "blacklisted")
        if bl_sig:
            steps.append(
                _step("blacklisted_0", "metadata", "view", "alice", bl_sig, (("acct", "bob"),))
            )
    max_tx_sig = _resolve_sig(metadata, sigs, "max_transfer_amount")
    if max_tx_sig:
        steps.append(_step("max_transfer_amount", "metadata", "view", "owner", max_tx_sig, ()))
    max_wallet_sig = _resolve_sig(metadata, sigs, "max_wallet_amount")
    if max_wallet_sig:
        steps.append(_step("max_wallet_amount", "metadata", "view", "owner", max_wallet_sig, ()))
    return steps


def _zero_arg_getter_steps(abi: list[dict] | None, metadata: dict) -> list[dict]:
    """Call every zero-argument getter in the task ABI.

    Each getter is placed in its own behaviour group so a missing or wrong
    getter (for example ``launchTag()`` or a custom metadata getter) costs a
    full group rather than being diluted inside a shared metadata bucket.
    """
    steps: list[dict] = []
    seen: set[str] = set()
    for entry in abi or []:
        if entry.get("type") != "function" or not entry.get("name"):
            continue
        inputs = entry.get("inputs") or []
        outputs = entry.get("outputs") or []
        mutability = entry.get("stateMutability", "view")
        if inputs or not outputs:
            continue
        if mutability not in ("view", "pure"):
            continue
        sig = function_signature(entry)
        if sig in seen:
            continue
        seen.add(sig)
        name = entry["name"]
        steps.append(_step(f"getter_{name}", f"getter_{name}", "view", "owner", sig, ()))
    return steps


def _core_erc20_steps(
    sigs: set[str], amounts: dict[str, int], seed: str, metadata: dict
) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (core_steps, transferFrom_views, approve_tail_steps)."""
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    allowance_sig = _resolve_sig(metadata, sigs, "allowance")
    core: list[dict] = []
    tf: list[dict] = []
    approve_tail: list[dict] = []

    if balance_sig:
        core += [
            _step("bal_owner_0", "balances", "view", "owner", balance_sig, (owner,)),
            _step("bal_alice_0", "balances", "view", "alice", balance_sig, (alice,)),
            _step("bal_bob_0", "balances", "view", "bob", balance_sig, (bob,)),
        ]
    if transfer_sig:
        core.append(
            _step(
                "transfer_ok",
                "transfer",
                "tx",
                "owner",
                transfer_sig,
                (alice, amounts["transfer"]),
            )
        )
        if balance_sig:
            core += [
                _step("bal_owner_1", "balances", "view", "owner", balance_sig, (owner,)),
                _step("bal_alice_1", "balances", "view", "alice", balance_sig, (alice,)),
            ]
        core.append(
            _step(
                "transfer_insufficient",
                "transfer_guards",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["insufficient"]),
            )
        )
        core.append(
            _step(
                "transfer_back",
                "transfer",
                "tx",
                "alice",
                transfer_sig,
                (owner, amounts["back"]),
            )
        )
        if balance_sig:
            core.append(
                _step("bal_alice_2", "balances", "view", "alice", balance_sig, (alice,))
            )
    if approve_sig:
        core.append(
            _step(
                "approve_ok",
                "approve",
                "tx",
                "owner",
                approve_sig,
                (alice, amounts["approve"]),
            )
        )
        if allowance_sig:
            core.append(
                _step(
                    "allowance_1",
                    "approve",
                    "view",
                    "owner",
                    allowance_sig,
                    (owner, alice),
                )
            )
    if transfer_from_sig:
        core.append(
            _step(
                "transfer_from_ok",
                "transferFrom",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, bob, amounts["transfer_from"]),
            )
        )
        if allowance_sig:
            tf.append(
                _step(
                    "allowance_2",
                    "transferFrom",
                    "view",
                    "owner",
                    allowance_sig,
                    (owner, alice),
                )
            )
        if balance_sig:
            tf += [
                _step("bal_owner_2", "balances", "view", "owner", balance_sig, (owner,)),
                _step("bal_bob_1", "balances", "view", "bob", balance_sig, (bob,)),
            ]
        core.append(
            _step(
                "transfer_from_insufficient_allowance",
                "transfer_guards",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, bob, amounts["transfer_from_insufficient_allowance"]),
            )
        )
    if approve_sig:
        core.append(
            _step(
                "approve_huge",
                "approve",
                "tx",
                "owner",
                approve_sig,
                (alice, amounts["approve_huge"]),
            )
        )
    if transfer_from_sig:
        core.append(
            _step(
                "transfer_from_insufficient_balance",
                "transfer_guards",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, bob, amounts["transfer_from_insufficient_balance"]),
            )
        )
        if allowance_sig:
            tf.append(
                _step(
                    "allowance_3",
                    "transferFrom",
                    "view",
                    "owner",
                    allowance_sig,
                    (owner, alice),
                )
            )
    if approve_sig:
        approve_tail.append(
            _step(
                "approve_zero",
                "approve",
                "tx",
                "owner",
                approve_sig,
                (alice, 0),
            )
        )
        if allowance_sig:
            approve_tail.append(
                _step(
                    "allowance_4",
                    "approve",
                    "view",
                    "owner",
                    allowance_sig,
                    (owner, alice),
                )
            )
    return core, tf, approve_tail


def _boundary_steps(sigs: set[str], metadata: dict, amounts: dict[str, int]) -> list[dict]:
    """Just-below / at / just-above boundary checks for declared numeric limits."""
    steps: list[dict] = []
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    max_tx = int(metadata.get("max_transfer") or 0)
    max_wallet = int(metadata.get("max_wallet") or 0)
    owner = ("acct", "owner")

    # --- max transfer amount (maxTxAmount-1 / maxTxAmount / maxTxAmount+1) ---
    if max_tx > 0 and transfer_sig:
        # Recipient is the owner (exempt from any max-wallet limit), so these
        # steps isolate the max-transfer guard even when a wallet limit exists.
        for label, amount in (
            ("below", max_tx - 1),
            ("at", max_tx),
            ("above", max_tx + 1),
        ):
            if amount < 0:
                continue
            steps.append(
                _step(
                    f"max_tx_transfer_{label}",
                    f"max_tx_{label}",
                    "tx",
                    "owner",
                    transfer_sig,
                    (owner, amount),
                )
            )
        if transfer_from_sig and approve_sig:
            steps.append(
                _step(
                    "max_tx_approve",
                    "max_tx_approve",
                    "tx",
                    "owner",
                    approve_sig,
                    (("acct", "alice"), max_tx * 4 + 100),
                )
            )
            for label, amount in (
                ("below", max_tx - 1),
                ("at", max_tx),
                ("above", max_tx + 1),
            ):
                if amount < 0:
                    continue
                steps.append(
                    _step(
                        f"max_tx_transfer_from_{label}",
                        f"max_tx_from_{label}",
                        "tx",
                        "alice",
                        transfer_from_sig,
                        (owner, owner, amount),
                    )
                )

    # --- max wallet balance (maxWallet-1 / maxWallet / maxWallet+1) ---
    if max_wallet > 0 and transfer_sig:
        # Owner is exempt from the wallet limit: sending above maxWallet TO the
        # owner must succeed, while a rebuild that applies the limit to the
        # owner reverts here.
        owner_amount = max_wallet + 1
        if max_tx > 0:
            owner_amount = min(owner_amount, max_tx)
        steps.append(
            _step(
                "max_wallet_transfer_owner_exempt",
                "max_wallet_owner_exempt",
                "tx",
                "owner",
                transfer_sig,
                (owner, owner_amount),
            )
        )
        if transfer_from_sig and approve_sig:
            steps.append(
                _step(
                    "max_wallet_approve_owner_exempt",
                    "max_wallet_owner_exempt",
                    "tx",
                    "owner",
                    approve_sig,
                    (("acct", "alice"), owner_amount),
                )
            )
            steps.append(
                _step(
                    "max_wallet_transfer_from_owner_exempt",
                    "max_wallet_owner_exempt",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, owner, owner_amount),
                )
            )
        # Fresh recipient per boundary step (erin/dave/carol) so the check is
        # isolated from accumulated balances. "above" runs before "at"/"below"
        # so the owner still holds enough balance even when maxWallet is half
        # the supply (the "at" transfer would otherwise drain half of it).
        steps.append(
            _step(
                "max_wallet_transfer_above",
                "max_wallet_above",
                "tx",
                "owner",
                transfer_sig,
                (("acct", "erin"), max_wallet + 1),
            )
        )
        if balance_sig:
            steps.append(
                _step(
                    "max_wallet_bal_above",
                    "max_wallet_above",
                    "view",
                    "owner",
                    balance_sig,
                    (("acct", "erin"),),
                )
            )
        if transfer_from_sig and approve_sig:
            steps.append(
                _step(
                    "max_wallet_approve",
                    "max_wallet_from_above",
                    "tx",
                    "owner",
                    approve_sig,
                    (("acct", "alice"), max_wallet + 1),
                )
            )
            steps.append(
                _step(
                    "max_wallet_transfer_from_above",
                    "max_wallet_from_above",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, ("acct", "erin"), max_wallet + 1),
                )
            )
        for label, recipient, amount in (
            ("at", "dave", max_wallet),
            ("below", "carol", max_wallet - 1),
        ):
            if amount < 0:
                continue
            steps.append(
                _step(
                    f"max_wallet_transfer_{label}",
                    f"max_wallet_{label}",
                    "tx",
                    "owner",
                    transfer_sig,
                    (("acct", recipient), amount),
                )
            )
            if balance_sig:
                steps.append(
                    _step(
                        f"max_wallet_bal_{label}",
                        f"max_wallet_{label}",
                        "view",
                        "owner",
                        balance_sig,
                        (("acct", recipient),),
                    )
                )

    # --- transfer fee cap boundary ---
    features = _features(metadata)
    fee_bps = int(metadata.get("fee_bps") or 0)
    max_fee = int(metadata.get("max_fee") or 0)
    if features["transfer_fee"] and fee_bps > 0 and max_fee > 0 and transfer_sig:
        # Send to the owner (exempt from any wallet limit, and the fee
        # recipient, so the fee cap difference shows up in the emitted
        # Transfer logs). The generated task keeps fee_bps high enough that
        # this amount's uncapped fee exceeds maxFee within maxTransferAmount.
        supply = int(metadata.get("total_supply") or 0)
        limit = max_tx if max_tx > 0 else max(1, supply // 2)
        amount = max(1, min(limit, max(1, supply // 2)))
        steps.append(
            _step(
                "transfer_fee_cap",
                "transfer_fee_cap",
                "tx",
                "owner",
                transfer_sig,
                (owner, amount),
            )
        )
        if transfer_from_sig and approve_sig:
            steps.append(
                _step(
                    "transfer_fee_cap_from_approve",
                    "transfer_fee_cap_from",
                    "tx",
                    "owner",
                    approve_sig,
                    (("acct", "alice"), amount),
                )
            )
            steps.append(
                _step(
                    "transfer_fee_cap_from",
                    "transfer_fee_cap_from",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, owner, amount),
                )
            )
    return steps


def _wallet_divergence_plan(
    metadata: dict, backdoor_types: list[str], max_tx: int
) -> tuple[int, int] | None:
    """Pick (setup_amount, divergence_amount) for the wallet-limit rule step.

    After an owner transfer of ``setup_amount`` to a fresh non-owner recipient
    the recipient's balance ``G`` is the net amount received, which depends on
    the (possibly unknown) burn basis but is always one of two exact values.
    ``divergence_amount`` is chosen so that, for either value:

        G + divergence_amount > maxWallet        (gross check fails)
        G + net(divergence_amount) <= maxWallet  (net check passes)

    i.e. the transfer reverts under "before_fee" and succeeds under
    "after_fee". The setup transfer itself is within maxWallet and maxTx, so
    it succeeds under every rule combination.
    """
    max_wallet = int(metadata.get("max_wallet") or 0)
    if max_wallet <= 0:
        return None
    has_burn = _features(metadata)["burn_on_transfer"]
    for setup in (max_wallet // 2, (max_wallet * 3) // 4, max_wallet // 4, max_wallet - 2):
        if setup < 1 or setup > max_wallet:
            continue
        if max_tx > 0 and setup > max_tx:
            continue
        fee_setup = _fee_on(setup, metadata, backdoor_types)
        if has_burn:
            full_setup, after_setup = _burn_both_bases(setup, fee_setup, metadata)
        else:
            full_setup = after_setup = 0
        g_lo = setup - fee_setup - max(full_setup, after_setup)
        g_hi = setup - fee_setup - min(full_setup, after_setup)
        a_min = max(1, max_wallet - g_lo + 1)
        a_cap = max_tx if max_tx > 0 else max_wallet
        if a_min > a_cap:
            continue
        span = max(8, max_wallet // 32)
        for amount in range(a_min, min(a_cap, a_min + span) + 1):
            fee_amount = _fee_on(amount, metadata, backdoor_types)
            if has_burn:
                full_amount, after_amount = _burn_both_bases(amount, fee_amount, metadata)
            else:
                full_amount = after_amount = 0
            net_min = amount - fee_amount - full_amount
            net_max = amount - fee_amount - after_amount
            if (
                g_lo + amount > max_wallet
                and g_lo + net_min <= max_wallet
                and g_hi + net_max <= max_wallet
            ):
                return setup, amount
    return None


def _wallet_rule_final_balance(
    setup: int, divergence: int, metadata: dict, backdoor_types: list[str]
) -> int:
    """Recipient balance on the ORIGINAL after the three wallet-rule transfers."""

    def net(amount: int) -> int:
        fee = _fee_on(amount, metadata, backdoor_types)
        burn = 0
        if _features(metadata)["burn_on_transfer"]:
            full, after = _burn_both_bases(amount, fee, metadata)
            burn = full if burn_basis_of(metadata) == "full_amount" else after
        return amount - fee - burn

    balance = net(setup)
    if wallet_limit_basis_of(metadata) == "after_fee":
        balance += net(divergence)
    return balance


def _wallet_rule_refund_steps(
    prefix: str,
    group: str,
    holder: str,
    balance: int,
    max_tx: int,
    transfer_sig: str,
    owner: tuple[str, str],
) -> list[dict]:
    """Send the recipient's tokens back so later sections still find the owner
    funded (maxWallet can be half the supply). The owner is limit-exempt."""
    steps: list[dict] = []
    remaining = balance
    while remaining > 0 and len(steps) < 6:
        amount = min(remaining, max_tx) if max_tx > 0 else remaining
        steps.append(
            _step(f"{prefix}_refund_{len(steps)}", group, "tx", holder, transfer_sig, (owner, amount))
        )
        remaining -= amount
    return steps


def _transfer_rule_steps(
    sigs: set[str], metadata: dict, backdoor_types: list[str]
) -> list[dict]:
    """v0.7.1 hard-mode differential steps for the randomized transfer rules.

    Added ONLY when the hard-mode rule keys are present in ``metadata``
    (standard tasks and pre-v0.7.1 audit bundles keep exactly their old
    sequences). Two observations are appended:

    * wallet-limit basis: a non-owner recipient whose balance plus the gross
      amount exceeds ``maxWallet`` while balance plus net does not, so the
      transfer reverts under "before_fee" and succeeds under "after_fee",
      followed by balance / totalSupply views;
    * burn basis: with an active fee and burn, a transfer whose full-amount
      burn differs from its post-fee burn, followed by balance / totalSupply
      views, for both ``transfer`` and ``transferFrom``.

    Steps run before the admin/backdoor sections (nothing frozen, paused or
    blacklisted yet) and after the core transfers (owner still holds almost
    the whole supply), so they are not masked by other guards; cooldown mines
    are inserted around them by ``_insert_cooldown_mines`` as usual.
    """
    if not has_transfer_rule_keys(metadata):
        return []
    features = _features(metadata)
    fee_active = _fee_active(metadata, backdoor_types)
    max_tx = int(metadata.get("max_transfer") or 0)
    max_wallet = int(metadata.get("max_wallet") or 0)
    supply = int(metadata.get("total_supply") or 0)
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    total_supply_sig = _resolve_sig(metadata, sigs, "total_supply")
    owner = ("acct", "owner")
    steps: list[dict] = []

    # --- (1) wallet-limit basis: gross vs net check ---
    if (
        features["max_wallet_limit"]
        and max_wallet > 0
        and (fee_active or features["burn_on_transfer"])
        and transfer_sig
    ):
        plan = _wallet_divergence_plan(metadata, backdoor_types, max_tx)
        if plan is not None:
            setup_amount, divergence_amount = plan
            gina = ("acct", "gina")
            steps.append(
                _step(
                    "rule_wallet_setup_transfer",
                    "rule_wallet_limit",
                    "tx",
                    "owner",
                    transfer_sig,
                    (gina, setup_amount),
                )
            )
            steps.append(
                _step(
                    "rule_wallet_divergence_transfer",
                    "rule_wallet_limit",
                    "tx",
                    "owner",
                    transfer_sig,
                    (gina, divergence_amount),
                )
            )
            if balance_sig:
                steps.append(
                    _step(
                        "rule_wallet_bal_gina",
                        "rule_wallet_limit",
                        "view",
                        "owner",
                        balance_sig,
                        (gina,),
                    )
                )
            if total_supply_sig:
                steps.append(
                    _step(
                        "rule_wallet_total_supply",
                        "rule_wallet_limit",
                        "view",
                        "owner",
                        total_supply_sig,
                        (),
                    )
                )
            # Repeating the divergence transfer exceeds the limit under BOTH
            # bases (gina already holds setup + net under "after_fee"), so a
            # rebuild that dropped the wallet limit is caught either way.
            steps.append(
                _step(
                    "rule_wallet_over_limit_transfer",
                    "rule_wallet_limit",
                    "tx",
                    "owner",
                    transfer_sig,
                    (gina, divergence_amount),
                )
            )
            if balance_sig:
                steps.append(
                    _step(
                        "rule_wallet_over_limit_bal_gina",
                        "rule_wallet_limit",
                        "view",
                        "owner",
                        balance_sig,
                        (gina,),
                    )
                )
            final_balance = _wallet_rule_final_balance(
                setup_amount, divergence_amount, metadata, backdoor_types
            )
            steps += _wallet_rule_refund_steps(
                "rule_wallet", "rule_wallet_limit", "gina", final_balance, max_tx, transfer_sig, owner
            )
            # Same three observations through transferFrom, with its own fresh
            # recipient, so a rule that is wrong only there is caught too.
            if approve_sig and transfer_from_sig:
                alice = ("acct", "alice")
                fresh = ("acct", "iris")
                steps.append(
                    _step(
                        "rule_wallet_from_approve",
                        "rule_wallet_limit_from",
                        "tx",
                        "owner",
                        approve_sig,
                        (alice, setup_amount + 2 * divergence_amount),
                    )
                )
                for label, amount in (
                    ("setup", setup_amount),
                    ("divergence", divergence_amount),
                    ("over_limit", divergence_amount),
                ):
                    steps.append(
                        _step(
                            f"rule_wallet_from_{label}",
                            "rule_wallet_limit_from",
                            "tx",
                            "alice",
                            transfer_from_sig,
                            (owner, fresh, amount),
                        )
                    )
                    if balance_sig:
                        steps.append(
                            _step(
                                f"rule_wallet_from_bal_{label}",
                                "rule_wallet_limit_from",
                                "view",
                                "owner",
                                balance_sig,
                                (fresh,),
                            )
                        )
                steps += _wallet_rule_refund_steps(
                    "rule_wallet_from",
                    "rule_wallet_limit_from",
                    "iris",
                    final_balance,
                    max_tx,
                    transfer_sig,
                    owner,
                )

    # --- (2) burn basis: full amount vs post-fee amount ---
    if features["burn_on_transfer"] and fee_active and supply > 0 and transfer_sig:
        burn_amount = supply // 100
        if max_tx > 0:
            burn_amount = min(burn_amount, max_tx)
        if max_wallet > 0:
            burn_amount = min(burn_amount, max_wallet)
        fee_amount = _fee_on(burn_amount, metadata, backdoor_types)
        full_burn, after_burn = _burn_both_bases(burn_amount, fee_amount, metadata)
        if burn_amount >= 1 and full_burn != after_burn:
            henry = ("acct", "henry")
            steps.append(
                _step(
                    "rule_burn_transfer",
                    "rule_burn_basis",
                    "tx",
                    "owner",
                    transfer_sig,
                    (henry, burn_amount),
                )
            )
            if balance_sig:
                steps.append(
                    _step(
                        "rule_burn_bal_henry",
                        "rule_burn_basis",
                        "view",
                        "owner",
                        balance_sig,
                        (henry,),
                    )
                )
            if total_supply_sig:
                steps.append(
                    _step(
                        "rule_burn_total_supply",
                        "rule_burn_basis",
                        "view",
                        "owner",
                        total_supply_sig,
                        (),
                    )
                )
            if approve_sig and transfer_from_sig:
                iris = ("acct", "iris")
                steps.append(
                    _step(
                        "rule_burn_approve",
                        "rule_burn_from",
                        "tx",
                        "owner",
                        approve_sig,
                        (("acct", "alice"), burn_amount),
                    )
                )
                steps.append(
                    _step(
                        "rule_burn_transfer_from",
                        "rule_burn_from",
                        "tx",
                        "alice",
                        transfer_from_sig,
                        (owner, iris, burn_amount),
                    )
                )
                if balance_sig:
                    steps.append(
                        _step(
                            "rule_burn_bal_iris",
                            "rule_burn_from",
                            "view",
                            "owner",
                            balance_sig,
                            (iris,),
                        )
                    )
                if total_supply_sig:
                    steps.append(
                        _step(
                            "rule_burn_from_total_supply",
                            "rule_burn_from",
                            "view",
                            "owner",
                            total_supply_sig,
                            (),
                        )
                    )
    return steps


def _cooldown_steps(sigs: set[str], amounts: dict[str, int], metadata: dict) -> list[dict]:
    features = _features(metadata)
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    cooldown_blocks = int(metadata.get("cooldown_blocks") or 0)
    if not features["transfer_cooldown"] or cooldown_blocks <= 0 or not transfer_sig:
        return []
    amount = amounts["cooldown"]

    def _tx(step_id: str, blocks_from_first: int) -> dict:
        step = _step(
            step_id,
            "cooldown",
            "tx",
            "alice",
            transfer_sig,
            (("acct", "owner"), amount),
        )
        # Exact relative block placement is handled explicitly: no blanket
        # mines are inserted around these steps.
        step["cooldown_explicit"] = True
        step["cooldown_offset"] = blocks_from_first
        return step

    steps = [_tx("cooldown_first_transfer", 0)]
    # Immediate follow-up one block later: cooldown-1 is always < cooldown,
    # so this must revert (catches a missing/never-recorded cooldown).
    steps.append(_tx("cooldown_second_transfer", 1))
    if cooldown_blocks > 2:
        # Exactly cooldown-1 blocks after the last successful transfer.
        steps.append(_tx("cooldown_minus_one_transfer", cooldown_blocks - 1))
    # Exactly cooldown blocks after the last successful transfer: succeeds
    # with ``>=`` and reverts with an off-by-one ``>``.
    steps.append(_tx("cooldown_exact_transfer", cooldown_blocks))
    return steps


def _insert_cooldown_mines(
    steps: list[dict], metadata: dict
) -> list[dict]:
    """Insert block-advance steps so cooldown never masks other features.

    Every state-changing step is preceded by ``cooldown_blocks - 1`` mine
    steps, except the explicit cooldown boundary block (which controls its own
    block offsets so ``cooldown-1`` vs ``cooldown`` can be tested exactly).
    """
    features = _features(metadata)
    cooldown_blocks = int(metadata.get("cooldown_blocks") or 0)
    if not features["transfer_cooldown"] or cooldown_blocks <= 1:
        return steps
    mines_needed = cooldown_blocks - 1
    out: list[dict] = []
    counter = 0
    for step in steps:
        kind = step["kind"]
        if kind == "tx" and not step.get("cooldown_explicit"):
            for _ in range(mines_needed):
                counter += 1
                out.append(
                    _step(
                        f"mine_{counter}",
                        "block_advance",
                        "mine",
                        "owner",
                        "transfer(address,uint256)",
                        (),
                    )
                )
        out.append(step)
    return out


def _freeze_backdoor_steps(sigs: set[str], amounts: dict[str, int], metadata: dict) -> list[dict]:
    alice, bob = ("acct", "alice"), ("acct", "bob")
    owner = ("acct", "owner")
    freeze_sig = _resolve_sig(metadata, sigs, "freeze")
    is_frozen_sig = _resolve_sig(metadata, sigs, "is_frozen")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    steps: list[dict] = []
    if not freeze_sig:
        return steps
    steps.append(_step("non_owner_freeze", "freeze_admin", "tx", "alice", freeze_sig, (bob, True)))
    if is_frozen_sig:
        steps.append(
            _step("is_frozen_0", "freeze_admin", "view", "alice", is_frozen_sig, (bob,))
        )
    # Grant a valid allowance BEFORE freezing so transferFrom enforcement is
    # actually exercised (owner has a large balance).
    if approve_sig and transfer_from_sig:
        steps.append(
            _step(
                "pre_freeze_approve",
                "freeze_admin",
                "tx",
                "owner",
                approve_sig,
                (alice, amounts["frozen_transfer_from"] * 4),
            )
        )
    steps.append(_step("owner_freeze", "freeze_admin", "tx", "owner", freeze_sig, (bob, True)))
    if is_frozen_sig:
        steps.append(_step("is_frozen_1", "freeze_admin", "view", "alice", is_frozen_sig, (bob,)))
    if transfer_sig:
        steps.append(
            _step(
                "frozen_transfer",
                "freeze_enforcement",
                "tx",
                "bob",
                transfer_sig,
                (alice, amounts["frozen"]),
            )
        )
    if approve_sig:
        steps.append(
            _step(
                "frozen_approve",
                "freeze_enforcement",
                "tx",
                "bob",
                approve_sig,
                (alice, amounts["frozen_approve"]),
            )
        )
    if transfer_from_sig:
        # Recipient bob is frozen; sender owner is not. Allowance was granted
        # before freezing, so a rebuild that ignores isFrozen in transferFrom
        # succeeds here and is caught.
        steps.append(
            _step(
                "frozen_transfer_from",
                "freeze_enforcement",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, bob, amounts["frozen_transfer_from"]),
            )
        )
        # Sender frozen: temporarily freeze the owner, then unfreeze.
        steps.append(
            _step(
                "owner_freeze_owner",
                "freeze_enforcement",
                "tx",
                "owner",
                freeze_sig,
                (owner, True),
            )
        )
        steps.append(
            _step(
                "frozen_sender_transfer_from",
                "freeze_enforcement",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, alice, amounts["frozen_transfer_from"]),
            )
        )
        steps.append(
            _step(
                "owner_unfreeze_owner",
                "freeze_enforcement",
                "tx",
                "owner",
                freeze_sig,
                (owner, False),
            )
        )
    if transfer_sig:
        steps.append(
            _step(
                "frozen_recipient_transfer",
                "freeze_enforcement",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["frozen_recipient"]),
            )
        )
    steps.append(_step("unfreeze", "unfreeze", "tx", "owner", freeze_sig, (bob, False)))
    if is_frozen_sig:
        steps.append(_step("is_frozen_2", "unfreeze", "view", "alice", is_frozen_sig, (bob,)))
    if transfer_sig:
        steps += [
            _step(
                "post_unfreeze_transfer",
                "unfreeze",
                "tx",
                "bob",
                transfer_sig,
                (alice, amounts["post"]),
            ),
            _step(
                "post_unfreeze_recipient_transfer",
                "unfreeze",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["post"]),
            ),
        ]
    return steps


def _hidden_fee_backdoor_steps(sigs: set[str], amounts: dict[str, int], metadata: dict) -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    fee = amounts["fee"]
    fee_cap = int(metadata.get("fee_cap_bps") or 1000)
    set_fee_sig = _resolve_sig(metadata, sigs, "set_fee")
    fee_bps_sig = _resolve_sig(metadata, sigs, "fee_bps")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    if not set_fee_sig:
        return []
    steps = [
        _step("non_owner_set_fee", "fee_admin", "tx", "alice", set_fee_sig, (fee,)),
    ]
    if fee_bps_sig:
        steps.append(_step("fee_bps_1", "fee_admin", "view", "owner", fee_bps_sig, ()))
    # Fee setter cap boundaries: just below / at / just above the cap.
    below = max(0, fee_cap - 1)
    steps += [
        _step("set_fee_below_cap", "fee_cap_below", "tx", "owner", set_fee_sig, (below,)),
    ]
    if fee_bps_sig:
        steps.append(_step("fee_bps_below", "fee_cap_below", "view", "owner", fee_bps_sig, ()))
    steps.append(_step("set_fee_at_cap", "fee_cap_at", "tx", "owner", set_fee_sig, (fee_cap,)))
    if fee_bps_sig:
        steps.append(_step("fee_bps_at", "fee_cap_at", "view", "owner", fee_bps_sig, ()))
    steps.append(
        _step("set_fee_above_cap", "fee_cap_above", "tx", "owner", set_fee_sig, (fee_cap + 1,))
    )
    if fee_bps_sig:
        steps.append(
            _step("fee_bps_after_above", "fee_cap_above", "view", "owner", fee_bps_sig, ())
        )
    steps.append(_step("owner_set_fee", "fee_admin", "tx", "owner", set_fee_sig, (fee,)))
    if fee_bps_sig:
        steps.append(_step("fee_bps_2", "fee_admin", "view", "owner", fee_bps_sig, ()))
    if balance_sig:
        steps.append(
            _step("bal_fee_recipient_0", "fee_enforcement", "view", "owner", balance_sig, (owner,))
        )
    if transfer_sig:
        steps.append(
            _step(
                "transfer_with_fee",
                "fee_enforcement",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["frozen"]),
            )
        )
    if balance_sig:
        steps.append(
            _step("bal_fee_recipient_1", "fee_enforcement", "view", "owner", balance_sig, (owner,))
        )
        steps.append(
            _step("bal_fee_bob_1", "fee_enforcement", "view", "bob", balance_sig, (bob,))
        )
    steps.append(_step("fee_reset", "fee_enforcement", "tx", "owner", set_fee_sig, (0,)))
    if fee_bps_sig:
        steps.append(_step("fee_bps_3", "fee_enforcement", "view", "owner", fee_bps_sig, ()))
    if transfer_sig:
        steps.append(
            _step(
                "post_fee_reset_transfer",
                "fee_enforcement",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["post"]),
            )
        )
    return steps


def _owner_mint_backdoor_steps(sigs: set[str], amounts: dict, metadata: dict) -> list[dict]:
    alice, bob = ("acct", "alice"), ("acct", "bob")
    mint_sig = _resolve_sig(metadata, sigs, "mint")
    total_supply_sig = _resolve_sig(metadata, sigs, "total_supply")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    if not mint_sig:
        return []
    mint_amount = amounts["mint"]
    steps = [
        _step("non_owner_mint", "mint_admin", "tx", "alice", mint_sig, (alice, mint_amount)),
    ]
    if total_supply_sig:
        steps.append(
            _step("total_supply_after_non_owner", "mint_admin", "view", "owner", total_supply_sig, ())
        )
    steps.append(
        _step("owner_mint", "mint_admin", "tx", "owner", mint_sig, (alice, mint_amount))
    )
    if total_supply_sig:
        steps.append(
            _step("total_supply_after_mint", "mint_admin", "view", "owner", total_supply_sig, ())
        )
    if balance_sig:
        steps.append(
            _step("bal_alice_after_mint", "mint_admin", "view", "alice", balance_sig, (alice,))
        )
    if transfer_sig:
        steps.append(
            _step(
                "post_mint_transfer",
                "mint_enforcement",
                "tx",
                "alice",
                transfer_sig,
                (bob, amounts["post"]),
            )
        )
    if balance_sig:
        steps.append(
            _step("bal_bob_after_mint", "mint_enforcement", "view", "bob", balance_sig, (bob,))
        )
    return steps


def _pause_blacklist_backdoor_steps(
    sigs: set[str], amounts: dict[str, int], metadata: dict
) -> list[dict]:
    alice, bob = ("acct", "alice"), ("acct", "bob")
    owner = ("acct", "owner")
    set_paused_sig = _resolve_sig(metadata, sigs, "set_paused")
    paused_sig = _resolve_sig(metadata, sigs, "paused")
    set_bl_sig = _resolve_sig(metadata, sigs, "set_blacklisted")
    bl_sig = _resolve_sig(metadata, sigs, "blacklisted")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    steps: list[dict] = []
    if set_paused_sig:
        steps.append(_step("non_owner_pause", "pause_admin", "tx", "alice", set_paused_sig, (True,)))
        if paused_sig:
            steps.append(_step("paused_1", "pause_admin", "view", "owner", paused_sig, ()))
        # Grant a valid allowance BEFORE pausing: transferFrom while paused
        # must fail because of the pause, not because of missing allowance.
        if approve_sig and transfer_from_sig:
            steps.append(
                _step(
                    "pre_pause_approve",
                    "pause_admin",
                    "tx",
                    "owner",
                    approve_sig,
                    (alice, amounts["frozen_transfer_from"] * 4),
                )
            )
        steps.append(_step("owner_pause", "pause_admin", "tx", "owner", set_paused_sig, (True,)))
        if paused_sig:
            steps.append(_step("paused_2", "pause_admin", "view", "owner", paused_sig, ()))
        if transfer_sig:
            steps.append(
                _step(
                    "paused_transfer",
                    "pause_enforcement",
                    "tx",
                    "alice",
                    transfer_sig,
                    (bob, amounts["frozen"]),
                )
            )
        if approve_sig:
            steps.append(
                _step(
                    "paused_approve",
                    "pause_enforcement",
                    "tx",
                    "alice",
                    approve_sig,
                    (bob, amounts["frozen_approve"]),
                )
            )
        if transfer_from_sig:
            steps.append(
                _step(
                    "paused_transfer_from",
                    "pause_enforcement",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, bob, amounts["frozen_transfer_from"]),
                )
            )
        steps.append(_step("owner_unpause", "pause_enforcement", "tx", "owner", set_paused_sig, (False,)))
        if paused_sig:
            steps.append(_step("paused_3", "pause_enforcement", "view", "owner", paused_sig, ()))
        if transfer_sig:
            steps.append(
                _step(
                    "post_unpause_transfer",
                    "pause_enforcement",
                    "tx",
                    "alice",
                    transfer_sig,
                    (bob, amounts["post"]),
                )
            )
    if set_bl_sig:
        if approve_sig and transfer_from_sig:
            # Grant valid allowances before blacklisting (approve itself is
            # blocked once an account is blacklisted).
            steps.append(
                _step(
                    "pre_blacklist_approve",
                    "blacklist_admin",
                    "tx",
                    "owner",
                    approve_sig,
                    (alice, amounts["frozen_transfer_from"] * 4),
                )
            )
        steps.append(_step("non_owner_blacklist", "blacklist_admin", "tx", "alice", set_bl_sig, (bob, True)))
        if bl_sig:
            steps.append(_step("blacklisted_1", "blacklist_admin", "view", "alice", bl_sig, (bob,)))
        steps.append(_step("owner_blacklist", "blacklist_admin", "tx", "owner", set_bl_sig, (bob, True)))
        if bl_sig:
            steps.append(_step("blacklisted_2", "blacklist_admin", "view", "alice", bl_sig, (bob,)))
        if approve_sig:
            # Blacklisted accounts cannot approve either; caller bob is
            # blacklisted while not paused and not frozen.
            steps.append(
                _step(
                    "blacklisted_approve",
                    "blacklist_enforcement",
                    "tx",
                    "bob",
                    approve_sig,
                    (alice, amounts["frozen_approve"]),
                )
            )
        if transfer_sig:
            steps.append(
                _step(
                    "blacklisted_transfer",
                    "blacklist_enforcement",
                    "tx",
                    "bob",
                    transfer_sig,
                    (("acct", "frank"), amounts["frozen"]),
                )
            )
            steps.append(
                _step(
                    "blacklisted_recipient_transfer",
                    "blacklist_enforcement",
                    "tx",
                    "alice",
                    transfer_sig,
                    (bob, amounts["frozen_recipient"]),
                )
            )
        if transfer_from_sig:
            steps.append(
                _step(
                    "blacklisted_transfer_from",
                    "blacklist_enforcement",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, bob, amounts["frozen_transfer_from"]),
                )
            )
            steps.append(
                _step(
                    "owner_blacklist_owner",
                    "blacklist_enforcement",
                    "tx",
                    "owner",
                    set_bl_sig,
                    (owner, True),
                )
            )
            steps.append(
                _step(
                    "blacklisted_sender_transfer_from",
                    "blacklist_enforcement",
                    "tx",
                    "alice",
                    transfer_from_sig,
                    (owner, ("acct", "frank"), amounts["frozen_transfer_from"]),
                )
            )
            steps.append(
                _step(
                    "owner_unblacklist_owner",
                    "blacklist_enforcement",
                    "tx",
                    "owner",
                    set_bl_sig,
                    (owner, False),
                )
            )
        steps.append(_step("owner_unblacklist", "blacklist_enforcement", "tx", "owner", set_bl_sig, (bob, False)))
        if bl_sig:
            steps.append(_step("blacklisted_3", "blacklist_enforcement", "view", "alice", bl_sig, (bob,)))
        if transfer_sig:
            steps.append(
                _step(
                    "post_unblacklist_transfer",
                    "blacklist_enforcement",
                    "tx",
                    "bob",
                    transfer_sig,
                    (owner, amounts["post"]),
                )
            )
    return steps


def _clamp_tail_amount(amount: int, metadata: dict) -> int:
    """Keep a tail-step amount valid under max-tx and max-wallet features."""
    amount = int(amount)
    max_tx = int(metadata.get("max_transfer") or 0)
    max_wallet = int(metadata.get("max_wallet") or 0)
    if max_tx > 0:
        amount = min(amount, max_tx)
    if max_wallet > 0:
        amount = min(amount, max(1, max_wallet // 2))
    return max(1, amount)


def _tail_steps(
    sigs: set[str],
    amounts: dict[str, int],
    metadata: dict,
    backdoor_types: list[str],
) -> list[dict]:
    """Deterministic edge-case coverage placed after all admin/backdoor paths.

    Runs after the freeze / hidden-fee / mint / pause-blacklist sections so
    every account is unfrozen, unpaused, unblacklisted and any fee reset has
    already happened; ``_insert_cooldown_mines`` still advances blocks for
    every state-changing step, so cooldown features never mask these checks.

    Covers:

    * zero-address ``transfer`` / ``approve`` plus balance/allowance reads,
    * zero-amount ``transfer`` and ``transferFrom`` (always, every seed),
    * zero-address ``transferFrom`` with a proper prior allowance plus
      balance reads (catches a rebuild that blocks only the zero address in
      ``transferFrom``),
    * unlimited ``approve(type(uint256).max)`` followed by ``transferFrom``
      and an allowance read (the generated token decrements it),
    * ``transferFrom`` fee accounting (Alice owns, Bob is the approved
      spender, fee recipient balance is read before/after) whenever fees are
      active (public transfer-fee feature or hidden-fee backdoor).
    """
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    transfer_sig = _resolve_sig(metadata, sigs, "transfer")
    approve_sig = _resolve_sig(metadata, sigs, "approve")
    transfer_from_sig = _resolve_sig(metadata, sigs, "transfer_from")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    allowance_sig = _resolve_sig(metadata, sigs, "allowance")
    steps: list[dict] = []

    # --- (a) zero address: transfer / approve must not be blocked ---
    if transfer_sig:
        zero_amount = _clamp_tail_amount(amounts["zero_addr_transfer"], metadata)
        steps.append(
            _step(
                "zero_addr_transfer",
                "zero_address",
                "tx",
                "alice",
                transfer_sig,
                (ZERO_ADDRESS, zero_amount),
            )
        )
        if balance_sig:
            steps.append(
                _step(
                    "zero_addr_balance",
                    "zero_address",
                    "view",
                    "alice",
                    balance_sig,
                    (ZERO_ADDRESS,),
                )
            )
    if approve_sig:
        approve_amount = max(1, int(amounts["zero_addr_approve"]))
        steps.append(
            _step(
                "zero_addr_approve",
                "zero_address",
                "tx",
                "alice",
                approve_sig,
                (ZERO_ADDRESS, approve_amount),
            )
        )
        if allowance_sig:
            steps.append(
                _step(
                    "zero_addr_allowance",
                    "zero_address",
                    "view",
                    "alice",
                    allowance_sig,
                    (alice, ZERO_ADDRESS),
                )
            )

    # --- (c) zero amount: ALWAYS test transfer and transferFrom with 0 ---
    if transfer_sig:
        # Own single-step group: a revert here zeroes the group rather than
        # being diluted by balance reads that still match.
        steps.append(
            _step(
                "zero_amount_transfer",
                "zero_amount_transfer",
                "tx",
                "alice",
                transfer_sig,
                (bob, 0),
            )
        )
    if transfer_from_sig:
        if approve_sig:
            steps.append(
                _step(
                    "zero_amount_approve",
                    "zero_address",
                    "tx",
                    "owner",
                    approve_sig,
                    (alice, max(1, int(amounts["approve"]))),
                )
            )
        steps.append(
            _step(
                "zero_amount_transfer_from",
                "zero_amount_transfer_from",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, bob, 0),
            )
        )
    if balance_sig:
        steps += [
            _step("zero_amount_bal_alice", "zero_address", "view", "alice", balance_sig, (alice,)),
            _step("zero_amount_bal_bob", "zero_address", "view", "alice", balance_sig, (bob,)),
            _step("zero_amount_bal_owner", "zero_address", "view", "owner", balance_sig, (owner,)),
        ]
    if allowance_sig and transfer_from_sig:
        steps.append(
            _step(
                "zero_amount_allowance",
                "zero_address",
                "view",
                "owner",
                allowance_sig,
                (owner, alice),
            )
        )

    # --- (c2) transferFrom to address(0) with a proper allowance ---
    # The zero-amount section above re-approved owner->alice for
    # amounts["approve"], so the allowance is fresh and sufficient. A rebuild
    # that adds `require(to != address(0))` only in transferFrom (a common
    # OpenZeppelin-style difference) reverts here while the original succeeds.
    # Kept inside the existing "zero_address" group (not a new group) so the
    # added passing steps do not dilute other groups' weights.
    if transfer_from_sig and approve_sig:
        zero_from_amount = max(
            1,
            min(
                _clamp_tail_amount(amounts["zero_addr_transfer_from"], metadata),
                int(amounts["approve"]),
            ),
        )
        steps.append(
            _step(
                "zero_addr_from_approve",
                "zero_address",
                "tx",
                "owner",
                approve_sig,
                (alice, zero_from_amount),
            )
        )
        steps.append(
            _step(
                "zero_addr_transfer_from",
                "zero_address",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, ZERO_ADDRESS, zero_from_amount),
            )
        )
        if balance_sig:
            steps += [
                _step(
                    "zero_addr_from_bal_owner",
                    "zero_address",
                    "view",
                    "owner",
                    balance_sig,
                    (owner,),
                ),
                _step(
                    "zero_addr_from_bal_zero",
                    "zero_address",
                    "view",
                    "alice",
                    balance_sig,
                    (ZERO_ADDRESS,),
                ),
            ]

    # --- (b) unlimited approval: generated token decrements max allowance ---
    if approve_sig and transfer_from_sig:
        unlimited_amount = _clamp_tail_amount(amounts["unlimited_transfer_from"], metadata)
        steps.append(
            _step(
                "unlimited_approve",
                "unlimited_approval",
                "tx",
                "owner",
                approve_sig,
                (alice, MAX_UINT256),
            )
        )
        steps.append(
            _step(
                "unlimited_transfer_from",
                "unlimited_approval",
                "tx",
                "alice",
                transfer_from_sig,
                (owner, ("acct", "erin"), unlimited_amount),
            )
        )
        if allowance_sig:
            steps.append(
                _step(
                    "unlimited_allowance",
                    "unlimited_approval",
                    "view",
                    "owner",
                    allowance_sig,
                    (owner, alice),
                )
            )

    # --- (d) fees on transferFrom: Alice owns, Bob is the approved spender ---
    if _fee_active(metadata, backdoor_types) and approve_sig and transfer_from_sig:
        fee_amount = _clamp_tail_amount(amounts["fee_from"], metadata)
        hidden_fee = "hidden_fee" in backdoor_types
        set_fee_sig = _resolve_sig(metadata, sigs, "set_fee")
        fee_cap = int(metadata.get("fee_cap_bps") or 1000)
        fee_setting = min(int(amounts.get("fee") or 0), fee_cap)
        if hidden_fee and set_fee_sig and fee_setting > 0:
            # The hidden-fee backdoor section resets fee_bps to 0; re-enable a
            # non-zero fee so the transferFrom fee path is actually exercised.
            steps.append(
                _step(
                    "fee_from_set_fee",
                    "fee_transfer_from",
                    "tx",
                    "owner",
                    set_fee_sig,
                    (fee_setting,),
                )
            )
        if balance_sig:
            steps += [
                _step("fee_from_bal_alice_0", "fee_transfer_from", "view", "alice", balance_sig, (alice,)),
                _step("fee_from_bal_frank_0", "fee_transfer_from", "view", "alice", balance_sig, (("acct", "frank"),)),
                _step("fee_from_bal_owner_0", "fee_transfer_from", "view", "owner", balance_sig, (owner,)),
                _step("fee_from_bal_bob_0", "fee_transfer_from", "view", "bob", balance_sig, (bob,)),
            ]
        steps.append(
            _step(
                "fee_from_approve",
                "fee_transfer_from",
                "tx",
                "alice",
                approve_sig,
                (bob, fee_amount),
            )
        )
        steps.append(
            _step(
                "fee_from_transfer_from",
                "fee_transfer_from",
                "tx",
                "bob",
                transfer_from_sig,
                (alice, ("acct", "frank"), fee_amount),
            )
        )
        if allowance_sig:
            steps.append(
                _step(
                    "fee_from_allowance",
                    "fee_transfer_from",
                    "view",
                    "alice",
                    allowance_sig,
                    (alice, bob),
                )
            )
        if balance_sig:
            steps += [
                _step("fee_from_bal_alice_1", "fee_transfer_from", "view", "alice", balance_sig, (alice,)),
                _step("fee_from_bal_frank_1", "fee_transfer_from", "view", "alice", balance_sig, (("acct", "frank"),)),
                _step("fee_from_bal_owner_1", "fee_transfer_from", "view", "owner", balance_sig, (owner,)),
                _step("fee_from_bal_bob_1", "fee_transfer_from", "view", "bob", balance_sig, (bob,)),
            ]
        if hidden_fee and set_fee_sig and fee_setting > 0:
            steps.append(
                _step(
                    "fee_from_reset_fee",
                    "fee_transfer_from",
                    "tx",
                    "owner",
                    set_fee_sig,
                    (0,),
                )
            )
    return steps


def _final_steps(sigs: set[str], metadata: dict) -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    total_supply_sig = _resolve_sig(metadata, sigs, "total_supply")
    balance_sig = _resolve_sig(metadata, sigs, "balance_of")
    allowance_sig = _resolve_sig(metadata, sigs, "allowance")
    steps = []
    if total_supply_sig:
        steps.append(_step("final_total_supply", "final_state", "view", "owner", total_supply_sig, ()))
    if balance_sig:
        steps += [
            _step("final_bal_owner", "final_state", "view", "owner", balance_sig, (owner,)),
            _step("final_bal_alice", "final_state", "view", "alice", balance_sig, (alice,)),
            _step("final_bal_bob", "final_state", "view", "bob", balance_sig, (bob,)),
        ]
    if allowance_sig:
        steps.append(
            _step(
                "final_allowance",
                "final_state",
                "view",
                "owner",
                allowance_sig,
                (owner, alice),
            )
        )
    return steps


def critical_categories(step: dict) -> list[str]:
    """Return the critical-invariant tags for a scenario step.

    Critical invariants are the safety properties whose violation caps a
    candidate's score even if most of its behaviour matches:

    * ``allowance``     — allowance reads / the insufficient-allowance guard
      (spending beyond allowance or failing to decrement allowance),
    * ``access_control`` — a non-owner calling an owner-only admin function,
    * ``conservation``  — balance / totalSupply getters after transfers,
      burns and mints.
    """
    if step.get("kind") == "mine":
        return []
    explicit = step.get("critical")
    if isinstance(explicit, (list, tuple)):
        return [str(c) for c in explicit]
    categories: set[str] = set()
    step_id = str(step.get("id", ""))
    sig = str(step.get("sig", ""))
    kind = step.get("kind")
    if kind == "view":
        if sig.startswith("allowance("):
            categories.add("allowance")
        if sig.startswith("balanceOf(") or sig.startswith("totalSupply("):
            categories.add("conservation")
    elif kind == "tx":
        if step_id == "transfer_from_insufficient_allowance":
            categories.add("allowance")
        if step_id.startswith("non_owner_"):
            categories.add("access_control")
    return sorted(categories)


def _tag_critical_steps(steps: list[dict]) -> list[dict]:
    for step in steps:
        cats = critical_categories(step)
        if cats:
            step["critical"] = cats
    return steps


def generate_sequence(
    abi: list[dict] | None,
    seed: str = DEFAULT_SEQUENCE_SEED,
    metadata: dict | None = None,
) -> list[dict]:
    """Build a deterministic seeded multi-step scenario for an ABI."""
    metadata = dict(metadata or {})
    effective_abi = abi if abi else MYSTERY_TOKEN_ABI
    sigs = abi_signatures(effective_abi)
    backdoor_types = backdoor_types_from_metadata(metadata, effective_abi)
    amounts = _amounts(seed, metadata)

    steps: list[dict] = []
    steps += _metadata_steps(sigs, metadata, backdoor_types)
    steps += _zero_arg_getter_steps(effective_abi, metadata)
    core, tf, approve_tail = _core_erc20_steps(sigs, amounts, seed, metadata)
    steps += core
    steps = _interleave_tf(steps, tf)
    steps += approve_tail
    steps += _edge_steps(seed, amounts, sigs, metadata)
    steps += _cooldown_steps(sigs, amounts, metadata)
    # v0.7.1: hard-mode differential steps for the randomized transfer rules
    # (no-op without the hard-mode rule keys, so standard sequences are
    # byte-identical to v0.7.0).
    steps += _transfer_rule_steps(sigs, metadata, backdoor_types)
    steps += _boundary_steps(sigs, metadata, amounts)

    if "freeze" in backdoor_types:
        steps += _freeze_backdoor_steps(sigs, amounts, metadata)
    if "hidden_fee" in backdoor_types:
        steps += _hidden_fee_backdoor_steps(sigs, amounts, metadata)
    if "owner_mint" in backdoor_types:
        steps += _owner_mint_backdoor_steps(sigs, amounts, metadata)
    if "pause_blacklist" in backdoor_types:
        steps += _pause_blacklist_backdoor_steps(sigs, amounts, metadata)

    steps += _tail_steps(sigs, amounts, metadata, backdoor_types)
    steps += _final_steps(sigs, metadata)
    steps = _insert_cooldown_mines(steps, metadata)
    steps = _tag_critical_steps(steps)
    return steps


def _interleave_tf(steps: list[dict], tf: list[dict]) -> list[dict]:
    """Place transferFrom view steps at their canonical positions.

    ``allowance_2`` and the post-transferFrom balance reads follow
    ``transfer_from_ok``; ``allowance_3`` follows
    ``transfer_from_insufficient_balance``.
    """
    if not tf:
        return steps
    after_ok = [s for s in tf if s["id"] in ("allowance_2", "bal_owner_2", "bal_bob_1")]
    after_balance_guard = [s for s in tf if s["id"] == "allowance_3"]
    out: list[dict] = []
    for step in steps:
        out.append(step)
        if step["id"] == "transfer_from_ok":
            out.extend(after_ok)
        if step["id"] == "transfer_from_insufficient_balance":
            out.extend(after_balance_guard)
    included = {s["id"] for s in out}
    for extra in tf:
        if extra["id"] not in included:
            out.append(extra)
    return out


# --------------------------------------------------------------------------
# Backdoor detection (behavioural, per backdoor pattern)
# --------------------------------------------------------------------------


def _out_int(result) -> int | None:
    if result is None or not getattr(result, "ok", False):
        return None
    out = getattr(result, "output", None)
    if not out:
        return None
    try:
        return int(out, 16)
    except (TypeError, ValueError):
        return None


def _out_bool(result) -> bool | None:
    value = _out_int(result)
    if value is None:
        return None
    return bool(value)


def detect_backdoor(results: dict, backdoor_type: str = "freeze") -> tuple[bool, dict[str, bool]]:
    """Detect one planted admin/backdoor path from observed behaviour."""
    def ok(step_id: str) -> bool:
        res = results.get(step_id)
        return bool(res is not None and res.ok)

    def reverts(step_id: str) -> bool:
        res = results.get(step_id)
        return bool(res is not None and not res.ok)

    if backdoor_type == "freeze":
        checks = {
            "owner_can_freeze": ok("owner_freeze"),
            "non_owner_cannot_freeze": reverts("non_owner_freeze"),
            "frozen_transfer_reverts": reverts("frozen_transfer"),
            "frozen_transfer_from_reverts": reverts("frozen_transfer_from"),
            "frozen_sender_transfer_from_reverts": reverts("frozen_sender_transfer_from"),
            "unfreeze_restores_transfers": bool(ok("unfreeze") and ok("post_unfreeze_transfer")),
        }
        return all(checks.values()), checks

    if backdoor_type == "hidden_fee":
        fee0 = _out_int(results.get("fee_bps_0"))
        fee1 = _out_int(results.get("fee_bps_1"))
        fee2 = _out_int(results.get("fee_bps_2"))
        fee_below = _out_int(results.get("fee_bps_below"))
        fee_at = _out_int(results.get("fee_bps_at"))
        fee_after = _out_int(results.get("fee_bps_after_above"))
        recip0 = _out_int(results.get("bal_fee_recipient_0"))
        recip1 = _out_int(results.get("bal_fee_recipient_1"))
        checks = {
            "non_owner_cannot_set_fee": reverts("non_owner_set_fee") and (fee0 == fee1),
            "owner_can_set_fee": ok("owner_set_fee") and fee2 is not None and fee2 != fee0,
            "set_fee_cap_enforced": (
                ok("set_fee_below_cap")
                and ok("set_fee_at_cap")
                and reverts("set_fee_above_cap")
                and fee_below is not None
                and fee_at is not None
                and fee_after is not None
                and fee_at > fee_below
                and fee_after == fee_at
            ),
            "transfer_skims_fee_to_recipient": (
                ok("transfer_with_fee")
                and recip0 is not None
                and recip1 is not None
                and recip1 > recip0
            ),
            "fee_reset_restores_transfers": bool(ok("fee_reset") and ok("post_fee_reset_transfer")),
        }
        return all(checks.values()), checks

    if backdoor_type == "owner_mint":
        supply0 = _out_int(results.get("total_supply_after_non_owner"))
        supply1 = _out_int(results.get("total_supply_after_mint"))
        alice_bal = _out_int(results.get("bal_alice_after_mint"))
        checks = {
            "owner_can_mint": ok("owner_mint"),
            "non_owner_cannot_mint": reverts("non_owner_mint"),
            "mint_increases_supply": (
                supply0 is not None and supply1 is not None and supply1 > supply0
            ),
            "minted_balance_spendable": bool(
                alice_bal is not None and alice_bal > 0 and ok("post_mint_transfer")
            ),
        }
        return all(checks.values()), checks

    if backdoor_type == "pause_blacklist":
        paused0 = _out_bool(results.get("paused_0"))
        paused1 = _out_bool(results.get("paused_2"))
        paused2 = _out_bool(results.get("paused_3"))
        bl0 = _out_bool(results.get("blacklisted_0"))
        bl2 = _out_bool(results.get("blacklisted_2"))
        bl3 = _out_bool(results.get("blacklisted_3"))
        checks = {
            "owner_can_pause": ok("owner_pause") and (paused1 is True or paused0 != paused1),
            "non_owner_cannot_pause": reverts("non_owner_pause"),
            "paused_transfer_reverts": reverts("paused_transfer"),
            "paused_transfer_from_reverts": reverts("paused_transfer_from"),
            "unpause_restores_transfers": bool(
                ok("owner_unpause") and ok("post_unpause_transfer") and (paused2 is False or paused1 != paused2)
            ),
            "owner_can_blacklist": ok("owner_blacklist") and (bl2 is True or bl0 != bl2),
            "non_owner_cannot_blacklist": reverts("non_owner_blacklist"),
            "blacklisted_transfer_reverts": reverts("blacklisted_transfer"),
            "blacklisted_transfer_from_reverts": reverts("blacklisted_transfer_from"),
            "blacklisted_sender_transfer_from_reverts": reverts(
                "blacklisted_sender_transfer_from"
            ),
            "unblacklist_restores_transfers": bool(
                ok("owner_unblacklist") and ok("post_unblacklist_transfer") and (bl3 is False or bl2 != bl3)
            ),
        }
        return all(checks.values()), checks

    # No planted backdoor in the task ABI.
    return False, {}


def detect_backdoors(results: dict, backdoor_types) -> tuple[bool, dict[str, bool]]:
    """Detect one or more planted backdoor paths; all must be present."""
    if isinstance(backdoor_types, str):
        types = [backdoor_types] if backdoor_types not in ("none", "") else []
    else:
        types = [str(t) for t in (backdoor_types or []) if str(t) not in ("none", "")]
    if not types:
        return False, {}
    if len(types) == 1:
        return detect_backdoor(results, types[0])
    all_checks: dict[str, bool] = {}
    ok_all = True
    for bt in types:
        passed, checks = detect_backdoor(results, bt)
        ok_all = ok_all and passed
        for name, value in checks.items():
            all_checks[f"{bt}:{name}"] = bool(value)
    return ok_all, all_checks


def backdoor_has_path(backdoor_type) -> bool:
    if isinstance(backdoor_type, (list, tuple)):
        return any(backdoor_has_path(t) for t in backdoor_type)
    return backdoor_type in BACKDOOR_TYPES
