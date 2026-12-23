"""Runtime bytecode + initial storage snapshots ("runtime" tasks).

Milestone 1 tasks supplied the original as *creation* bytecode: deploying it
on a fresh Anvil ran the constructor and produced the initial state. A
Milestone 2 task can instead be a contract that already exists on a live
chain. For those we capture:

* the deployed runtime bytecode (``eth_getCode``),
* the initial storage mapping (slot -> value) as it existed after the
  constructor ran,
* optional account balance / nonce and the contract/deployer address.

Two supported capture paths:

1. :func:`snapshot_from_anvil_deployment` — deploy creation bytecode on a
   local reference Anvil and dump the resulting runtime code and storage.
2. :func:`snapshot_from_fork` — start Anvil forked from a remote JSON-RPC
   endpoint at a pinned block (``--fork-url`` / ``--fork-block-number``) and
   read code/storage for an address.

A captured task is materialised into an isolated EVM with ``anvil_setCode``
and ``anvil_setStorageAt`` so constructor-initialised storage (owner,
totalSupply, balances) is preserved without running the constructor.
"""

from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .differential_replay import Anvil, AnvilError, deploy_raw

ZERO_WORD = "0x" + "00" * 32


class SnapshotError(RuntimeError):
    pass


def _strip_0x(value: str) -> str:
    value = str(value).strip()
    return value[2:] if value.lower().startswith("0x") else value


def normalize_hex(value: str) -> str:
    """Normalise a hex quantity to lowercase 0x-prefixed form."""
    return "0x" + _strip_0x(value).lower()


def normalize_word(value: str) -> str:
    """Normalise a 32-byte storage word to lowercase 0x + 64 hex chars."""
    body = _strip_0x(value).lower()
    if len(body) < 64:
        body = body.rjust(64, "0")
    if len(body) != 64:
        raise ValueError(f"storage word must be at most 32 bytes: {value!r}")
    return "0x" + body


def normalize_slot(slot) -> str:
    """Normalise a storage slot key (int, decimal/hex str) to a 32-byte word."""
    if isinstance(slot, int):
        return "0x" + format(slot, "064x")
    text = str(slot).strip()
    if text.lower().startswith("0x"):
        return normalize_word(text)
    # Plain decimal string.
    return "0x" + format(int(text), "064x")


def normalize_address(address: str) -> str:
    body = _strip_0x(address).lower()
    if len(body) != 40:
        raise ValueError(f"invalid address: {address!r}")
    return "0x" + body


@dataclass
class RuntimeTask:
    """A deployed-contract task: runtime bytecode + initial storage snapshot."""

    task_id: str
    runtime_bytecode: str
    storage: dict[str, str] = field(default_factory=dict)
    address: str | None = None
    deployer: str | None = None
    balance: int = 0
    nonce: int = 0
    abi: list = field(default_factory=list)
    type: str = "runtime"
    metadata: dict = field(default_factory=dict)
    source: str = ""

    def normalized(self) -> "RuntimeTask":
        storage = {
            normalize_slot(slot): normalize_word(value)
            for slot, value in self.storage.items()
            if int(_strip_0x(value) or "0", 16) != 0
        }
        return RuntimeTask(
            task_id=self.task_id,
            runtime_bytecode=normalize_hex(self.runtime_bytecode),
            storage=dict(sorted(storage.items())),
            address=normalize_address(self.address) if self.address else None,
            deployer=normalize_address(self.deployer) if self.deployer else None,
            balance=int(self.balance),
            nonce=int(self.nonce),
            abi=list(self.abi or []),
            type=self.type,
            metadata=dict(self.metadata or {}),
            source=self.source,
        )

    def public_dict(self) -> dict:
        """Task payload safe to send to miners (no ABI, no source)."""
        return {
            "type": "runtime",
            "task_id": self.task_id,
            "runtime_bytecode": self.runtime_bytecode,
            "storage": dict(self.storage),
            "address": self.address,
            "deployer": self.deployer,
            "balance": hex(self.balance),
            "nonce": self.nonce,
        }

    def to_dict(self) -> dict:
        payload = self.public_dict()
        payload["abi"] = self.abi
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        if self.source:
            payload["source"] = self.source
        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "RuntimeTask":
        task_type = data.get("type", "runtime")
        if task_type != "runtime":
            raise SnapshotError(f"not a runtime task: type={task_type!r}")
        balance = data.get("balance", 0)
        if isinstance(balance, str):
            balance = int(balance, 16) if balance.lower().startswith("0x") else int(balance)
        return cls(
            task_id=str(data.get("task_id", "runtime-task")),
            runtime_bytecode=normalize_hex(data["runtime_bytecode"]),
            storage=dict(data.get("storage", {})),
            address=data.get("address"),
            deployer=data.get("deployer"),
            balance=int(balance),
            nonce=int(data.get("nonce", 0) or 0),
            abi=list(data.get("abi", []) or []),
            type="runtime",
            metadata=dict(data.get("metadata", {}) or {}),
            source=str(data.get("source", "") or ""),
        ).normalized()


def save_runtime_task(task: RuntimeTask, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(task.to_dict(), indent=2) + "\n", encoding="utf-8")


def load_runtime_task(path: str | Path) -> RuntimeTask:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return RuntimeTask.from_dict(data)


# --------------------------------------------------------------------------
# Storage capture
# --------------------------------------------------------------------------


def _parse_anvil_dump_state(dump_hex: str) -> dict:
    raw = bytes.fromhex(_strip_0x(dump_hex))
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def _storage_from_anvil_dump(dump_hex: str, address: str) -> dict[str, str] | None:
    try:
        data = _parse_anvil_dump_state(dump_hex)
    except Exception:
        return None
    accounts = data.get("accounts", {})
    target = address.lower()
    entry = accounts.get(target) or accounts.get(address)
    if entry is None:
        return None
    storage: dict[str, str] = {}
    for slot, value in (entry.get("storage") or {}).items():
        word = normalize_word(value)
        if int(word, 16) != 0:
            storage[normalize_slot(slot)] = word
    return storage


def dump_anvil_storage(chain: Anvil, address: str) -> dict[str, str] | None:
    """Best-effort full storage dump of an address on a local Anvil."""
    dump, err = chain.rpc("anvil_dumpState", [])
    if err is not None or not dump:
        return None
    return _storage_from_anvil_dump(str(dump), address)


def _remote_rpc(url: str, method: str, params: list, timeout: float = 15.0):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError, ValueError):
        return None, "rpc request failed"
    if "error" in body:
        return None, body["error"]
    return body.get("result"), None


def _storage_via_storage_range(chain: Anvil, address: str) -> dict[str, str] | None:
    """Try ``debug_storageRangeAt`` if the node supports it (not standard Anvil)."""
    block, err = chain.rpc("eth_getBlockByNumber", ["latest", False])
    if err is not None or not block or not block.get("hash"):
        return None
    result, err = chain.rpc(
        "debug_storageRangeAt",
        [block["hash"], 0, address, ZERO_WORD, 1024],
    )
    if err is not None or not isinstance(result, dict):
        return None
    storage: dict[str, str] = {}
    for entry in (result.get("storage") or {}).values():
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        value = entry.get("value")
        if key is None or value is None:
            continue
        word = normalize_word(value)
        if int(word, 16) != 0:
            storage[normalize_slot(key)] = word
    return storage


# --------------------------------------------------------------------------
# Capture paths
# --------------------------------------------------------------------------


def snapshot_from_anvil_deployment(
    creation_hex: str,
    task_id: str = "MysteryToken",
    abi: list | None = None,
) -> RuntimeTask:
    """Deploy creation bytecode on a local Anvil and capture runtime+storage."""
    with Anvil() as chain:
        sender = chain.accounts[0]
        address = deploy_raw(chain, sender, creation_hex)
        code, err = chain.rpc("eth_getCode", [address, "latest"])
        if err is not None or not code or code in ("0x", "0x0"):
            raise SnapshotError(f"deployed contract has no runtime code: {err}")
        storage = dump_anvil_storage(chain, address)
        if storage is None:
            raise SnapshotError("failed to dump Anvil state for deployed contract")
        balance_hex, err = chain.rpc("eth_getBalance", [address, "latest"])
        nonce_hex, err2 = chain.rpc("eth_getTransactionCount", [address, "latest"])
        if err is not None or err2 is not None:
            raise SnapshotError("failed to read account balance/nonce")
        return RuntimeTask(
            task_id=task_id,
            runtime_bytecode=normalize_hex(code),
            storage=storage,
            address=normalize_address(address),
            deployer=normalize_address(sender),
            balance=int(balance_hex, 16),
            nonce=int(nonce_hex, 16),
            abi=list(abi or []),
        ).normalized()


def snapshot_from_fork(
    rpc_url: str,
    address: str,
    block_number: int | None = None,
    task_id: str = "forked-contract",
    abi: list | None = None,
    storage_slots: list | None = None,
) -> RuntimeTask:
    """Fork ``rpc_url`` at ``block_number`` in a local Anvil and snapshot ``address``.

    Storage enumeration tries, in order:
      1. ``debug_storageRangeAt`` on the forked node (if supported),
      2. ``anvil_dumpState`` on the remote endpoint (works when the remote is
         itself Anvil; note the dump reflects the remote's latest state),
      3. explicit ``storage_slots`` read via ``eth_getStorageAt`` on the fork
         (respects the pinned block).
    """
    address = normalize_address(address)
    extra = ["--fork-url", rpc_url]
    if block_number is not None:
        extra += ["--fork-block-number", str(int(block_number))]

    with Anvil(extra_args=extra) as chain:
        code, err = chain.rpc("eth_getCode", [address, "latest"])
        if err is not None:
            raise SnapshotError(f"eth_getCode failed: {err}")
        if not code or code in ("0x", "0x0"):
            raise SnapshotError(f"no code at {address} on fork of {rpc_url}")

        balance_hex, err = chain.rpc("eth_getBalance", [address, "latest"])
        if err is not None:
            raise SnapshotError(f"eth_getBalance failed: {err}")
        nonce_hex, err = chain.rpc("eth_getTransactionCount", [address, "latest"])
        if err is not None:
            raise SnapshotError(f"eth_getTransactionCount failed: {err}")

        storage: dict[str, str] | None = _storage_via_storage_range(chain, address)
        if storage is None:
            remote_dump, _ = _remote_rpc(rpc_url, "anvil_dumpState", [])
            if remote_dump:
                storage = _storage_from_anvil_dump(str(remote_dump), address)
        if storage is None:
            storage = {}
        if storage_slots:
            for raw_slot in storage_slots:
                slot = normalize_slot(raw_slot)
                value, err = chain.rpc("eth_getStorageAt", [address, slot, "latest"])
                if err is not None:
                    raise SnapshotError(f"eth_getStorageAt failed for {slot}: {err}")
                word = normalize_word(value)
                if int(word, 16) != 0:
                    storage[slot] = word
                else:
                    storage.pop(slot, None)

        if not storage and not storage_slots:
            # We could still return an empty snapshot, but for a contract with
            # constructor state that is almost certainly wrong; surface it.
            raise SnapshotError(
                "could not enumerate storage on fork (supply storage_slots or use an Anvil remote)"
            )

        return RuntimeTask(
            task_id=task_id,
            runtime_bytecode=normalize_hex(code),
            storage=storage,
            address=address,
            deployer=None,
            balance=int(balance_hex, 16),
            nonce=int(nonce_hex, 16),
            abi=list(abi or []),
        ).normalized()


# --------------------------------------------------------------------------
# Materialisation into an isolated EVM
# --------------------------------------------------------------------------


def materialise_runtime_task(
    chain: Anvil,
    task: RuntimeTask,
    address: str | None = None,
) -> str:
    """Place runtime code + initial storage at a fixed address on ``chain``."""
    target = address or task.address
    if not target:
        raise SnapshotError("runtime task has no address to materialise at")
    target = normalize_address(target)

    _, err = chain.rpc("anvil_setCode", [target, task.runtime_bytecode])
    if err is not None:
        raise AnvilError(f"anvil_setCode failed: {err}")

    for slot, value in task.storage.items():
        _, err = chain.rpc(
            "anvil_setStorageAt",
            [target, normalize_slot(slot), normalize_word(value)],
        )
        if err is not None:
            raise AnvilError(f"anvil_setStorageAt failed for slot {slot}: {err}")

    if task.balance:
        _, err = chain.rpc("anvil_setBalance", [target, hex(int(task.balance))])
        if err is not None:
            raise AnvilError(f"anvil_setBalance failed: {err}")

    if task.nonce:
        _, err = chain.rpc("anvil_setNonce", [target, hex(int(task.nonce))])
        if err is not None:
            raise AnvilError(f"anvil_setNonce failed: {err}")

    return target
