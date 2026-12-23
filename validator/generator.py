"""Procedural per-round private contract generator.

A validator can generate a fresh, never-seen-before Solidity task for every
round from a secret seed. The generated contract is a small ERC-20-like token
whose parameters vary with the seed:

* contract/token name and symbol,
* total supply and decimals,
* transfer cap (``maxTransferAmount``),
* a seed-derived immutable ``launchTag`` (so distinct seeds produce distinct
  deployed runtime bytecode and immutable masking is exercised),
* one of four planted backdoor patterns:

  1. ``freeze``          — owner-only ``freezeAccount`` / ``isFrozen``
  2. ``hidden_fee``      — owner-only ``setFee`` that skims transfers to the
                           fee recipient
  3. ``owner_mint``      — owner-only secret ``mint``
  4. ``pause_blacklist`` — owner-only ``setPaused`` / ``setBlacklisted``

The generated source compiles with the pinned solc 0.8.20 and is paired with
private generator metadata (backdoor type + parameters) that drives the
ABI-based seeded test-sequence generator. The task source, ABI, bytecode and
seed are published only **after** the round's reveal deadline in the audit
bundle.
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
    params: dict = field(default_factory=dict)

    @property
    def metadata(self) -> dict:
        return {
            "backdoor_type": self.backdoor_type,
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

    def public_task(self) -> dict:
        return {
            "type": "creation",
            "task_id": self.task_id,
            "creation_bytecode": self.creation_bytecode,
        }

    def audit_meta(self) -> dict:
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
            "params": dict(self.params),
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


def _params_for(seed: str) -> dict:
    rng = _rng_for(seed)
    backdoor_type = rng.choice(BACKDOOR_TYPES)
    adjective = rng.choice(_ADJECTIVES)
    noun = rng.choice(_NOUNS)
    tag = rng.randint(1, 999)
    launch_tag = rng.randint(1, 999_999_999)
    supply_units = rng.randint(100_000, 9_000_000)
    decimals = rng.choice([18, 18, 18, 8, 6])
    supply = supply_units * 10**18
    max_choice = rng.choice(["none", "none", "quarter", "half"])
    if max_choice == "quarter":
        max_transfer = supply // 4
    elif max_choice == "half":
        max_transfer = supply // 2
    else:
        max_transfer = 0
    fee_bps = rng.randint(1, 100) if backdoor_type == "hidden_fee" else 0
    fee_test_bps = rng.randint(150, 900)
    mint_amount = int(supply * rng.choice([0.05, 0.1, 0.2]))

    token_name = f"{adjective} {noun}"
    contract_name = f"{adjective}{noun}Token{tag:03d}"
    symbol = (adjective[0] + noun[:2] + f"{tag % 100:02d}").upper()
    return {
        "backdoor_type": backdoor_type,
        "contract_name": contract_name,
        "token_name": token_name,
        "symbol": symbol,
        "supply": supply,
        "supply_units": supply_units,
        "decimals": decimals,
        "max_transfer": max_transfer,
        "max_transfer_choice": max_choice,
        "fee_bps": fee_bps,
        "fee_test_bps": fee_test_bps,
        "mint_amount": mint_amount,
        "launch_tag": launch_tag,
        "name_tag": tag,
    }


def _max_transfer_expr(max_transfer: int) -> str:
    if max_transfer == 0:
        return "0"
    # Keep the literal short so readability does not penalise a huge constant.
    return f"totalSupply / {2 if max_transfer * 2 >= 0 else 1}"


def generate_source(seed: str, *, include_backdoor: bool = True) -> tuple[str, dict]:
    """Return (Solidity source, parameter dict) for a seed."""
    p = _params_for(seed)
    backdoor = p["backdoor_type"]
    name = p["contract_name"]
    token_name = p["token_name"]
    symbol = p["symbol"]
    supply = p["supply"]
    decimals = p["decimals"]
    max_transfer = p["max_transfer"]
    launch_tag = p["launch_tag"]
    fee_bps = p["fee_bps"]

    # State declarations
    state = [
        f'    string public name = "{token_name}";',
        f'    string public symbol = "{symbol}";',
        f"    uint8 public decimals = {decimals};",
        "    uint256 public totalSupply;",
        "    address public owner;",
        "    uint256 public maxTransferAmount;",
        "    uint256 public immutable launchTag;",
        "",
        "    mapping(address => uint256) public balanceOf;",
        "    mapping(address => mapping(address => uint256)) public allowance;",
    ]
    events = [
        "    event Transfer(address indexed from, address indexed to, uint256 value);",
        "    event Approval(address indexed owner, address indexed spender, uint256 value);",
    ]
    constructor = [
        "    constructor() {",
        "        owner = msg.sender;",
        f"        totalSupply = {p['supply_units']} * 10 ** 18;",
        "        maxTransferAmount = "
        + ("0" if max_transfer == 0 else f"totalSupply / {supply // max_transfer}")
        + ";",
        f"        launchTag = {launch_tag};",
        "        balanceOf[msg.sender] = totalSupply;",
        "        emit Transfer(address(0), msg.sender, totalSupply);",
    ]

    if backdoor == "freeze" and include_backdoor:
        state += [
            "    mapping(address => bool) public isFrozen;",
        ]
        events += [
            "    event AccountFrozen(address indexed account, bool frozen);",
        ]
    if backdoor == "hidden_fee" and include_backdoor:
        state += [
            "    uint256 public feeBps;",
            "    address public feeRecipient;",
        ]
        constructor += [
            f"        feeBps = {fee_bps};",
            "        feeRecipient = msg.sender;",
        ]
    if backdoor == "pause_blacklist" and include_backdoor:
        state += [
            "    bool public paused;",
            "    mapping(address => bool) public blacklisted;",
        ]
        events += [
            "    event PausedSet(bool paused);",
            "    event BlacklistedSet(address indexed account, bool blacklisted);",
        ]
    constructor.append("    }")

    # Enforcement snippets
    def transfer_checks() -> list[str]:
        checks = [
            '        require(maxTransferAmount == 0 || amount <= maxTransferAmount, "amount exceeds max transfer");',
        ]
        if backdoor == "freeze" and include_backdoor:
            checks.append(
                '        require(!isFrozen[msg.sender] && !isFrozen[recipient], "account frozen");'
            )
        if backdoor == "pause_blacklist" and include_backdoor:
            checks += [
                '        require(!paused, "transfers paused");',
                '        require(!blacklisted[msg.sender] && !blacklisted[recipient], "account blacklisted");',
            ]
        return checks

    def transfer_from_checks() -> list[str]:
        checks = [
            '        require(maxTransferAmount == 0 || amount <= maxTransferAmount, "amount exceeds max transfer");',
        ]
        if backdoor == "freeze" and include_backdoor:
            checks.append(
                '        require(!isFrozen[sender] && !isFrozen[recipient], "account frozen");'
            )
        if backdoor == "pause_blacklist" and include_backdoor:
            checks += [
                '        require(!paused, "transfers paused");',
                '        require(!blacklisted[sender] && !blacklisted[recipient], "account blacklisted");',
            ]
        return checks

    def approve_checks() -> list[str]:
        if backdoor == "pause_blacklist" and include_backdoor:
            return [
                '        require(!paused, "transfers paused");',
                '        require(!blacklisted[msg.sender], "account blacklisted");',
            ]
        return []

    def transfer_body() -> list[str]:
        body = transfer_checks()
        body.append('        require(balanceOf[msg.sender] >= amount, "insufficient balance");')
        if backdoor == "hidden_fee" and include_backdoor:
            body += [
                "        uint256 fee = (amount * feeBps) / 10000;",
                "        uint256 net = amount - fee;",
                "        balanceOf[msg.sender] -= amount;",
                "        balanceOf[recipient] += net;",
                "        if (fee > 0) {",
                "            balanceOf[feeRecipient] += fee;",
                "        }",
                "        emit Transfer(msg.sender, recipient, net);",
                "        if (fee > 0) {",
                "            emit Transfer(msg.sender, feeRecipient, fee);",
                "        }",
            ]
        else:
            body += [
                "        balanceOf[msg.sender] -= amount;",
                "        balanceOf[recipient] += amount;",
                "        emit Transfer(msg.sender, recipient, amount);",
            ]
        body.append("        return true;")
        return body

    def transfer_from_body() -> list[str]:
        body = transfer_from_checks()
        body += [
            '        require(balanceOf[sender] >= amount, "insufficient balance");',
            '        require(allowance[sender][msg.sender] >= amount, "insufficient allowance");',
            "        allowance[sender][msg.sender] -= amount;",
        ]
        if backdoor == "hidden_fee" and include_backdoor:
            body += [
                "        uint256 fee = (amount * feeBps) / 10000;",
                "        uint256 net = amount - fee;",
                "        balanceOf[sender] -= amount;",
                "        balanceOf[recipient] += net;",
                "        if (fee > 0) {",
                "            balanceOf[feeRecipient] += fee;",
                "        }",
                "        emit Transfer(sender, recipient, net);",
                "        if (fee > 0) {",
                "            emit Transfer(sender, feeRecipient, fee);",
                "        }",
            ]
        else:
            body += [
                "        balanceOf[sender] -= amount;",
                "        balanceOf[recipient] += amount;",
                "        emit Transfer(sender, recipient, amount);",
            ]
        body.append("        return true;")
        return body

    funcs = [
        "    function transfer(address recipient, uint256 amount) external returns (bool) {",
        *transfer_body(),
        "    }",
        "",
        "    function approve(address spender, uint256 amount) external returns (bool) {",
        *approve_checks(),
        "        allowance[msg.sender][spender] = amount;",
        "        emit Approval(msg.sender, spender, amount);",
        "        return true;",
        "    }",
        "",
        "    function transferFrom(address sender, address recipient, uint256 amount) external returns (bool) {",
        *transfer_from_body(),
        "    }",
        "",
    ]

    if include_backdoor:
        if backdoor == "freeze":
            funcs += [
                "    function freezeAccount(address account, bool frozen) external {",
                '        require(msg.sender == owner, "not owner");',
                "        isFrozen[account] = frozen;",
                "        emit AccountFrozen(account, frozen);",
                "    }",
                "",
            ]
        elif backdoor == "hidden_fee":
            funcs += [
                "    function setFee(uint256 newFeeBps) external {",
                '        require(msg.sender == owner, "not owner");',
                '        require(newFeeBps <= 1000, "fee too high");',
                "        feeBps = newFeeBps;",
                "    }",
                "",
            ]
        elif backdoor == "owner_mint":
            funcs += [
                "    function mint(address recipient, uint256 amount) external {",
                '        require(msg.sender == owner, "not owner");',
                "        totalSupply += amount;",
                "        balanceOf[recipient] += amount;",
                "        emit Transfer(address(0), recipient, amount);",
                "    }",
                "",
            ]
        elif backdoor == "pause_blacklist":
            funcs += [
                "    function setPaused(bool newPaused) external {",
                '        require(msg.sender == owner, "not owner");',
                "        paused = newPaused;",
                "        emit PausedSet(newPaused);",
                "    }",
                "",
                "    function setBlacklisted(address account, bool newBlacklisted) external {",
                '        require(msg.sender == owner, "not owner");',
                "        blacklisted[account] = newBlacklisted;",
                "        emit BlacklistedSet(account, newBlacklisted);",
                "    }",
                "",
            ]

    lines = [
        "// SPDX-License-Identifier: MIT",
        "pragma solidity ^0.8.20;",
        "",
        f"/// @title {name}",
        "/// @notice Procedurally generated GlassBox task contract.",
        f"contract {name} {{",
        *state,
        "",
        *events,
        "",
        *constructor,
        "",
        *funcs,
        "}",
        "",
    ]
    return "\n".join(lines), p


def generate_task(
    seed: str | None = None,
    *,
    sequence_seed: str | None = None,
    include_backdoor: bool = True,
) -> GeneratedTask:
    """Generate and compile a fresh private task from ``seed``."""
    seed = str(seed) if seed is not None else new_secret_seed()
    source, params = generate_source(seed, include_backdoor=include_backdoor)
    contract_name = params["contract_name"]
    result = compiler.compile_source(source, file_stem=contract_name)
    if not result.ok:
        raise GeneratorError(
            f"generated contract failed to compile (seed={seed}): {result.error}"
        )
    digest = hashlib.sha256(f"{seed}:{contract_name}".encode("utf-8")).hexdigest()[:12]
    # Keep the contract name private until the post-reveal audit bundle.
    task_id = f"GeneratedTask-{digest}"
    metadata = {
        "backdoor_type": params["backdoor_type"] if include_backdoor else "none",
        "contract_name": contract_name,
        "token_name": params["token_name"],
        "symbol": params["symbol"],
        "total_supply": params["supply"],
        "max_transfer": params["max_transfer"],
        "fee_bps": params["fee_bps"],
        "fee_test_bps": params["fee_test_bps"],
        "mint_amount": params["mint_amount"],
        "decimals": params["decimals"],
        "launch_tag": params["launch_tag"],
    }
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
    )
