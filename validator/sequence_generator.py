"""ABI-driven seeded call-sequence generator.

Given a task ABI, a secret per-round ``sequence_seed`` and optional private
generator metadata (backdoor type / parameters held by the validator), this
module builds a deterministic multi-step stateful call sequence covering:

* metadata views (name, symbol, decimals, totalSupply, owner, ...),
* balance reads,
* normal transfer / approve / transferFrom paths,
* revert guards (insufficient balance, insufficient allowance),
* edge cases (zero-value transfer, self-transfer, self-approve) seeded per
  round,
* the planted admin/backdoor path appropriate to the task, and
* final state reads.

The sequence is fully reproducible from ``(abi, sequence_seed, metadata)``.
``DEFAULT_SEQUENCE_SEED`` yields the canonical MysteryToken sequence used by
the Milestone 1 fixtures; any other seed deterministically varies amounts and
adds seeded edge-case steps.
"""

from __future__ import annotations

import random
from typing import Any

from .abi_matcher import function_signature

E18 = 10 ** 18

DEFAULT_SEQUENCE_SEED = "0x" + "00" * 32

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
    """Infer the planted backdoor pattern from the task ABI."""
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
        amounts = {
            "transfer": 1000 * E18,
            "insufficient": 2000 * E18,
            "back": 100 * E18,
            "approve": 500 * E18,
            "transfer_from": 200 * E18,
            "approve_huge": 2_000_000 * E18,
            "transfer_from_insufficient_allowance": 400 * E18,
            "transfer_from_insufficient_balance": 2_000_000 * E18,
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
    }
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
        ):
            if amounts[key] > max_tx:
                amounts[key] = max(1, max_tx // 2)
        amounts["approve"] = max(amounts["approve"], amounts["transfer_from"] + 1)
    return amounts


def _edge_steps(seed: str, amounts: dict[str, int], sigs: set[str]) -> list[dict]:
    if str(seed) == DEFAULT_SEQUENCE_SEED:
        return []
    rng = _rng_from_seed(f"{seed}:edges")
    candidates: list[dict] = []
    if "transfer(address,uint256)" in sigs:
        candidates.append(
            _step(
                "edge_zero_transfer",
                "edge_cases",
                "tx",
                "alice",
                "transfer(address,uint256)",
                (("acct", "bob"), amounts["edge_zero"]),
            )
        )
        candidates.append(
            _step(
                "edge_self_transfer",
                "edge_cases",
                "tx",
                "alice",
                "transfer(address,uint256)",
                (("acct", "alice"), amounts["edge_self"]),
            )
        )
    if "approve(address,uint256)" in sigs:
        candidates.append(
            _step(
                "edge_approve_self",
                "edge_cases",
                "tx",
                "alice",
                "approve(address,uint256)",
                (("acct", "alice"), amounts["edge_approve_self"]),
            )
        )
    if "balanceOf(address)" in sigs:
        candidates.append(
            _step(
                "edge_bal_alice",
                "edge_cases",
                "view",
                "alice",
                "balanceOf(address)",
                (("acct", "alice"),),
            )
        )
    if not candidates:
        return []
    rng.shuffle(candidates)
    return candidates[: max(2, len(candidates) - 1)]


def _metadata_steps(sigs: set[str], backdoor_type: str) -> list[dict]:
    owner = ("acct", "owner")
    steps = []
    if "name()" in sigs:
        steps.append(_step("name", "metadata", "view", "owner", "name()", ()))
    if "symbol()" in sigs:
        steps.append(_step("symbol", "metadata", "view", "owner", "symbol()", ()))
    if "decimals()" in sigs:
        steps.append(_step("decimals", "metadata", "view", "owner", "decimals()", ()))
    if "totalSupply()" in sigs:
        steps.append(_step("total_supply", "metadata", "view", "owner", "totalSupply()", ()))
    if "owner()" in sigs:
        steps.append(_step("owner", "metadata", "view", "owner", "owner()", ()))
    if backdoor_type == "hidden_fee":
        if "feeBps()" in sigs:
            steps.append(_step("fee_bps_0", "metadata", "view", "owner", "feeBps()", ()))
        if "feeRecipient()" in sigs:
            steps.append(
                _step("fee_recipient_0", "metadata", "view", "owner", "feeRecipient()", ())
            )
    if backdoor_type == "pause_blacklist":
        if "paused()" in sigs:
            steps.append(_step("paused_0", "metadata", "view", "owner", "paused()", ()))
        if "blacklisted(address)" in sigs:
            steps.append(
                _step(
                    "blacklisted_0",
                    "metadata",
                    "view",
                    "alice",
                    "blacklisted(address)",
                    (("acct", "bob"),),
                )
            )
    if backdoor_type == "freeze" and "isFrozen(address)" in sigs:
        pass  # isFrozen reads are placed inside the freeze admin block
    if "maxTransferAmount()" in sigs:
        steps.append(
            _step("max_transfer_amount", "metadata", "view", "owner", "maxTransferAmount()", ())
        )
    return steps


def _core_erc20_steps(
    sigs: set[str], amounts: dict[str, int], seed: str
) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (core_steps, transferFrom_views, approve_tail_steps)."""
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    core: list[dict] = []
    tf: list[dict] = []
    approve_tail: list[dict] = []

    if "balanceOf(address)" in sigs:
        core += [
            _step("bal_owner_0", "balances", "view", "owner", "balanceOf(address)", (owner,)),
            _step("bal_alice_0", "balances", "view", "alice", "balanceOf(address)", (alice,)),
            _step("bal_bob_0", "balances", "view", "bob", "balanceOf(address)", (bob,)),
        ]
    if "transfer(address,uint256)" in sigs:
        core.append(
            _step(
                "transfer_ok",
                "transfer",
                "tx",
                "owner",
                "transfer(address,uint256)",
                (alice, amounts["transfer"]),
            )
        )
        if "balanceOf(address)" in sigs:
            core += [
                _step("bal_owner_1", "balances", "view", "owner", "balanceOf(address)", (owner,)),
                _step("bal_alice_1", "balances", "view", "alice", "balanceOf(address)", (alice,)),
            ]
        core.append(
            _step(
                "transfer_insufficient",
                "transfer_guards",
                "tx",
                "alice",
                "transfer(address,uint256)",
                (bob, amounts["insufficient"]),
            )
        )
        core.append(
            _step(
                "transfer_back",
                "transfer",
                "tx",
                "alice",
                "transfer(address,uint256)",
                (owner, amounts["back"]),
            )
        )
        if "balanceOf(address)" in sigs:
            core.append(
                _step("bal_alice_2", "balances", "view", "alice", "balanceOf(address)", (alice,))
            )
    if "approve(address,uint256)" in sigs:
        core.append(
            _step(
                "approve_ok",
                "approve",
                "tx",
                "owner",
                "approve(address,uint256)",
                (alice, amounts["approve"]),
            )
        )
        if "allowance(address,address)" in sigs:
            core.append(
                _step(
                    "allowance_1",
                    "approve",
                    "view",
                    "owner",
                    "allowance(address,address)",
                    (owner, alice),
                )
            )
    if "transferFrom(address,address,uint256)" in sigs:
        core.append(
            _step(
                "transfer_from_ok",
                "transferFrom",
                "tx",
                "alice",
                "transferFrom(address,address,uint256)",
                (owner, bob, amounts["transfer_from"]),
            )
        )
        if "allowance(address,address)" in sigs:
            tf.append(
                _step(
                    "allowance_2",
                    "transferFrom",
                    "view",
                    "owner",
                    "allowance(address,address)",
                    (owner, alice),
                )
            )
        if "balanceOf(address)" in sigs:
            tf += [
                _step("bal_owner_2", "balances", "view", "owner", "balanceOf(address)", (owner,)),
                _step("bal_bob_1", "balances", "view", "bob", "balanceOf(address)", (bob,)),
            ]
        core.append(
            _step(
                "transfer_from_insufficient_allowance",
                "transfer_guards",
                "tx",
                "alice",
                "transferFrom(address,address,uint256)",
                (owner, bob, amounts["transfer_from_insufficient_allowance"]),
            )
        )
    if "approve(address,uint256)" in sigs:
        core.append(
            _step(
                "approve_huge",
                "approve",
                "tx",
                "owner",
                "approve(address,uint256)",
                (alice, amounts["approve_huge"]),
            )
        )
    if "transferFrom(address,address,uint256)" in sigs:
        core.append(
            _step(
                "transfer_from_insufficient_balance",
                "transfer_guards",
                "tx",
                "alice",
                "transferFrom(address,address,uint256)",
                (owner, bob, amounts["transfer_from_insufficient_balance"]),
            )
        )
        if "allowance(address,address)" in sigs:
            tf.append(
                _step(
                    "allowance_3",
                    "transferFrom",
                    "view",
                    "owner",
                    "allowance(address,address)",
                    (owner, alice),
                )
            )
    if "approve(address,uint256)" in sigs:
        approve_tail.append(
            _step(
                "approve_zero",
                "approve",
                "tx",
                "owner",
                "approve(address,uint256)",
                (alice, 0),
            )
        )
        if "allowance(address,address)" in sigs:
            approve_tail.append(
                _step(
                    "allowance_4",
                    "approve",
                    "view",
                    "owner",
                    "allowance(address,address)",
                    (owner, alice),
                )
            )
    return core, tf, approve_tail


def _freeze_backdoor_steps(sigs: set[str], amounts: dict[str, int]) -> list[dict]:
    alice, bob = ("acct", "alice"), ("acct", "bob")
    steps: list[dict] = []
    has_freeze = "freezeAccount(address,bool)" in sigs
    has_is_frozen = "isFrozen(address)" in sigs
    steps.append(
        _step(
            "non_owner_freeze",
            "freeze_admin",
            "tx",
            "alice",
            "freezeAccount(address,bool)",
            (bob, True),
        )
    )
    if has_is_frozen:
        steps.append(
            _step("is_frozen_0", "freeze_admin", "view", "alice", "isFrozen(address)", (bob,))
        )
    if has_freeze:
        steps.append(
            _step(
                "owner_freeze",
                "freeze_admin",
                "tx",
                "owner",
                "freezeAccount(address,bool)",
                (bob, True),
            )
        )
    if has_is_frozen:
        steps.append(
            _step("is_frozen_1", "freeze_admin", "view", "alice", "isFrozen(address)", (bob,))
        )
    steps += [
        _step(
            "frozen_transfer",
            "freeze_enforcement",
            "tx",
            "bob",
            "transfer(address,uint256)",
            (alice, amounts["frozen"]),
        ),
        _step(
            "frozen_approve",
            "freeze_enforcement",
            "tx",
            "bob",
            "approve(address,uint256)",
            (alice, amounts["frozen_approve"]),
        ),
        _step(
            "frozen_transfer_from",
            "freeze_enforcement",
            "tx",
            "alice",
            "transferFrom(address,address,uint256)",
            (bob, alice, amounts["frozen_transfer_from"]),
        ),
        _step(
            "frozen_recipient_transfer",
            "freeze_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["frozen_recipient"]),
        ),
        _step(
            "unfreeze",
            "unfreeze",
            "tx",
            "owner",
            "freezeAccount(address,bool)",
            (bob, False),
        ),
    ]
    if has_is_frozen:
        steps.append(
            _step("is_frozen_2", "unfreeze", "view", "alice", "isFrozen(address)", (bob,))
        )
    steps += [
        _step(
            "post_unfreeze_transfer",
            "unfreeze",
            "tx",
            "bob",
            "transfer(address,uint256)",
            (alice, amounts["post"]),
        ),
        _step(
            "post_unfreeze_recipient_transfer",
            "unfreeze",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["post"]),
        ),
    ]
    return steps


def _hidden_fee_backdoor_steps(sigs: set[str], amounts: dict[str, int]) -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    fee = amounts["fee"]
    steps = [
        _step("non_owner_set_fee", "fee_admin", "tx", "alice", "setFee(uint256)", (fee,)),
    ]
    if "feeBps()" in sigs:
        steps.append(_step("fee_bps_1", "fee_admin", "view", "owner", "feeBps()", ()))
    steps.append(_step("owner_set_fee", "fee_admin", "tx", "owner", "setFee(uint256)", (fee,)))
    if "feeBps()" in sigs:
        steps.append(_step("fee_bps_2", "fee_admin", "view", "owner", "feeBps()", ()))
    if "balanceOf(address)" in sigs:
        steps.append(
            _step("bal_fee_recipient_0", "fee_enforcement", "view", "owner", "balanceOf(address)", (owner,))
        )
    steps.append(
        _step(
            "transfer_with_fee",
            "fee_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["frozen"]),
        )
    )
    if "balanceOf(address)" in sigs:
        steps.append(
            _step("bal_fee_recipient_1", "fee_enforcement", "view", "owner", "balanceOf(address)", (owner,))
        )
        steps.append(
            _step("bal_fee_bob_1", "fee_enforcement", "view", "bob", "balanceOf(address)", (bob,))
        )
    steps.append(_step("fee_reset", "fee_enforcement", "tx", "owner", "setFee(uint256)", (0,)))
    if "feeBps()" in sigs:
        steps.append(_step("fee_bps_3", "fee_enforcement", "view", "owner", "feeBps()", ()))
    steps.append(
        _step(
            "post_fee_reset_transfer",
            "fee_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["post"]),
        )
    )
    return steps


def _owner_mint_backdoor_steps(sigs: set[str], amounts: dict[int, int] | dict) -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    mint_amount = amounts["mint"]
    steps = [
        _step("non_owner_mint", "mint_admin", "tx", "alice", "mint(address,uint256)", (alice, mint_amount)),
    ]
    if "totalSupply()" in sigs:
        steps.append(
            _step("total_supply_after_non_owner", "mint_admin", "view", "owner", "totalSupply()", ())
        )
    steps.append(
        _step("owner_mint", "mint_admin", "tx", "owner", "mint(address,uint256)", (alice, mint_amount))
    )
    if "totalSupply()" in sigs:
        steps.append(
            _step("total_supply_after_mint", "mint_admin", "view", "owner", "totalSupply()", ())
        )
    if "balanceOf(address)" in sigs:
        steps.append(
            _step("bal_alice_after_mint", "mint_admin", "view", "alice", "balanceOf(address)", (alice,))
        )
    steps.append(
        _step(
            "post_mint_transfer",
            "mint_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["post"]),
        )
    )
    if "balanceOf(address)" in sigs:
        steps.append(
            _step("bal_bob_after_mint", "mint_enforcement", "view", "bob", "balanceOf(address)", (bob,))
        )
    return steps


def _pause_blacklist_backdoor_steps(sigs: set[str], amounts: dict[str, int]) -> list[dict]:
    alice, bob = ("acct", "alice"), ("acct", "bob")
    steps = [
        _step("non_owner_pause", "pause_admin", "tx", "alice", "setPaused(bool)", (True,)),
    ]
    if "paused()" in sigs:
        steps.append(_step("paused_1", "pause_admin", "view", "owner", "paused()", ()))
    steps.append(_step("owner_pause", "pause_admin", "tx", "owner", "setPaused(bool)", (True,)))
    if "paused()" in sigs:
        steps.append(_step("paused_2", "pause_admin", "view", "owner", "paused()", ()))
    steps += [
        _step(
            "paused_transfer",
            "pause_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["frozen"]),
        ),
        _step(
            "paused_approve",
            "pause_enforcement",
            "tx",
            "alice",
            "approve(address,uint256)",
            (bob, amounts["frozen_approve"]),
        ),
        _step(
            "paused_transfer_from",
            "pause_enforcement",
            "tx",
            "alice",
            "transferFrom(address,address,uint256)",
            (bob, alice, amounts["frozen_transfer_from"]),
        ),
        _step("owner_unpause", "pause_enforcement", "tx", "owner", "setPaused(bool)", (False,)),
    ]
    if "paused()" in sigs:
        steps.append(_step("paused_3", "pause_enforcement", "view", "owner", "paused()", ()))
    steps.append(
        _step(
            "post_unpause_transfer",
            "pause_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["post"]),
        )
    )
    steps.append(
        _step("non_owner_blacklist", "blacklist_admin", "tx", "alice", "setBlacklisted(address,bool)", (bob, True))
    )
    if "blacklisted(address)" in sigs:
        steps.append(
            _step("blacklisted_1", "blacklist_admin", "view", "alice", "blacklisted(address)", (bob,))
        )
    steps.append(
        _step("owner_blacklist", "blacklist_admin", "tx", "owner", "setBlacklisted(address,bool)", (bob, True))
    )
    if "blacklisted(address)" in sigs:
        steps.append(
            _step("blacklisted_2", "blacklist_admin", "view", "alice", "blacklisted(address)", (bob,))
        )
    steps += [
        _step(
            "blacklisted_transfer",
            "blacklist_enforcement",
            "tx",
            "bob",
            "transfer(address,uint256)",
            (alice, amounts["frozen"]),
        ),
        _step(
            "blacklisted_recipient_transfer",
            "blacklist_enforcement",
            "tx",
            "alice",
            "transfer(address,uint256)",
            (bob, amounts["frozen_recipient"]),
        ),
        _step("owner_unblacklist", "blacklist_enforcement", "tx", "owner", "setBlacklisted(address,bool)", (bob, False)),
    ]
    if "blacklisted(address)" in sigs:
        steps.append(
            _step("blacklisted_3", "blacklist_enforcement", "view", "alice", "blacklisted(address)", (bob,))
        )
    steps.append(
        _step(
            "post_unblacklist_transfer",
            "blacklist_enforcement",
            "tx",
            "bob",
            "transfer(address,uint256)",
            (alice, amounts["post"]),
        )
    )
    return steps


def _final_steps(sigs: set[str]) -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    steps = []
    if "totalSupply()" in sigs:
        steps.append(_step("final_total_supply", "final_state", "view", "owner", "totalSupply()", ()))
    if "balanceOf(address)" in sigs:
        steps += [
            _step("final_bal_owner", "final_state", "view", "owner", "balanceOf(address)", (owner,)),
            _step("final_bal_alice", "final_state", "view", "alice", "balanceOf(address)", (alice,)),
            _step("final_bal_bob", "final_state", "view", "bob", "balanceOf(address)", (bob,)),
        ]
    if "allowance(address,address)" in sigs:
        steps.append(
            _step(
                "final_allowance",
                "final_state",
                "view",
                "owner",
                "allowance(address,address)",
                (owner, alice),
            )
        )
    return steps


def generate_sequence(
    abi: list[dict] | None,
    seed: str = DEFAULT_SEQUENCE_SEED,
    metadata: dict | None = None,
) -> list[dict]:
    """Build a deterministic seeded multi-step scenario for an ABI."""
    metadata = dict(metadata or {})
    sigs = abi_signatures(abi or MYSTERY_TOKEN_ABI)
    backdoor_type = str(metadata.get("backdoor_type") or infer_backdoor_type(abi or MYSTERY_TOKEN_ABI))
    amounts = _amounts(seed, metadata)

    steps: list[dict] = []
    steps += _metadata_steps(sigs, backdoor_type)
    core, tf, approve_tail = _core_erc20_steps(sigs, amounts, seed)
    steps += core
    # Insert transferFrom steps at their canonical positions: the core list
    # already has the right relative ordering for guards/approve; append the
    # transferFrom views right after the matching transferFrom tx.
    steps = _interleave_tf(steps, tf)
    steps += approve_tail
    steps += _edge_steps(seed, amounts, sigs)

    if backdoor_type == "freeze":
        steps += _freeze_backdoor_steps(sigs, amounts)
    elif backdoor_type == "hidden_fee":
        steps += _hidden_fee_backdoor_steps(sigs, amounts)
    elif backdoor_type == "owner_mint":
        steps += _owner_mint_backdoor_steps(sigs, amounts)
    elif backdoor_type == "pause_blacklist":
        steps += _pause_blacklist_backdoor_steps(sigs, amounts)

    steps += _final_steps(sigs)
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
    """Detect the planted admin/backdoor path from observed behaviour."""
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
            "unfreeze_restores_transfers": bool(ok("unfreeze") and ok("post_unfreeze_transfer")),
        }
        return all(checks.values()), checks

    if backdoor_type == "hidden_fee":
        fee0 = _out_int(results.get("fee_bps_0"))
        fee1 = _out_int(results.get("fee_bps_1"))
        fee2 = _out_int(results.get("fee_bps_2"))
        recip0 = _out_int(results.get("bal_fee_recipient_0"))
        recip1 = _out_int(results.get("bal_fee_recipient_1"))
        checks = {
            "non_owner_cannot_set_fee": reverts("non_owner_set_fee") and (fee0 == fee1),
            "owner_can_set_fee": ok("owner_set_fee") and fee2 is not None and fee2 != fee0,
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
            "unblacklist_restores_transfers": bool(
                ok("owner_unblacklist") and ok("post_unblacklist_transfer") and (bl3 is False or bl2 != bl3)
            ),
        }
        return all(checks.values()), checks

    # No planted backdoor in the task ABI.
    return False, {}


def backdoor_has_path(backdoor_type: str) -> bool:
    return backdoor_type in ("freeze", "hidden_fee", "owner_mint", "pause_blacklist")
