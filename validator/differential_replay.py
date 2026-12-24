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
from .compiler import foundry_bin, foundry_env, mask_immutable_references, strip_hex_prefix
from .sequence_generator import (
    DEFAULT_SEQUENCE_SEED,
    MYSTERY_TOKEN_ABI,
    backdoor_has_path,
    critical_categories,
    detect_backdoor,
    detect_backdoors,
    generate_sequence,
    infer_backdoor_type,
)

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

# Canonical MysteryToken sequence (generated from the ABI with the default
# sequence seed so the seeded generator is exercised on the demo fixture too).
SCENARIO = generate_sequence(MYSTERY_TOKEN_ABI, DEFAULT_SEQUENCE_SEED)

# Kept for backwards compatibility: step ids that define the freeze backdoor.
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
    if isinstance(arg, (tuple, list)) and len(arg) == 2 and arg[0] == "acct":
        raise ValueError("account refs must be resolved before encoding")
    if isinstance(arg, bool):
        return (1 if arg else 0).to_bytes(32, "big")
    if isinstance(arg, int):
        return arg.to_bytes(32, "big")
    if isinstance(arg, str) and arg.startswith("0x") and len(arg) == 42:
        return b"\x00" * 12 + bytes.fromhex(arg[2:])
    raise TypeError(f"unsupported ABI argument: {arg!r}")


def encode_calldata(
    sig: str, args: tuple, accounts: dict[str, str], selector_override: bytes | None = None
) -> bytes:
    selector = selector_override if selector_override is not None else keccak256(sig.encode("utf-8"))[:4]
    encoded_args = b""
    for arg in args:
        if isinstance(arg, (tuple, list)) and len(arg) == 2 and arg[0] == "acct":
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
    # For state-changing steps: a pre-flight eth_call on the current state
    # captures the returned bytes / success status without mutating state.
    call_ok: bool | None = None
    call_output: str | None = None


def _normalise_logs(
    receipt: dict, topic_translate: dict[str, str] | None = None
) -> list[tuple[tuple[str, ...], str]]:
    """Normalise receipt logs to (topics, data).

    ``topic_translate`` maps a candidate event ``topic0`` back to the original
    task's ``topic0`` (the validated ``@glassbox-event`` map, reversed), so a
    rebuild that renames events still compares equal. Only the first topic
    (the event signature hash) is translated; indexed argument topics are
    unchanged because indexed layout must match for a mapping to be valid.
    """
    logs = []
    for log in receipt.get("logs", []) or []:
        topics = tuple(str(t).lower() for t in log.get("topics", []))
        if topic_translate and topics:
            topics = (topic_translate.get(topics[0], topics[0]),) + topics[1:]
        data = str(log.get("data", "0x")).lower()
        logs.append((topics, data))
    return logs


def execute_scenario(
    chain: Anvil,
    contract: str,
    scenario: list[dict],
    selector_map: dict[str, bytes] | None = None,
    event_topic_translate: dict[str, str] | None = None,
) -> dict[str, StepResult]:
    """Run the scenario on one chain.

    ``selector_map`` (original 4-byte selector -> candidate selector bytes)
    replays each step on the candidate using its mapped (renamed) function
    with the same encoded args; the original chain always keeps the original
    selectors. ``event_topic_translate`` renames candidate event topic0 hashes
    back to the original ones for log comparison.
    """
    if len(chain.accounts) < 3:
        raise AnvilError("anvil must expose at least 3 accounts")
    accounts = {"owner": chain.accounts[0], "alice": chain.accounts[1], "bob": chain.accounts[2]}
    # v0.7.1: gina/henry/iris are fresh recipients used only by the hard-mode
    # transfer-rule differential steps (anvil exposes 10 deterministic
    # accounts by default).
    for index, name in (
        (3, "carol"),
        (4, "dave"),
        (5, "erin"),
        (6, "frank"),
        (7, "gina"),
        (8, "henry"),
        (9, "iris"),
    ):
        if len(chain.accounts) > index:
            accounts[name] = chain.accounts[index]
    results: dict[str, StepResult] = {}
    for step in scenario:
        if step["kind"] == "mine":
            # Advance the chain by one block with a self-transfer; used by the
            # transfer-cooldown feature. Deterministic on both chains.
            tx_hash, err = chain.rpc(
                "eth_sendTransaction",
                [{"from": accounts["owner"], "to": accounts["owner"], "value": "0x0", "gas": "0x5208"}],
            )
            if err is not None:
                results[step["id"]] = StepResult(ok=False, error=str(err), call_ok=True, call_output="0x")
                continue
            receipt = _wait_receipt(chain, tx_hash)
            results[step["id"]] = StepResult(
                ok=receipt.get("status") == "0x1", logs=[], call_ok=True, call_output="0x"
            )
            continue
        caller = accounts[step["caller"]]
        orig_selector = "0x" + keccak256(step["sig"].encode("utf-8")).hex()[:8]
        override = None
        if selector_map:
            mapped = selector_map.get(orig_selector)
            if mapped is not None:
                override = mapped if isinstance(mapped, bytes) else bytes.fromhex(
                    str(mapped).removeprefix("0x")
                )
        calldata = encode_calldata(step["sig"], step["args"], accounts, selector_override=override)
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
            # Compare return bytes on state-changing transactions too: run an
            # eth_call with identical from/to/data/value against current state
            # before sending the transaction (catches transfer() returning
            # false while mutating balances identically).
            call_output, call_err = chain.rpc(
                "eth_call",
                [{"from": caller, "to": contract, "data": data_hex, "value": "0x0"}, "latest"],
            )
            call_ok = call_err is None
            call_ret = str(call_output).lower() if call_ok else None
            tx_hash, err = chain.rpc(
                "eth_sendTransaction",
                [{"from": caller, "to": contract, "data": data_hex, "gas": hex(3_000_000)}],
            )
            if err is not None:
                results[step["id"]] = StepResult(
                    ok=False,
                    logs=[],
                    error=str(err.get("message", err)),
                    call_ok=call_ok,
                    call_output=call_ret,
                )
                continue
            receipt = _wait_receipt(chain, tx_hash)
            ok = receipt.get("status") == "0x1"
            results[step["id"]] = StepResult(
                ok=ok,
                logs=_normalise_logs(receipt, topic_translate=event_topic_translate) if ok else [],
                call_ok=call_ok,
                call_output=call_ret,
            )
    return results


def _compare_step(step: dict, expected: StepResult, actual: StepResult) -> bool:
    if expected.ok != actual.ok:
        return False
    if step["kind"] == "view":
        return expected.output == actual.output
    # State-changing tx: compare success/revert, pre-flight eth_call return
    # bytes/status, and emitted logs (topics + data).
    if expected.call_ok != actual.call_ok:
        return False
    if expected.call_output != actual.call_output:
        return False
    return expected.logs == actual.logs


class BehaviourScore(float):
    """Float behaviour score carrying critical-invariant failure metadata.

    ``compute_behaviour`` keeps its ``(raw, group_scores, checks)`` return
    signature; attaching the critical-invariant flags to the returned float
    lets callers that only pass ``behaviour_raw`` into ``compute_score`` (such
    as the standalone mutation check) pick up the critical-invariant cap.
    """

    def __new__(cls, value: float, critical_failures: list[str] | None = None):
        obj = super().__new__(cls, value)
        obj.critical_failures = list(critical_failures or [])
        obj.critical_invariant_failed = bool(obj.critical_failures)
        return obj


def _critical_step_failed(category: str, step: dict, expected: StepResult, actual: StepResult) -> bool:
    if category == "access_control":
        # A non-owner call succeeds where the original reverted.
        return (not expected.ok) and bool(actual.ok)
    if category == "allowance":
        # Allowance getter divergence (e.g. not decremented) or a transferFrom
        # that succeeds when the original reverted / returns differently.
        return not _compare_step(step, expected, actual)
    if category == "conservation":
        # Balance / totalSupply getter output diverges from the original.
        if step.get("kind") == "view":
            if expected.ok != actual.ok:
                return True
            return expected.output != actual.output
        return not _compare_step(step, expected, actual)
    return False


def compute_behaviour(
    original: dict[str, StepResult],
    candidate: dict[str, StepResult],
    scenario: list[dict],
) -> tuple[float, dict, list[dict]]:
    """Function/path-weighted behaviour score (each path group weighted equally)."""
    groups: dict[str, list[int]] = {}
    checks: list[dict] = []
    critical_failures: list[str] = []
    for step in scenario:
        expected = original[step["id"]]
        actual = candidate[step["id"]]
        passed = _compare_step(step, expected, actual)
        bucket = groups.setdefault(step["group"], [0, 0])
        bucket[0] += int(passed)
        bucket[1] += 1
        categories = critical_categories(step)
        failed_categories = [
            cat for cat in categories if _critical_step_failed(cat, step, expected, actual)
        ]
        for cat in failed_categories:
            critical_failures.append(f"{cat}:{step['id']}")
        check = {
            "id": step["id"],
            "group": step["group"],
            "kind": step["kind"],
            "passed": passed,
        }
        if categories:
            check["critical"] = categories
            check["critical_failed"] = bool(failed_categories)
        checks.append(check)
    group_scores = {
        group: {
            "passed": passed,
            "total": total,
            "score": passed / total if total else 0.0,
        }
        for group, (passed, total) in groups.items()
    }
    raw = sum(g["score"] for g in group_scores.values()) / len(group_scores) if group_scores else 0.0
    return BehaviourScore(raw, critical_failures), group_scores, checks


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
    backdoor_type: str = "freeze"
    backdoor_types: list[str] = field(default_factory=list)
    sequence_seed: str = DEFAULT_SEQUENCE_SEED
    runtime_bytecode_matches: bool | None = None
    runtime_bytecode_mismatch: str = ""
    critical_invariant_failed: bool = False
    critical_failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "raw_score": self.raw_score,
            "revert_baseline": self.revert_baseline,
            "normalised_behaviour": self.normalised_behaviour,
            "group_scores": self.group_scores,
            "backdoor_ok": self.backdoor_ok,
            "backdoor_checks": self.backdoor_checks,
            "backdoor_type": self.backdoor_type,
            "backdoor_types": list(self.backdoor_types),
            "sequence_seed": self.sequence_seed,
            "original_backdoor_ok": self.original_backdoor_ok,
            "original_address": self.original_address,
            "candidate_address": self.candidate_address,
            "original_code_on_candidate": self.original_code_on_candidate,
            "candidate_code_on_original": self.candidate_code_on_original,
            "runtime_bytecode_matches": self.runtime_bytecode_matches,
            "runtime_bytecode_mismatch": self.runtime_bytecode_mismatch,
            "critical_invariant_failed": self.critical_invariant_failed,
            "critical_failures": list(self.critical_failures),
        }


def run_replay(
    original_creation_hex: str | None = None,
    candidate_creation_hex: str | None = None,
    scenario: list[dict] | None = None,
    *,
    original_runtime_task=None,
    candidate_runtime_task=None,
    backdoor_type: str | None = None,
    backdoor_types: list[str] | None = None,
    sequence_seed: str = DEFAULT_SEQUENCE_SEED,
    candidate_expected_runtime: str | None = None,
    candidate_immutable_references: dict | None = None,
    name_map=None,
) -> ReplayResult:
    """Run isolated differential replay and return behaviour metrics.

    The original may be supplied either as creation bytecode (deployed on the
    original chain, running its constructor) or as a
    :class:`validator.state_snapshot.RuntimeTask` (runtime bytecode + initial
    storage materialised at a fixed address with ``anvil_setCode`` /
    ``anvil_setStorageAt``). The candidate is normally compiled Solidity
    deployed via its creation bytecode; a runtime task is accepted for the
    candidate too.

    When ``candidate_expected_runtime`` is supplied (the compiled artifact's
    ``deployedBytecode``), the candidate's deployed runtime bytecode is read
    back with ``eth_getCode`` and compared after masking immutable references.
    This stops a constructor from installing raw original bytecode at deploy
    time.
    """
    if (original_creation_hex is None) == (original_runtime_task is None):
        raise ValueError("provide exactly one of original_creation_hex or original_runtime_task")
    if (candidate_creation_hex is None) == (candidate_runtime_task is None):
        raise ValueError("provide exactly one of candidate_creation_hex or candidate_runtime_task")

    scenario = scenario or SCENARIO
    if backdoor_type is None:
        if any(s["id"] == "owner_freeze" for s in scenario):
            backdoor_type = "freeze"
        elif any(s["id"] == "owner_set_fee" for s in scenario):
            backdoor_type = "hidden_fee"
        elif any(s["id"] == "owner_mint" for s in scenario):
            backdoor_type = "owner_mint"
        elif any(s["id"] == "owner_pause" for s in scenario):
            backdoor_type = "pause_blacklist"
        else:
            backdoor_type = "none"
    if backdoor_types is None:
        resolved_types = [backdoor_type] if backdoor_type and backdoor_type != "none" else []
    else:
        resolved_types = [str(t) for t in backdoor_types if t and str(t) != "none"]
        if not resolved_types and backdoor_type and backdoor_type != "none":
            resolved_types = [backdoor_type]
    primary_backdoor_type = resolved_types[0] if resolved_types else (backdoor_type or "none")

    runtime_matches: bool | None = None
    runtime_mismatch = ""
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

        # Deployed runtime bytecode integrity check.
        if candidate_expected_runtime is not None:
            deployed_code, code_err = candidate_chain.rpc(
                "eth_getCode", [candidate_address, "latest"]
            )
            if code_err is not None:
                runtime_matches = False
                runtime_mismatch = f"eth_getCode failed: {code_err}"
            else:
                expected_masked = mask_immutable_references(
                    candidate_expected_runtime, candidate_immutable_references
                )
                actual_masked = mask_immutable_references(
                    str(deployed_code), candidate_immutable_references
                )
                runtime_matches = expected_masked == actual_masked
                if not runtime_matches:
                    runtime_mismatch = (
                        "deployed runtime bytecode does not match compiled deployedBytecode "
                        f"(expected {len(expected_masked) // 2} bytes, "
                        f"got {len(actual_masked) // 2} bytes)"
                    )

        original_results = execute_scenario(original_chain, original_address, scenario)
        # The candidate replays each step through the validated @glassbox-fn
        # map when one exists: a step whose original selector is mapped runs
        # against the candidate's renamed function with the same encoded args,
        # and its renamed events are translated back to the original topic0
        # hashes for log comparison. The original chain always keeps the
        # original selectors. Without a map this is exactly the plain replay.
        candidate_selector_map: dict[str, bytes] = {}
        candidate_event_translate: dict[str, str] = {}
        if name_map is not None:
            for orig_sel, cand_sel in dict(getattr(name_map, "fn_map", {}) or {}).items():
                candidate_selector_map[str(orig_sel).lower()] = bytes.fromhex(
                    str(cand_sel).removeprefix("0x")
                )
            candidate_event_translate = {
                str(cand).lower(): str(orig).lower()
                for orig, cand in dict(getattr(name_map, "event_map", {}) or {}).items()
            }
        candidate_results = execute_scenario(
            candidate_chain,
            candidate_address,
            scenario,
            selector_map=candidate_selector_map or None,
            event_topic_translate=candidate_event_translate or None,
        )

        raw, group_scores, checks = compute_behaviour(original_results, candidate_results, scenario)
        critical_failures = list(getattr(raw, "critical_failures", []))
        critical_invariant_failed = bool(getattr(raw, "critical_invariant_failed", False))

        # Generic always-revert baseline on the candidate chain.
        revert_stub_address = deploy_raw(candidate_chain, candidate_owner, GENERIC_REVERT_CREATION)
        revert_results = execute_scenario(candidate_chain, revert_stub_address, scenario)
        revert_base, _, _ = compute_behaviour(original_results, revert_results, scenario)

        if revert_base >= 1.0:
            normalised = 0.0
        else:
            normalised = max(0.0, min(1.0, (raw - revert_base) / (1.0 - revert_base)))

        backdoor_ok, backdoor_checks = detect_backdoors(candidate_results, resolved_types)
        original_backdoor_ok, original_backdoor_checks = detect_backdoors(
            original_results, resolved_types
        )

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
            backdoor_type=primary_backdoor_type,
            backdoor_types=resolved_types,
            sequence_seed=sequence_seed,
            runtime_bytecode_matches=runtime_matches,
            runtime_bytecode_mismatch=runtime_mismatch,
            critical_invariant_failed=critical_invariant_failed,
            critical_failures=critical_failures,
        )
