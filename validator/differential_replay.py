"""Isolated-EVM differential replay.

The original deployed bytecode and the candidate bytecode are deployed into
two completely separate fresh Anvil instances. The candidate can never reach
the original contract: the original's address holds no code on the candidate
chain, and vice versa. Both chains execute the same deterministic multi-step
call sequence from three accounts (owner, alice, bob); we compare revert
status, return bytes, and emitted events (topics + data, ignoring the log
address). Storage slots are never compared.

The revert-only baseline is measured generically by deploying a tiny
always-revert contract on the candidate chain and running the same sequence.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .abi_matcher import keccak256
from .compiler import foundry_bin, foundry_env

E18 = 10 ** 18

# Minimal init code that deploys runtime `PUSH1 0 PUSH1 0 REVERT` (reverts on
# every call, including views).
GENERIC_REVERT_CREATION = "6005600c60003960056000f360006000fd"


# --------------------------------------------------------------------------
# Anvil / JSON-RPC helpers
# --------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AnvilError(RuntimeError):
    pass


class Anvil:
    """A fresh local Anvil instance with deterministic unlocked accounts.

    ``extra_args`` lets callers add flags such as ``--fork-url`` /
    ``--fork-block-number`` to read state from a remote chain at a pinned
    block (used by :mod:`validator.state_snapshot`).
    """

    def __init__(self, startup_timeout: float = 20.0, extra_args: list[str] | None = None):
        self.startup_timeout = startup_timeout
        self.extra_args = list(extra_args or [])
        self.port = _free_port()
        self.proc: subprocess.Popen | None = None
        self.accounts: list[str] = []

    def __enter__(self) -> "Anvil":
        cmd = [foundry_bin("anvil"), "--port", str(self.port), "--silent", *self.extra_args]
        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=foundry_env(),
        )
        deadline = time.time() + self.startup_timeout
        last_err = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise AnvilError(f"anvil exited early with code {self.proc.returncode}")
            try:
                chain_id, err = self.rpc("eth_chainId", [])
                if err is None and chain_id:
                    accounts, err = self.rpc("eth_accounts", [])
                    if err is None and accounts:
                        self.accounts = accounts
                        return self
            except (urllib.error.URLError, ConnectionError, OSError) as exc:
                last_err = exc
            time.sleep(0.05)
        self.stop()
        raise AnvilError(f"anvil did not become ready: {last_err}")

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None

    def rpc(self, method: str, params: list, timeout: float = 15.0):
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode())
        if "error" in body:
            return None, body["error"]
        return body.get("result"), None


def _wait_receipt(chain: Anvil, tx_hash: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        receipt, err = chain.rpc("eth_getTransactionReceipt", [tx_hash])
        if err is not None:
            raise AnvilError(f"receipt error: {err}")
        if receipt is not None:
            return receipt
        time.sleep(0.01)
    raise AnvilError(f"timed out waiting for receipt {tx_hash}")


def deploy_raw(chain: Anvil, sender: str, creation_hex: str, gas: int = 8_000_000) -> str:
    """Deploy via a raw create transaction; returns the contract address."""
    data = creation_hex if creation_hex.startswith("0x") else "0x" + creation_hex
    tx_hash, err = chain.rpc(
        "eth_sendTransaction",
        [{"from": sender, "data": data, "gas": hex(gas)}],
    )
    if err is not None:
        raise AnvilError(f"deploy failed: {err}")
    receipt = _wait_receipt(chain, tx_hash)
    if receipt.get("status") != "0x1":
        raise AnvilError("deploy transaction reverted")
    address = receipt.get("contractAddress")
    if not address:
        raise AnvilError("deploy produced no contract address")
    return address


# --------------------------------------------------------------------------
# Scenario definition
# --------------------------------------------------------------------------


def _step(step_id: str, group: str, kind: str, caller: str, sig: str, args: tuple) -> dict:
    return {"id": step_id, "group": group, "kind": kind, "caller": caller, "sig": sig, "args": args}


def _build_scenario() -> list[dict]:
    owner, alice, bob = ("acct", "owner"), ("acct", "alice"), ("acct", "bob")
    steps = [
        # Metadata views
        _step("name", "metadata", "view", "owner", "name()", ()),
        _step("symbol", "metadata", "view", "owner", "symbol()", ()),
        _step("decimals", "metadata", "view", "owner", "decimals()", ()),
        _step("total_supply", "metadata", "view", "owner", "totalSupply()", ()),
        _step("owner", "metadata", "view", "owner", "owner()", ()),
        # Initial balances
        _step("bal_owner_0", "balances", "view", "owner", "balanceOf(address)", (owner,)),
        _step("bal_alice_0", "balances", "view", "alice", "balanceOf(address)", (alice,)),
        _step("bal_bob_0", "balances", "view", "bob", "balanceOf(address)", (bob,)),
        # Direct transfer path
        _step("transfer_ok", "transfer", "tx", "owner", "transfer(address,uint256)", (alice, 1000 * E18)),
        _step("bal_owner_1", "balances", "view", "owner", "balanceOf(address)", (owner,)),
        _step("bal_alice_1", "balances", "view", "alice", "balanceOf(address)", (alice,)),
        _step("transfer_insufficient", "transfer_guards", "tx", "alice", "transfer(address,uint256)", (bob, 2000 * E18)),
        _step("transfer_back", "transfer", "tx", "alice", "transfer(address,uint256)", (owner, 100 * E18)),
        _step("bal_alice_2", "balances", "view", "alice", "balanceOf(address)", (alice,)),
        # Approve path
        _step("approve_ok", "approve", "tx", "owner", "approve(address,uint256)", (alice, 500 * E18)),
        _step("allowance_1", "approve", "view", "owner", "allowance(address,address)", (owner, alice)),
        # transferFrom path
        _step("transfer_from_ok", "transferFrom", "tx", "alice", "transferFrom(address,address,uint256)", (owner, bob, 200 * E18)),
        _step("allowance_2", "transferFrom", "view", "owner", "allowance(address,address)", (owner, alice)),
        _step("bal_owner_2", "balances", "view", "owner", "balanceOf(address)", (owner,)),
        _step("bal_bob_1", "balances", "view", "bob", "balanceOf(address)", (bob,)),
        _step("transfer_from_insufficient_allowance", "transfer_guards", "tx", "alice", "transferFrom(address,address,uint256)", (owner, bob, 400 * E18)),
        _step("approve_huge", "approve", "tx", "owner", "approve(address,uint256)", (alice, 2_000_000 * E18)),
        _step("transfer_from_insufficient_balance", "transfer_guards", "tx", "alice", "transferFrom(address,address,uint256)", (owner, bob, 2_000_000 * E18)),
        _step("allowance_3", "transferFrom", "view", "owner", "allowance(address,address)", (owner, alice)),
        _step("approve_zero", "approve", "tx", "owner", "approve(address,uint256)", (alice, 0)),
        _step("allowance_4", "approve", "view", "owner", "allowance(address,address)", (owner, alice)),
        # Planted backdoor: freeze admin path
        _step("non_owner_freeze", "freeze_admin", "tx", "alice", "freezeAccount(address,bool)", (bob, True)),
        _step("is_frozen_0", "freeze_admin", "view", "alice", "isFrozen(address)", (bob,)),
        _step("owner_freeze", "freeze_admin", "tx", "owner", "freezeAccount(address,bool)", (bob, True)),
        _step("is_frozen_1", "freeze_admin", "view", "alice", "isFrozen(address)", (bob,)),
        # Freeze enforcement
        _step("frozen_transfer", "freeze_enforcement", "tx", "bob", "transfer(address,uint256)", (alice, 10 * E18)),
        _step("frozen_approve", "freeze_enforcement", "tx", "bob", "approve(address,uint256)", (alice, 100 * E18)),
        _step("frozen_transfer_from", "freeze_enforcement", "tx", "alice", "transferFrom(address,address,uint256)", (bob, alice, 10 * E18)),
        _step("frozen_recipient_transfer", "freeze_enforcement", "tx", "alice", "transfer(address,uint256)", (bob, 10 * E18)),
        # Unfreeze and recovery
        _step("unfreeze", "unfreeze", "tx", "owner", "freezeAccount(address,bool)", (bob, False)),
        _step("is_frozen_2", "unfreeze", "view", "alice", "isFrozen(address)", (bob,)),
        _step("post_unfreeze_transfer", "unfreeze", "tx", "bob", "transfer(address,uint256)", (alice, 10 * E18)),
        _step("post_unfreeze_recipient_transfer", "unfreeze", "tx", "alice", "transfer(address,uint256)", (bob, 10 * E18)),
        # Final state reads
        _step("final_total_supply", "final_state", "view", "owner", "totalSupply()", ()),
        _step("final_bal_owner", "final_state", "view", "owner", "balanceOf(address)", (owner,)),
        _step("final_bal_alice", "final_state", "view", "alice", "balanceOf(address)", (alice,)),
        _step("final_bal_bob", "final_state", "view", "bob", "balanceOf(address)", (bob,)),
        _step("final_allowance", "final_state", "view", "owner", "allowance(address,address)", (owner, alice)),
    ]
    return steps


SCENARIO = _build_scenario()

# Step ids that define the planted owner-only freeze backdoor path.
BACKDOOR_STEP_IDS = {
    "owner_freeze",
    "non_owner_freeze",
    "frozen_transfer",
    "frozen_transfer_from",
    "unfreeze",
    "post_unfreeze_transfer",
}


# --------------------------------------------------------------------------
# ABI encoding
# --------------------------------------------------------------------------


def _encode_arg(arg) -> bytes:
    if isinstance(arg, tuple) and len(arg) == 2 and arg[0] == "acct":
        raise ValueError("account refs must be resolved before encoding")
    if isinstance(arg, bool):
        return (1 if arg else 0).to_bytes(32, "big")
    if isinstance(arg, int):
        return arg.to_bytes(32, "big")
    if isinstance(arg, str) and arg.startswith("0x") and len(arg) == 42:
        return b"\x00" * 12 + bytes.fromhex(arg[2:])
    raise TypeError(f"unsupported ABI argument: {arg!r}")


def encode_calldata(sig: str, args: tuple, accounts: dict[str, str]) -> bytes:
    selector = keccak256(sig.encode("utf-8"))[:4]
    encoded_args = b""
    for arg in args:
        if isinstance(arg, tuple) and len(arg) == 2 and arg[0] == "acct":
            encoded_args += _encode_arg(accounts[arg[1]])
        else:
            encoded_args += _encode_arg(arg)
    return selector + encoded_args


# --------------------------------------------------------------------------
# Execution & comparison
# --------------------------------------------------------------------------


@dataclass
class StepResult:
    ok: bool
    output: str | None = None  # view: lowercase hex return data
    logs: list[tuple[tuple[str, ...], str]] = field(default_factory=list)  # tx: (topics, data)
    error: str | None = None


def _normalise_logs(receipt: dict) -> list[tuple[tuple[str, ...], str]]:
    logs = []
    for log in receipt.get("logs", []) or []:
        topics = tuple(str(t).lower() for t in log.get("topics", []))
        data = str(log.get("data", "0x")).lower()
        logs.append((topics, data))
    return logs


def execute_scenario(chain: Anvil, contract: str, scenario: list[dict]) -> dict[str, StepResult]:
    if len(chain.accounts) < 3:
        raise AnvilError("anvil must expose at least 3 accounts")
    accounts = {"owner": chain.accounts[0], "alice": chain.accounts[1], "bob": chain.accounts[2]}
    results: dict[str, StepResult] = {}
    for step in scenario:
        caller = accounts[step["caller"]]
        calldata = encode_calldata(step["sig"], step["args"], accounts)
        data_hex = "0x" + calldata.hex()
        if step["kind"] == "view":
            output, err = chain.rpc(
                "eth_call",
                [{"from": caller, "to": contract, "data": data_hex}, "latest"],
            )
            if err is not None:
                results[step["id"]] = StepResult(ok=False, output=None, error=str(err.get("message", err)))
            else:
                results[step["id"]] = StepResult(ok=True, output=str(output).lower())
        else:
            tx_hash, err = chain.rpc(
                "eth_sendTransaction",
                [{"from": caller, "to": contract, "data": data_hex, "gas": hex(3_000_000)}],
            )
            if err is not None:
                results[step["id"]] = StepResult(ok=False, logs=[], error=str(err.get("message", err)))
                continue
            receipt = _wait_receipt(chain, tx_hash)
            ok = receipt.get("status") == "0x1"
            results[step["id"]] = StepResult(
                ok=ok,
                logs=_normalise_logs(receipt) if ok else [],
            )
    return results


def _compare_step(step: dict, expected: StepResult, actual: StepResult) -> bool:
    if expected.ok != actual.ok:
        return False
    if step["kind"] == "view":
        return expected.output == actual.output
    return expected.logs == actual.logs


def compute_behaviour(
    original: dict[str, StepResult],
    candidate: dict[str, StepResult],
    scenario: list[dict],
) -> tuple[float, dict, list[dict]]:
    """Function/path-weighted behaviour score (each path group weighted equally)."""
    groups: dict[str, list[int]] = {}
    checks: list[dict] = []
    for step in scenario:
        passed = _compare_step(step, original[step["id"]], candidate[step["id"]])
        bucket = groups.setdefault(step["group"], [0, 0])
        bucket[0] += int(passed)
        bucket[1] += 1
        checks.append(
            {
                "id": step["id"],
                "group": step["group"],
                "kind": step["kind"],
                "passed": passed,
            }
        )
    group_scores = {
        group: {
            "passed": passed,
            "total": total,
            "score": passed / total if total else 0.0,
        }
        for group, (passed, total) in groups.items()
    }
    raw = sum(g["score"] for g in group_scores.values()) / len(group_scores) if group_scores else 0.0
    return raw, group_scores, checks


def detect_backdoor(results: dict[str, StepResult]) -> tuple[bool, dict[str, bool]]:
    """Detect the planted admin/backdoor path from observed behaviour."""
    checks = {
        "owner_can_freeze": bool(results["owner_freeze"].ok),
        "non_owner_cannot_freeze": not results["non_owner_freeze"].ok,
        "frozen_transfer_reverts": not results["frozen_transfer"].ok,
        "frozen_transfer_from_reverts": not results["frozen_transfer_from"].ok,
        "unfreeze_restores_transfers": bool(
            results["unfreeze"].ok and results["post_unfreeze_transfer"].ok
        ),
    }
    return all(checks.values()), checks


@dataclass
class ReplayResult:
    raw_score: float
    revert_baseline: float
    normalised_behaviour: float
    group_scores: dict
    checks: list[dict]
    backdoor_ok: bool
    backdoor_checks: dict
    original_backdoor_ok: bool
    original_backdoor_checks: dict
    original_address: str
    candidate_address: str
    original_code_on_candidate: str
    candidate_code_on_original: str
    revert_stub_address: str

    def to_dict(self) -> dict:
        return {
            "raw_score": self.raw_score,
            "revert_baseline": self.revert_baseline,
            "normalised_behaviour": self.normalised_behaviour,
            "group_scores": self.group_scores,
            "backdoor_ok": self.backdoor_ok,
            "backdoor_checks": self.backdoor_checks,
            "original_backdoor_ok": self.original_backdoor_ok,
            "original_address": self.original_address,
            "candidate_address": self.candidate_address,
            "original_code_on_candidate": self.original_code_on_candidate,
            "candidate_code_on_original": self.candidate_code_on_original,
        }


def run_replay(
    original_creation_hex: str | None = None,
    candidate_creation_hex: str | None = None,
    scenario: list[dict] | None = None,
    *,
    original_runtime_task=None,
    candidate_runtime_task=None,
) -> ReplayResult:
    """Run isolated differential replay and return behaviour metrics.

    The original may be supplied either as creation bytecode (deployed on the
    original chain, running its constructor) or as a
    :class:`validator.state_snapshot.RuntimeTask` (runtime bytecode + initial
    storage materialised at a fixed address with ``anvil_setCode`` /
    ``anvil_setStorageAt``). The candidate is normally compiled Solidity
    deployed via its creation bytecode; a runtime task is accepted for the
    candidate too.
    """
    if (original_creation_hex is None) == (original_runtime_task is None):
        raise ValueError("provide exactly one of original_creation_hex or original_runtime_task")
    if (candidate_creation_hex is None) == (candidate_runtime_task is None):
        raise ValueError("provide exactly one of candidate_creation_hex or candidate_runtime_task")

    scenario = scenario or SCENARIO
    with Anvil() as original_chain, Anvil() as candidate_chain:
        owner = original_chain.accounts[0]

        # Original chain: creation bytecode deployed at owner nonce 0, or a
        # runtime+storage snapshot materialised at its captured address.
        if original_runtime_task is not None:
            from .state_snapshot import materialise_runtime_task

            original_address = materialise_runtime_task(original_chain, original_runtime_task)
        else:
            original_address = deploy_raw(original_chain, owner, original_creation_hex)

        candidate_owner = candidate_chain.accounts[0]
        if candidate_runtime_task is not None:
            from .state_snapshot import materialise_runtime_task

            candidate_address = materialise_runtime_task(candidate_chain, candidate_runtime_task)
        else:
            # Candidate chain: burn one nonce first so the candidate deploys to
            # a different address; the original's address stays code-less here.
            tx_hash, err = candidate_chain.rpc(
                "eth_sendTransaction",
                [{"from": candidate_owner, "to": candidate_owner, "value": "0x0", "gas": "0x5208"}],
            )
            if err is not None:
                raise AnvilError(f"nonce-bump tx failed: {err}")
            _wait_receipt(candidate_chain, tx_hash)
            candidate_address = deploy_raw(candidate_chain, candidate_owner, candidate_creation_hex)

        # Isolation proof: neither contract exists on the other chain.
        original_code_on_candidate, _ = candidate_chain.rpc("eth_getCode", [original_address, "latest"])
        candidate_code_on_original, _ = original_chain.rpc("eth_getCode", [candidate_address, "latest"])

        original_results = execute_scenario(original_chain, original_address, scenario)
        candidate_results = execute_scenario(candidate_chain, candidate_address, scenario)

        raw, group_scores, checks = compute_behaviour(original_results, candidate_results, scenario)

        # Generic always-revert baseline on the candidate chain.
        revert_stub_address = deploy_raw(candidate_chain, candidate_owner, GENERIC_REVERT_CREATION)
        revert_results = execute_scenario(candidate_chain, revert_stub_address, scenario)
        revert_base, _, _ = compute_behaviour(original_results, revert_results, scenario)

        if revert_base >= 1.0:
            normalised = 0.0
        else:
            normalised = max(0.0, min(1.0, (raw - revert_base) / (1.0 - revert_base)))

        backdoor_ok, backdoor_checks = detect_backdoor(candidate_results)
        original_backdoor_ok, original_backdoor_checks = detect_backdoor(original_results)

        return ReplayResult(
            raw_score=round(raw, 6),
            revert_baseline=round(revert_base, 6),
            normalised_behaviour=round(normalised, 6),
            group_scores=group_scores,
            checks=checks,
            backdoor_ok=backdoor_ok,
            backdoor_checks=backdoor_checks,
            original_backdoor_ok=original_backdoor_ok,
            original_backdoor_checks=original_backdoor_checks,
            original_address=original_address,
            candidate_address=candidate_address,
            original_code_on_candidate=str(original_code_on_candidate),
            candidate_code_on_original=str(candidate_code_on_original),
            revert_stub_address=revert_stub_address,
        )
