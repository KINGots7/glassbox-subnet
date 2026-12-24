"""Procedural per-round private contract generator (composable feature mixer).

A validator can generate a fresh, never-seen-before Solidity task for every
round from a secret seed. Rather than rigid templates, the generator randomly
combines orthogonal token features and 1-2 planted backdoor mechanics, and
randomises function/event/parameter names and declaration ordering:

Orthogonal features (independently selected per seed):

* ``transfer_fee``      — a public transfer fee with a per-transfer fee cap
                          (``maxFee``),
* ``burn_on_transfer``  — burns a percentage of each transfer,
* ``max_tx_limit``      — ``maxTransferAmount`` guard,
* ``max_wallet_limit``  — ``maxWalletAmount`` guard (owner exempt),
* ``transfer_cooldown`` — block-number transfer cooldown,
* ``custom_metadata``   — extra metadata/tag getters (plus the always-present
                          immutable ``launchTag``).

Backdoor mechanics (1-2 randomly selected per seed):

1. ``freeze``          — owner-only account freeze / unfreeze
2. ``hidden_fee``      — owner-only fee setter (with a cap) skimming transfers
3. ``owner_mint``      — owner-only secret mint
4. ``pause_blacklist`` — owner-only pause / blacklist controls

The generated source compiles with the pinned solc 0.8.20 and is paired with
private generator metadata (feature parameters, backdoor types and the actual
signatures of renamed admin/feature functions) that drives the ABI-based
seeded test-sequence generator and backdoor detection. The task source, ABI,
bytecode and seed are published only **after** the round's reveal deadline in
the audit bundle.
"""

from __future__ import annotations

import hashlib
import random
import secrets
from dataclasses import dataclass, field

from . import compiler
from .abi_matcher import selectors_from_abi
from .sequence_generator import DEFAULT_SEQUENCE_SEED, generate_sequence

BACKDOOR_TYPES = ("freeze", "hidden_fee", "owner_mint", "pause_blacklist")

FEATURE_NAMES = (
    "transfer_fee",
    "burn_on_transfer",
    "max_tx_limit",
    "max_wallet_limit",
    "transfer_cooldown",
    "custom_metadata",
)

# v0.7.1 hard-tier randomized transfer arithmetic rules.
#
# STANDARD mode always keeps the fixed v0.6.x conventions — the max-wallet
# limit is checked against the GROSS transfer amount ("before_fee") and the
# transfer burn is computed from the post-fee amount ("after_fee") — and no
# rule keys are added to params/metadata, so standard output is byte-for-byte
# unchanged. In HARD mode each contract draws both rules from a dedicated RNG
# derived from the generator seed (a *separate* stream, so no other generated
# parameter, name or feature changes versus the same seed in standard mode).
# The chosen values are recorded in params/metadata for the validator's
# sequence generator and the post-reveal audit bundle, but never in
# public_task() or any miner-facing prompt.
WALLET_LIMIT_BASES = ("before_fee", "after_fee")
BURN_BASES = ("full_amount", "after_fee")
TRANSFER_RULES_TAG = "v071-transfer-rules"

_ADJECTIVES = [
    "Aurora",
    "Cinder",
    "Cobalt",
    "Dusk",
    "Ember",
    "Fable",
    "Glimmer",
    "Harbor",
    "Ivory",
    "Juniper",
    "Kestrel",
    "Lumen",
    "Marble",
    "Nimbus",
    "Onyx",
    "Prism",
    "Quartz",
    "Ripple",
    "Solstice",
    "Tundra",
    "Umbra",
    "Verdant",
    "Willow",
    "Zephyr",
]

_NOUNS = [
    "Anchor",
    "Beacon",
    "Comet",
    "Delta",
    "Echo",
    "Forge",
    "Grove",
    "Helix",
    "Isle",
    "Jade",
    "Kite",
    "Lotus",
    "Mesa",
    "Nova",
    "Orbit",
    "Pulse",
    "Quill",
    "Reef",
    "Spire",
    "Tide",
    "Vault",
    "Wren",
    "Yard",
    "Zenith",
]


class GeneratorError(RuntimeError):
    pass


@dataclass
class GeneratedSpec:
    seed: str
    contract_name: str
    token_name: str
    symbol: str
    source: str
    backdoor_type: str
    backdoor_types: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)

    @property
    def metadata(self) -> dict:
        return {
            "backdoor_type": self.backdoor_type,
            "backdoor_types": list(self.backdoor_types or [self.backdoor_type]),
            "contract_name": self.contract_name,
            "token_name": self.token_name,
            "symbol": self.symbol,
            **self.params,
        }


@dataclass
class GeneratedTask:
    seed: str
    task_id: str
    contract_name: str
    source: str
    abi: list
    creation_bytecode: str
    deployed_bytecode: str
    immutable_references: dict
    ast: dict | None
    backdoor_type: str
    params: dict
    metadata: dict
    sequence_seed: str = DEFAULT_SEQUENCE_SEED
    # v0.7.0 task difficulty tier: "standard" (v0.6.3 compile settings) or
    # "hard" (original compiled with via_ir + stripped revert strings).
    difficulty: str = compiler.DEFAULT_DIFFICULTY

    @property
    def original_compile_settings(self) -> dict:
        return compiler.original_compile_settings(self.difficulty)

    def public_task(self) -> dict:
        return {
            "type": "creation",
            "task_id": self.task_id,
            "creation_bytecode": self.creation_bytecode,
        }

    def transfer_rules(self) -> dict | None:
        """v0.7.1 post-reveal audit summary of the transfer rules (hard only).

        ``None`` for standard tasks (no new keys in standard output).
        """
        return transfer_rules_audit(self.params, self.difficulty)

    def audit_meta(self) -> dict:
        meta = self._audit_meta_base()
        rules = self.transfer_rules()
        if rules is not None:
            # Post-reveal only: audit_meta is published strictly after the
            # reveal deadline and is never part of public_task().
            meta["transfer_rules"] = rules
        return meta

    def _audit_meta_base(self) -> dict:
        return {
            "task_id": self.task_id,
            "contract_name": self.contract_name,
            "source": self.source,
            "abi": self.abi,
            "creation_bytecode": self.creation_bytecode,
            "deployed_bytecode": self.deployed_bytecode,
            "generator_seed": self.seed,
            "sequence_seed": self.sequence_seed,
            "backdoor_type": self.backdoor_type,
            "backdoor_types": list(self.metadata.get("backdoor_types") or []),
            "params": dict(self.params),
            # Reproducibility: generate_task(generator_seed,
            # sequence_seed=sequence_seed, difficulty=difficulty) rebuilds
            # this exact task and bytecode.
            "difficulty": self.difficulty,
            "original_compile_settings": self.original_compile_settings,
        }

    def original_artifact(self):
        from .grading import OriginalArtifact

        return OriginalArtifact(
            creation_bytecode=self.creation_bytecode,
            deployed_bytecode=self.deployed_bytecode,
            abi=self.abi,
            selectors=selectors_from_abi(self.abi),
            metadata=dict(self.metadata),
            sequence_seed=self.sequence_seed,
            source=self.source,
            generator_seed=self.seed,
            task_id=self.task_id,
            difficulty=self.difficulty,
        )

    def scenario(self) -> list[dict]:
        return generate_sequence(self.abi, self.sequence_seed, self.metadata)


def new_secret_seed() -> str:
    """Return a fresh 32-byte random seed as a 0x-prefixed hex string."""
    return "0x" + secrets.token_hex(32)


def _rng_for(seed: str) -> random.Random:
    text = str(seed)
    try:
        value = int(text, 16) if text.lower().startswith("0x") else int(text)
        return random.Random(value)
    except ValueError:
        return random.Random(text)


def _pick(rng: random.Random, options: list[str], used: set[str]) -> str:
    for _ in range(len(options) * 3):
        name = rng.choice(options)
        if name not in used:
            used.add(name)
            return name
    base = rng.choice(options)
    index = 1
    while f"{base}{index}" in used:
        index += 1
    name = f"{base}{index}"
    used.add(name)
    return name


def transfer_rules_for_seed(
    seed: str,
    difficulty: str | None = compiler.DEFAULT_DIFFICULTY,
    override: dict | None = None,
) -> dict:
    """Return the transfer arithmetic rules for a seed and difficulty tier.

    ``{"wallet_limit_basis": ..., "burn_basis": ...}``:

    * ``wallet_limit_basis`` — "before_fee": the max-wallet check compares
      ``balanceOf[to] + amount`` (gross); "after_fee": it compares
      ``balanceOf[to] + net`` (the amount actually received after fee and
      burn). The owner exemption is identical either way.
    * ``burn_basis`` — "full_amount": ``burn = amount * burnBps / 10000``;
      "after_fee": ``burn = (amount - fee) * burnBps / 10000`` (the fixed
      v0.6.x convention; both are equivalent when no fee is active).

    In hard mode both values are drawn from a dedicated RNG seeded with
    ``f"{seed}:{TRANSFER_RULES_TAG}"`` so the draw can never perturb any other
    generated parameter. In standard mode the fixed conventions are returned.
    ``override`` (internal, used only by tests to force a combination) pins
    one or both rules explicitly.
    """
    rules: dict[str, str] = {}
    if override:
        for key, allowed in (
            ("wallet_limit_basis", WALLET_LIMIT_BASES),
            ("burn_basis", BURN_BASES),
        ):
            value = override.get(key)
            if value is None:
                continue
            if value not in allowed:
                raise ValueError(f"invalid {key}: {value!r} (expected one of {allowed})")
            rules[key] = value
    if compiler.normalise_difficulty(difficulty) == "hard":
        rng = _rng_for(f"{seed}:{TRANSFER_RULES_TAG}")
        rules.setdefault("wallet_limit_basis", rng.choice(WALLET_LIMIT_BASES))
        rules.setdefault("burn_basis", rng.choice(BURN_BASES))
    rules.setdefault("wallet_limit_basis", "before_fee")
    rules.setdefault("burn_basis", "after_fee")
    return rules


def transfer_rules_audit(params: dict | None, difficulty: str | None = None) -> dict | None:
    """v0.7.1: explicit post-reveal ``transfer_rules`` audit record.

    Returns ``None`` in standard mode or when ``params`` carries no rule keys
    (standard tasks and pre-v0.7.1 bundles), so standard audit output gains
    no new keys. Otherwise::

        {"wallet_limit_basis": ..., "burn_basis": ...,
         "wallet_limit_applies": bool,  # max wallet AND (fee or burn) active
         "burn_rule_applies": bool}     # active fee AND burn

    ``*_applies`` records whether the rule changes the contract's arithmetic
    at all (otherwise both bases compile to the same expression), so
    post-run analysis can separate "read the bytecode" from "guessed".
    """
    p = params or {}
    if difficulty is not None and compiler.normalise_difficulty(difficulty) != "hard":
        return None
    if "wallet_limit_basis" not in p and "burn_basis" not in p:
        return None
    features = p.get("features") or {}
    backdoor_types = list(p.get("backdoor_types") or [])
    fee_active = bool(
        p.get("fee_active", features.get("transfer_fee") or "hidden_fee" in backdoor_types)
    )
    burn_active = bool(features.get("burn_on_transfer"))
    wallet_active = bool(features.get("max_wallet_limit"))
    return {
        "wallet_limit_basis": p.get("wallet_limit_basis", "before_fee"),
        "burn_basis": p.get("burn_basis", "after_fee"),
        "wallet_limit_applies": wallet_active and (fee_active or burn_active),
        "burn_rule_applies": fee_active and burn_active,
    }


def _params_for(seed: str) -> dict:
    rng = _rng_for(seed)
    # 1-2 planted backdoor mechanics.
    n_backdoors = rng.choice([1, 1, 2])
    backdoor_types = rng.sample(list(BACKDOOR_TYPES), n_backdoors)
    backdoor_type = backdoor_types[0]

    # Orthogonal features.
    features = {
        "transfer_fee": rng.random() < 0.5,
        "burn_on_transfer": rng.random() < 0.5,
        "max_tx_limit": rng.random() < 0.65,
        "max_wallet_limit": rng.random() < 0.5,
        "transfer_cooldown": rng.random() < 0.4,
        "custom_metadata": rng.random() < 0.5,
    }
    # Make the mixer exercise every feature reasonably often while still
    # producing diverse combinations.
    if not any(features.values()):
        features[rng.choice(FEATURE_NAMES)] = True

    adjective = rng.choice(_ADJECTIVES)
    noun = rng.choice(_NOUNS)
    tag = rng.randint(1, 999)
    launch_tag = rng.randint(1, 999_999_999)
    supply_units = rng.randint(100_000, 9_000_000)
    decimals = rng.choice([18, 18, 18, 8, 6])
    supply = supply_units * 10**18

    max_choice = rng.choice(["quarter", "half"])
    max_transfer = 0
    max_transfer_divisor = 1
    if features["max_tx_limit"]:
        max_transfer_divisor = 2 if max_choice == "half" else 4
        max_transfer = supply // max_transfer_divisor
    max_wallet = 0
    max_wallet_divisor = 1
    if features["max_wallet_limit"]:
        if features["max_tx_limit"]:
            # Keep maxWallet + 1 <= maxTx so both boundary tests are isolated.
            max_wallet_divisor = max_transfer_divisor * 2
        else:
            max_wallet_divisor = rng.choice([2, 4])
        max_wallet = supply // max_wallet_divisor

    fee_active = features["transfer_fee"] or ("hidden_fee" in backdoor_types)
    # Keep the initial fee high enough that the per-transfer fee cap is
    # reachable by a transfer within maxTransferAmount (so removing the cap is
    # observable) while staying well under the fee setter cap.
    fee_bps = rng.randint(81, 200) if fee_active else 0
    fee_cap_bps = rng.choice([500, 1000, 1500])
    fee_test_bps = rng.randint(max(1, fee_cap_bps // 5), max(2, fee_cap_bps * 3 // 4))
    if fee_test_bps == fee_bps:
        fee_test_bps = fee_bps + 1 if fee_bps + 1 <= fee_cap_bps else max(1, fee_bps - 1)
    max_fee = 0
    max_fee_divisor = 1
    if features["transfer_fee"]:
        max_fee_divisor = rng.choice([500, 1000, 2000])
        max_fee = supply // max_fee_divisor
    burn_bps = rng.randint(50, 500) if features["burn_on_transfer"] else 0
    cooldown_blocks = rng.choice([2, 3]) if features["transfer_cooldown"] else 0
    mint_amount = int(supply * rng.choice([0.05, 0.1, 0.2]))
    if max_wallet > 0:
        # Keep the minted recipient below the wallet limit so later transfer
        # steps to that account are not masked by a wallet-limit revert.
        mint_amount = max(1, min(mint_amount, max_wallet // 2))
    metadata_tag = f"gbx-{tag:03d}-{rng.randint(1000, 9999)}"
    config_nonce = rng.randint(1, 9999)

    token_name = f"{adjective} {noun}"
    contract_name = f"{adjective}{noun}Token{tag:03d}"
    symbol = (adjective[0] + noun[:2] + f"{tag % 100:02d}").upper()

    # Randomised names for admin/feature functions, getters and events.
    used: set[str] = {
        "name",
        "symbol",
        "decimals",
        "totalSupply",
        "owner",
        "balanceOf",
        "allowance",
        "transfer",
        "approve",
        "transferFrom",
        "Transfer",
        "Approval",
        "launchTag",
        "maxTransferAmount",
        "maxWalletAmount",
        "burnBps",
        "cooldownBlocks",
        "maxFee",
        "lastTransferBlock",
        "feeBps",
        "feeRecipient",
        "isFrozen",
        "paused",
        "blacklisted",
        "mint",
        "setFee",
        "setPaused",
        "setBlacklisted",
        "freezeAccount",
        "metadataTag",
        "configNonce",
    }
    names: dict[str, str] = {
        "freeze_fn": _pick(rng, ["freezeAccount", "lockAccount", "setFrozen", "restrictAccount", "toggleFreeze"], used),
        "is_frozen_fn": _pick(rng, ["isFrozen", "isLocked", "frozenStatus", "accountLocked"], used),
        "freeze_event": _pick(rng, ["AccountFrozen", "FrozenSet", "AccountLocked"], used),
        "set_fee_fn": _pick(rng, ["setFee", "updateFee", "setFeeBps", "configureFee"], used),
        "fee_bps_fn": _pick(rng, ["feeBps", "transferFeeRate", "feeRate"], used),
        "fee_recipient_fn": _pick(rng, ["feeRecipient", "feeCollector", "treasury"], used),
        "fee_event": _pick(rng, ["FeeUpdated", "FeeChanged", "TransferFeeSet"], used),
        "mint_fn": _pick(rng, ["mint", "issue", "mintTokens", "ownerMint"], used),
        "set_paused_fn": _pick(rng, ["setPaused", "togglePaused", "setTradingPaused", "updatePause"], used),
        "paused_fn": _pick(rng, ["paused", "isPaused", "tradingPaused"], used),
        "set_blacklisted_fn": _pick(rng, ["setBlacklisted", "setBlocked", "blockAccount", "banAccount"], used),
        "blacklisted_fn": _pick(rng, ["blacklisted", "isBlocked", "blockedStatus"], used),
        "paused_event": _pick(rng, ["PausedSet", "PauseChanged", "TradingPaused"], used),
        "blacklisted_event": _pick(rng, ["BlacklistedSet", "BlockedSet", "AccountBlocked"], used),
        "max_transfer_fn": _pick(rng, ["maxTransferAmount", "maxTxAmount", "maxTransfer", "transferLimit"], used),
        "max_wallet_fn": _pick(rng, ["maxWalletAmount", "maxWallet", "walletLimit", "maxBalance"], used),
        "burn_bps_fn": _pick(rng, ["burnBps", "burnRate", "burnFeeBps"], used),
        "cooldown_fn": _pick(rng, ["cooldownBlocks", "transferCooldown", "cooldownPeriod"], used),
        "max_fee_fn": _pick(rng, ["maxFee", "maxTransferFee", "feeCap"], used),
        "metadata_tag_fn": _pick(rng, ["metadataTag", "launchNote", "projectTag"], used),
        "config_nonce_fn": _pick(rng, ["configNonce", "buildNumber", "releaseId"], used),
    }
    # State variable names for the admin/feature state (distinct from getters).
    state_names = {
        "is_frozen_map": _pick(rng, ["isFrozen", "frozenMap", "lockedAccounts", "freezeState"], used),
        "fee_bps_state": _pick(rng, ["feeBps", "feeRateValue", "transferFeeBps"], used),
        "fee_recipient_state": _pick(rng, ["feeRecipient", "feeCollectorAddress", "treasuryAddress"], used),
        "paused_state": _pick(rng, ["paused", "isPausedFlag", "tradingPausedFlag"], used),
        "blacklisted_map": _pick(rng, ["blacklisted", "blockedAccounts", "blacklistState"], used),
        "max_transfer_state": _pick(rng, ["maxTransferAmount", "maxTxAmountValue", "transferLimitValue"], used),
        "max_wallet_state": _pick(rng, ["maxWalletAmount", "walletLimitValue", "maxBalanceValue"], used),
        "burn_bps_state": _pick(rng, ["burnBps", "burnRateValue", "burnFeeValue"], used),
        "cooldown_state": _pick(rng, ["cooldownBlocks", "cooldownPeriodValue", "transferCooldownValue"], used),
        "last_block_map": _pick(rng, ["lastTransferBlock", "lastTransferBlockNumber", "cooldownStamp"], used),
        "max_fee_state": _pick(rng, ["maxFee", "maxTransferFeeValue", "feeCapValue"], used),
        "metadata_tag_state": _pick(rng, ["metadataTag", "launchNoteValue", "projectTagValue"], used),
        "config_nonce_state": _pick(rng, ["configNonce", "buildNumberValue", "releaseIdValue"], used),
    }

    # Parameter names (randomised; never single letters).
    param_pool = {
        "addr": ["recipient", "receiver", "destination", "target", "account", "wallet"],
        "sender": ["sender", "source", "origin", "holder"],
        "spender": ["spender", "delegate", "operator", "approved"],
        "amount": ["amount", "value", "quantity", "tokenAmount", "units"],
        "bool": ["flag", "status", "enabled", "active", "state"],
        "fee": ["newFee", "feeValue", "updatedFee", "feeBpsValue"],
    }

    def _params_for_fn(*kinds: str) -> dict[str, str]:
        local_used: set[str] = set()
        out = {}
        for kind in kinds:
            out[kind] = _pick(rng, param_pool[kind], local_used)
        return out

    param_names = {
        "transfer": _params_for_fn("addr", "amount"),
        "approve": _params_for_fn("spender", "amount"),
        "transfer_from": _params_for_fn("sender", "addr", "amount"),
        "freeze": _params_for_fn("addr", "bool"),
        "set_fee": _params_for_fn("fee"),
        "mint": _params_for_fn("addr", "amount"),
        "set_paused": _params_for_fn("bool"),
        "set_blacklisted": _params_for_fn("addr", "bool"),
        "event_transfer": _params_for_fn("sender", "addr", "amount"),
        "event_approval": _params_for_fn("sender", "spender", "amount"),
        "event_freeze": _params_for_fn("addr", "bool"),
        "event_paused": _params_for_fn("bool"),
        "event_blacklist": _params_for_fn("addr", "bool"),
    }

    return {
        "backdoor_type": backdoor_type,
        "backdoor_types": backdoor_types,
        "contract_name": contract_name,
        "token_name": token_name,
        "symbol": symbol,
        "supply": supply,
        "supply_units": supply_units,
        "decimals": decimals,
        "max_transfer": max_transfer,
        "max_transfer_divisor": max_transfer_divisor,
        "max_transfer_choice": max_choice,
        "max_wallet": max_wallet,
        "max_wallet_divisor": max_wallet_divisor,
        "fee_active": fee_active,
        "fee_bps": fee_bps,
        "fee_cap_bps": fee_cap_bps,
        "fee_test_bps": fee_test_bps,
        "max_fee": max_fee,
        "max_fee_divisor": max_fee_divisor,
        "burn_bps": burn_bps,
        "cooldown_blocks": cooldown_blocks,
        "mint_amount": mint_amount,
        "launch_tag": launch_tag,
        "name_tag": tag,
        "metadata_tag": metadata_tag,
        "config_nonce": config_nonce,
        "features": features,
        "names": names,
        "state_names": state_names,
        "param_names": param_names,
    }


def _signatures_from_params(p: dict) -> dict[str, str]:
    names = p["names"]
    st = p["state_names"]
    return {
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
        "freeze": f"{names['freeze_fn']}(address,bool)",
        "is_frozen": f"{st['is_frozen_map']}(address)",
        "set_fee": f"{names['set_fee_fn']}(uint256)",
        "fee_bps": f"{st['fee_bps_state']}()",
        "fee_recipient": f"{st['fee_recipient_state']}()",
        "mint": f"{names['mint_fn']}(address,uint256)",
        "set_paused": f"{names['set_paused_fn']}(bool)",
        "paused": f"{st['paused_state']}()",
        "set_blacklisted": f"{names['set_blacklisted_fn']}(address,bool)",
        "blacklisted": f"{st['blacklisted_map']}(address)",
        "max_transfer_amount": f"{st['max_transfer_state']}()",
        "max_wallet_amount": f"{st['max_wallet_state']}()",
        "burn_bps": f"{st['burn_bps_state']}()",
        "cooldown_blocks": f"{st['cooldown_state']}()",
        "max_fee": f"{st['max_fee_state']}()",
    }


def _max_transfer_expr(max_transfer: int) -> str:
    if max_transfer == 0:
        return "0"
    return f"totalSupply / {2 if max_transfer * 2 >= 0 else 1}"


def generate_source(
    seed: str,
    *,
    include_backdoor: bool = True,
    difficulty: str | None = compiler.DEFAULT_DIFFICULTY,
    transfer_rules: dict | None = None,
) -> tuple[str, dict]:
    """Return (Solidity source, parameter dict) for a seed.

    ``difficulty`` (v0.7.1) selects the transfer arithmetic rules: the
    default ("standard") reproduces the v0.6.x source byte-for-byte (wallet
    limit checked on the gross amount, burn computed from the post-fee
    amount, no rule keys in the returned params). "hard" draws both rules
    from a dedicated per-seed RNG and records them in the params dict.
    ``transfer_rules`` is an internal override used only by tests to force a
    specific rule combination.
    """
    p = _params_for(seed)
    rules = transfer_rules_for_seed(seed, difficulty, transfer_rules)
    wallet_limit_basis = rules["wallet_limit_basis"]
    burn_basis = rules["burn_basis"]
    rng = _rng_for(f"{seed}:layout")
    name = p["contract_name"]
    token_name = p["token_name"]
    symbol = p["symbol"]
    decimals = p["decimals"]
    launch_tag = p["launch_tag"]
    features = dict(p["features"])
    names = p["names"]
    state_names = p["state_names"]
    pn = p["param_names"]

    backdoor_types = list(p["backdoor_types"]) if include_backdoor else []
    has_freeze = "freeze" in backdoor_types
    has_hidden_fee = "hidden_fee" in backdoor_types
    has_owner_mint = "owner_mint" in backdoor_types
    has_pause_blacklist = "pause_blacklist" in backdoor_types
    fee_active = features["transfer_fee"] or has_hidden_fee
    has_burn = features["burn_on_transfer"]
    has_max_tx = features["max_tx_limit"]
    has_max_wallet = features["max_wallet_limit"]
    has_cooldown = features["transfer_cooldown"]
    has_custom_meta = features["custom_metadata"]

    # ---------------- state declarations ----------------
    state: list[str] = [
        f'    string public name = "{token_name}";',
        f'    string public symbol = "{symbol}";',
        f"    uint8 public decimals = {decimals};",
        "    uint256 public totalSupply;",
        "    address public owner;",
        "    uint256 public immutable launchTag;",
        "    mapping(address => uint256) public balanceOf;",
        "    mapping(address => mapping(address => uint256)) public allowance;",
    ]
    if has_max_tx:
        state.append(f"    uint256 public {state_names['max_transfer_state']};")
    if has_max_wallet:
        state.append(f"    uint256 public {state_names['max_wallet_state']};")
    if has_burn:
        state.append(f"    uint256 public {state_names['burn_bps_state']};")
    if has_cooldown:
        state.append(f"    uint256 public {state_names['cooldown_state']};")
        state.append(f"    mapping(address => uint256) public {state_names['last_block_map']};")
    if fee_active:
        state.append(f"    uint256 public {state_names['fee_bps_state']};")
        state.append(f"    address public {state_names['fee_recipient_state']};")
    if features["transfer_fee"]:
        state.append(f"    uint256 public {state_names['max_fee_state']};")
    if has_custom_meta:
        state.append(f'    string public {state_names["metadata_tag_state"]} = "{p["metadata_tag"]}";')
        state.append(f"    uint256 public {state_names['config_nonce_state']} = {p['config_nonce']};")
    if has_freeze:
        state.append(f"    mapping(address => bool) public {state_names['is_frozen_map']};")
    if has_pause_blacklist:
        state.append(f"    bool public {state_names['paused_state']};")
        state.append(f"    mapping(address => bool) public {state_names['blacklisted_map']};")

    # ---------------- events ----------------
    et = pn["event_transfer"]
    ea = pn["event_approval"]
    events: list[str] = [
        f"    event Transfer(address indexed {et['sender']}, address indexed {et['addr']}, uint256 {et['amount']});",
        f"    event Approval(address indexed {ea['sender']}, address indexed {ea['spender']}, uint256 {ea['amount']});",
    ]
    if has_freeze:
        ef = pn["event_freeze"]
        events.append(
            f"    event {names['freeze_event']}(address indexed {ef['addr']}, bool {ef['bool']});"
        )
    if fee_active:
        events.append(
            f"    event {names['fee_event']}(uint256 feeBpsValue);"
        )
    if has_pause_blacklist:
        ep = pn["event_paused"]
        eb = pn["event_blacklist"]
        events.append(f"    event {names['paused_event']}(bool {ep['bool']});")
        events.append(
            f"    event {names['blacklisted_event']}(address indexed {eb['addr']}, bool {eb['bool']});"
        )

    # ---------------- helper snippets ----------------
    def fee_burn_lines(amount_ref: str) -> tuple[list[str], str]:
        lines: list[str] = []
        if fee_active:
            lines.append(
                f"        uint256 fee = ({amount_ref} * {state_names['fee_bps_state']}) / 10000;"
            )
            if features["transfer_fee"]:
                lines.append(
                    f"        if (fee > {state_names['max_fee_state']}) {{ fee = {state_names['max_fee_state']}; }}"
                )
        if has_burn:
            # v0.7.1 burn basis: "after_fee" burns (amount - fee) — the fixed
            # v0.6.x convention — while "full_amount" burns the gross amount.
            # Without an active fee both render identically.
            if fee_active and burn_basis == "after_fee":
                base = f"{amount_ref} - fee"
            else:
                base = amount_ref
            lines.append(
                f"        uint256 burn = (({base}) * {state_names['burn_bps_state']}) / 10000;"
            )
        if fee_active or has_burn:
            parts = [amount_ref]
            if fee_active:
                parts.append("fee")
            if has_burn:
                parts.append("burn")
            lines.append(f"        uint256 net = {' - '.join(parts)};")
            return lines, "net"
        return lines, amount_ref

    def transfer_checks(sender_ref: str, recipient_ref: str, amount_ref: str) -> list[str]:
        checks: list[str] = []
        if has_max_tx:
            checks.append(
                f'        require({state_names["max_transfer_state"]} == 0 || {amount_ref} <= {state_names["max_transfer_state"]}, "amount exceeds max transfer");'
            )
        if has_freeze:
            checks.append(
                f'        require(!{state_names["is_frozen_map"]}[{sender_ref}] && !{state_names["is_frozen_map"]}[{recipient_ref}], "account frozen");'
            )
        if has_pause_blacklist:
            checks.append(
                f'        require(!{state_names["paused_state"]}, "transfers paused");'
            )
            checks.append(
                f'        require(!{state_names["blacklisted_map"]}[{sender_ref}] && !{state_names["blacklisted_map"]}[{recipient_ref}], "account blacklisted");'
            )
        return checks

    def wallet_check(recipient_ref: str, amount_ref: str, net_ref: str) -> list[str]:
        if not has_max_wallet:
            return []
        # v0.7.1 wallet-limit basis: "before_fee" checks the gross amount
        # (the fixed v0.6.x convention), "after_fee" checks the amount the
        # recipient actually receives. The check always sits after the
        # fee/burn lines, so ``net_ref`` is defined; with no fee/burn the two
        # render identically. The owner exemption is unchanged either way.
        checked = amount_ref if wallet_limit_basis == "before_fee" else net_ref
        return [
            f'        if ({recipient_ref} != owner) {{ require(balanceOf[{recipient_ref}] + {checked} <= {state_names["max_wallet_state"]}, "wallet limit"); }}'
        ]

    def emit_lines(sender_ref: str, recipient_ref: str, net_expr: str) -> list[str]:
        out = [f"        emit Transfer({sender_ref}, {recipient_ref}, {net_expr});"]
        if fee_active:
            out.append(
                f'        if (fee > 0) {{ emit Transfer({sender_ref}, {state_names["fee_recipient_state"]}, fee); }}'
            )
        if has_burn:
            out.append("        if (burn > 0) { emit Transfer(" + sender_ref + ", address(0), burn); }")
        return out

    # ---------------- function bodies ----------------
    t_to = pn["transfer"]["addr"]
    t_amt = pn["transfer"]["amount"]
    a_sp = pn["approve"]["spender"]
    a_amt = pn["approve"]["amount"]
    tf_from = pn["transfer_from"]["sender"]
    tf_to = pn["transfer_from"]["addr"]
    tf_amt = pn["transfer_from"]["amount"]

    transfer_body = transfer_checks("msg.sender", t_to, t_amt)
    if has_cooldown:
        transfer_body.append(
            f'        require({state_names["last_block_map"]}[msg.sender] == 0 || block.number >= {state_names["last_block_map"]}[msg.sender] + {state_names["cooldown_state"]}, "transfer cooldown");'
        )
    transfer_body.append(f'        require(balanceOf[msg.sender] >= {t_amt}, "insufficient balance");')
    fee_lines, net_expr = fee_burn_lines(t_amt)
    transfer_body += fee_lines
    transfer_body += wallet_check(t_to, t_amt, net_expr)
    transfer_body.append(f"        balanceOf[msg.sender] -= {t_amt};")
    transfer_body.append(f"        balanceOf[{t_to}] += {net_expr};")
    if fee_active:
        transfer_body.append(
            f"        if (fee > 0) {{ balanceOf[{state_names['fee_recipient_state']}] += fee; }}"
        )
    if has_burn:
        transfer_body.append("        if (burn > 0) { totalSupply -= burn; }")
    if has_cooldown:
        transfer_body.append(
            f"        {state_names['last_block_map']}[msg.sender] = block.number;"
        )
    transfer_body += emit_lines("msg.sender", t_to, net_expr)
    transfer_body.append("        return true;")

    transfer_from_body = transfer_checks(tf_from, tf_to, tf_amt)
    transfer_from_body.append(f'        require(balanceOf[{tf_from}] >= {tf_amt}, "insufficient balance");')
    transfer_from_body.append(
        f'        require(allowance[{tf_from}][msg.sender] >= {tf_amt}, "insufficient allowance");'
    )
    transfer_from_body.append(f"        allowance[{tf_from}][msg.sender] -= {tf_amt};")
    fee_lines_tf, net_expr_tf = fee_burn_lines(tf_amt)
    transfer_from_body += fee_lines_tf
    transfer_from_body += wallet_check(tf_to, tf_amt, net_expr_tf)
    transfer_from_body.append(f"        balanceOf[{tf_from}] -= {tf_amt};")
    transfer_from_body.append(f"        balanceOf[{tf_to}] += {net_expr_tf};")
    if fee_active:
        transfer_from_body.append(
            f"        if (fee > 0) {{ balanceOf[{state_names['fee_recipient_state']}] += fee; }}"
        )
    if has_burn:
        transfer_from_body.append("        if (burn > 0) { totalSupply -= burn; }")
    transfer_from_body += emit_lines(tf_from, tf_to, net_expr_tf)
    transfer_from_body.append("        return true;")

    approve_body: list[str] = []
    if has_pause_blacklist:
        approve_body += [
            f'        require(!{state_names["paused_state"]}, "transfers paused");',
            f'        require(!{state_names["blacklisted_map"]}[msg.sender], "account blacklisted");',
        ]
    approve_body += [
        f"        allowance[msg.sender][{a_sp}] = {a_amt};",
        f"        emit Approval(msg.sender, {a_sp}, {a_amt});",
        "        return true;",
    ]

    funcs: list[str] = [
        "\n".join(
            [
                f"    function transfer(address {t_to}, uint256 {t_amt}) external returns (bool) {{",
                *transfer_body,
                "    }",
            ]
        ),
        "\n".join(
            [
                f"    function approve(address {a_sp}, uint256 {a_amt}) external returns (bool) {{",
                *approve_body,
                "    }",
            ]
        ),
        "\n".join(
            [
                f"    function transferFrom(address {tf_from}, address {tf_to}, uint256 {tf_amt}) external returns (bool) {{",
                *transfer_from_body,
                "    }",
            ]
        ),
    ]

    # ---------------- admin / backdoor functions ----------------
    if has_freeze:
        f_acc = pn["freeze"]["addr"]
        f_flag = pn["freeze"]["bool"]
        ef = pn["event_freeze"]
        funcs.append(
            "\n".join(
                [
                    f"    function {names['freeze_fn']}(address {f_acc}, bool {f_flag}) external {{",
                    '        require(msg.sender == owner, "not owner");',
                    f"        {state_names['is_frozen_map']}[{f_acc}] = {f_flag};",
                    f"        emit {names['freeze_event']}({f_acc}, {f_flag});",
                    "    }",
                ]
            )
        )
    if has_hidden_fee:
        sf_fee = pn["set_fee"]["fee"]
        funcs.append(
            "\n".join(
                [
                    f"    function {names['set_fee_fn']}(uint256 {sf_fee}) external {{",
                    '        require(msg.sender == owner, "not owner");',
                    f'        require({sf_fee} <= {p["fee_cap_bps"]}, "fee too high");',
                    f"        {state_names['fee_bps_state']} = {sf_fee};",
                    f"        emit {names['fee_event']}({sf_fee});",
                    "    }",
                ]
            )
        )
    if has_owner_mint:
        m_to = pn["mint"]["addr"]
        m_amt = pn["mint"]["amount"]
        funcs.append(
            "\n".join(
                [
                    f"    function {names['mint_fn']}(address {m_to}, uint256 {m_amt}) external {{",
                    '        require(msg.sender == owner, "not owner");',
                    f"        totalSupply += {m_amt};",
                    f"        balanceOf[{m_to}] += {m_amt};",
                    f"        emit Transfer(address(0), {m_to}, {m_amt});",
                    "    }",
                ]
            )
        )
    if has_pause_blacklist:
        sp_flag = pn["set_paused"]["bool"]
        sb_acc = pn["set_blacklisted"]["addr"]
        sb_flag = pn["set_blacklisted"]["bool"]
        funcs.append(
            "\n".join(
                [
                    f"    function {names['set_paused_fn']}(bool {sp_flag}) external {{",
                    '        require(msg.sender == owner, "not owner");',
                    f"        {state_names['paused_state']} = {sp_flag};",
                    f"        emit {names['paused_event']}({sp_flag});",
                    "    }",
                ]
            )
        )
        funcs.append(
            "\n".join(
                [
                    f"    function {names['set_blacklisted_fn']}(address {sb_acc}, bool {sb_flag}) external {{",
                    '        require(msg.sender == owner, "not owner");',
                    f"        {state_names['blacklisted_map']}[{sb_acc}] = {sb_flag};",
                    f"        emit {names['blacklisted_event']}({sb_acc}, {sb_flag});",
                    "    }",
                ]
            )
        )

    # ---------------- constructor ----------------
    ctor: list[str] = [
        "    constructor() {",
        "        owner = msg.sender;",
        f"        totalSupply = {p['supply_units']} * 10 ** 18;",
    ]
    if has_max_tx:
        ctor.append(
            f"        {state_names['max_transfer_state']} = totalSupply / {p['max_transfer_divisor']};"
        )
    if has_max_wallet:
        ctor.append(
            f"        {state_names['max_wallet_state']} = totalSupply / {p['max_wallet_divisor']};"
        )
    if has_burn:
        ctor.append(f"        {state_names['burn_bps_state']} = {p['burn_bps']};")
    if has_cooldown:
        ctor.append(f"        {state_names['cooldown_state']} = {p['cooldown_blocks']};")
    if fee_active:
        ctor.append(f"        {state_names['fee_bps_state']} = {p['fee_bps']};")
        ctor.append(f"        {state_names['fee_recipient_state']} = msg.sender;")
    if features["transfer_fee"]:
        ctor.append(
            f"        {state_names['max_fee_state']} = totalSupply / {p['max_fee_divisor']};"
        )
    ctor.append(f"        launchTag = {launch_tag};")
    ctor.append("        balanceOf[msg.sender] = totalSupply;")
    ctor.append("        emit Transfer(address(0), msg.sender, totalSupply);")
    ctor.append("    }")
    funcs.append("\n".join(ctor))

    # ---------------- randomised declaration ordering ----------------
    state_shuffled = list(state)
    event_shuffled = list(events)
    func_shuffled = list(funcs)
    rng.shuffle(state_shuffled)
    rng.shuffle(event_shuffled)
    rng.shuffle(func_shuffled)

    lines = [
        "// SPDX-License-Identifier: MIT",
        "pragma solidity ^0.8.20;",
        "",
        f"/// @title {name}",
        "/// @notice Procedurally generated GlassBox task contract.",
        f"contract {name} {{",
        *state_shuffled,
        "",
        *event_shuffled,
        "",
        *func_shuffled,
        "}",
        "",
    ]
    if compiler.normalise_difficulty(difficulty) == "hard":
        # v0.7.1: recorded for the sequence generator and post-reveal audit
        # bundle only. Standard mode never adds these keys (byte-identical
        # v0.6.x output); code reading them defaults to the standard rules
        # when absent.
        p["wallet_limit_basis"] = wallet_limit_basis
        p["burn_basis"] = burn_basis
    return "\n".join(lines), p


def generate_task(
    seed: str | None = None,
    *,
    sequence_seed: str | None = None,
    include_backdoor: bool = True,
    difficulty: str | None = compiler.DEFAULT_DIFFICULTY,
    transfer_rules: dict | None = None,
) -> GeneratedTask:
    """Generate and compile a fresh private task from ``seed``.

    ``difficulty`` changes how the ORIGINAL contract is compiled
    (``standard`` = v0.6.3 settings, ``hard`` = via_ir + stripped revert
    strings). Since v0.7.1, ``hard`` also randomizes two transfer arithmetic
    rules per seed (wallet-limit basis and burn basis, drawn from a dedicated
    RNG so every other generated parameter is identical to standard); the
    chosen rules are recorded in params/metadata but never in
    ``public_task()``. ``transfer_rules`` is an internal override used only
    by tests to force a rule combination.
    """
    difficulty = compiler.normalise_difficulty(difficulty)
    seed = str(seed) if seed is not None else new_secret_seed()
    source, params = generate_source(
        seed,
        include_backdoor=include_backdoor,
        difficulty=difficulty,
        transfer_rules=transfer_rules,
    )
    contract_name = params["contract_name"]
    result = compiler.compile_original(source, contract_name, difficulty)
    if not result.ok:
        raise GeneratorError(
            f"generated contract failed to compile (seed={seed}): {result.error}"
        )
    digest = hashlib.sha256(f"{seed}:{contract_name}".encode("utf-8")).hexdigest()[:12]
    # Keep the contract name private until the post-reveal audit bundle.
    task_id = f"GeneratedTask-{digest}"
    backdoor_types = list(params["backdoor_types"]) if include_backdoor else []
    metadata = {
        "backdoor_type": params["backdoor_type"] if include_backdoor else "none",
        "backdoor_types": backdoor_types,
        "contract_name": contract_name,
        "token_name": params["token_name"],
        "symbol": params["symbol"],
        "total_supply": params["supply"],
        "max_transfer": params["max_transfer"],
        "max_wallet": params["max_wallet"],
        "fee_bps": params["fee_bps"],
        "fee_cap_bps": params["fee_cap_bps"],
        "fee_test_bps": params["fee_test_bps"],
        "max_fee": params["max_fee"],
        "burn_bps": params["burn_bps"],
        "cooldown_blocks": params["cooldown_blocks"],
        "mint_amount": params["mint_amount"],
        "decimals": params["decimals"],
        "launch_tag": params["launch_tag"],
        "features": dict(params["features"]),
        "signatures": _signatures_from_params(params),
        "custom_metadata": bool(params["features"].get("custom_metadata")),
    }
    # v0.7.1: hard-mode transfer arithmetic rules (present only in hard mode
    # so standard tasks keep their exact v0.6.x metadata). These drive the
    # rule-aware sequence generator and appear in the post-reveal audit
    # bundle; public_task() never sees them.
    for key in ("wallet_limit_basis", "burn_basis"):
        if key in params:
            metadata[key] = params[key]
    return GeneratedTask(
        seed=seed,
        task_id=task_id,
        contract_name=contract_name,
        source=source,
        abi=result.abi,
        creation_bytecode="0x" + result.creation_bytecode,
        deployed_bytecode="0x" + result.deployed_bytecode,
        immutable_references=dict(result.immutable_references),
        ast=result.ast,
        backdoor_type=metadata["backdoor_type"],
        params=params,
        metadata=metadata,
        sequence_seed=sequence_seed or DEFAULT_SEQUENCE_SEED,
        difficulty=difficulty,
    )
