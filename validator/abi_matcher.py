"""Selector extraction and ABI F1 scoring (10% weight)."""

from __future__ import annotations

import json
from Crypto.Hash import keccak


def keccak256(data: bytes) -> bytes:
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def function_signature(entry: dict) -> str:
    inputs = ",".join(inp.get("type", "") for inp in entry.get("inputs", []))
    return f"{entry['name']}({inputs})"


def selector_for_signature(signature: str) -> str:
    return "0x" + keccak256(signature.encode("utf-8")).hex()[:8]


def selectors_from_abi(abi: list[dict]) -> dict[str, str]:
    """Map 4-byte selector -> canonical signature for external functions."""
    selectors: dict[str, str] = {}
    for entry in abi or []:
        if entry.get("type") != "function":
            continue
        sig = function_signature(entry)
        selectors[selector_for_signature(sig)] = sig
    return selectors


def selectors_from_bytecode(bytecode_hex: str) -> set[str]:
    """Best-effort extraction of selectors referenced in a dispatcher.

    Scans for PUSH4 opcodes (0x63) followed by 4 bytes. This is a secondary
    signal only; ABI selectors are authoritative for F1.
    """
    try:
        code = bytes.fromhex(bytecode_hex[2:] if bytecode_hex.startswith("0x") else bytecode_hex)
    except ValueError:
        return set()
    found: set[str] = set()
    i = 0
    while i < len(code):
        op = code[i]
        if op == 0x63 and i + 4 < len(code):
            found.add("0x" + code[i + 1 : i + 5].hex())
            i += 5
        else:
            i += 1
    return found


def topics_from_bytecode(bytecode_hex: str, window: int = 128) -> set[str]:
    """Best-effort extraction of 32-byte event topic0 hashes from bytecode.

    Walks EVM instructions (skipping push operands) and collects PUSH32
    values that appear within ``window`` bytes before a LOG0..LOG4 opcode —
    compilers push the event signature hash (and indexed topics) immediately
    before emitting the log. Purely a public-bytecode hint: no private task
    data is involved.
    """
    try:
        code = bytes.fromhex(bytecode_hex[2:] if bytecode_hex.startswith("0x") else bytecode_hex)
    except ValueError:
        return set()
    push32: list[tuple[int, bytes]] = []
    log_positions: list[int] = []
    i = 0
    while i < len(code):
        op = code[i]
        if 0x60 <= op <= 0x7F:  # PUSH1..PUSH32
            size = op - 0x5F
            operand = code[i + 1 : i + 1 + size]
            if op == 0x7F and len(operand) == 32:
                push32.append((i + 1, operand))
            i += 1 + size
            continue
        if 0xA0 <= op <= 0xA4:  # LOG0..LOG4
            log_positions.append(i)
        i += 1
    topics: set[str] = set()
    for log_pos in log_positions:
        for pos, value in push32:
            if log_pos - window <= pos <= log_pos:
                topics.add("0x" + value.hex())
    return topics


def f1_score(
    original_selectors: dict[str, str],
    candidate_selectors: dict[str, str],
    selector_map: dict[str, str] | None = None,
) -> dict:
    """Set F1 over 4-byte external function selectors.

    ``selector_map`` (original selector -> candidate selector) carries the
    validated ``@glassbox-fn`` annotation map, making the score
    naming-independent: a mapped original selector counts as matched, and a
    mapped candidate selector (for example a renamed public state-variable
    getter) is not an "extra" selector. Only pairs whose selectors exist on
    both sides count; without a map the score is the plain selector F1 as
    before.
    """
    orig = set(original_selectors)
    cand = set(candidate_selectors)
    pairs: dict[str, str] = {}
    for o, c in (selector_map or {}).items():
        o = str(o).lower()
        c = str(c).lower()
        if o in orig and c in cand and c not in pairs.values():
            pairs[o] = c
    matched = {o for o in orig if o in cand or o in pairs}
    mapped_cand = {c for o, c in pairs.items() if c not in orig}
    tp = len(matched)
    # Candidate selectors that neither name-match nor are mapped targets are
    # false positives for precision.
    tp_cand = len(cand & orig) + len(mapped_cand & cand)
    precision = tp_cand / len(cand) if cand else 0.0
    recall = tp / len(orig) if orig else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    extra = cand - orig - set(pairs.values())
    return {
        "f1": round(f1, 6),
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "matched": sorted(matched),
        "missing": sorted(orig - matched),
        "extra": sorted(extra),
        "mapped": sorted(pairs.items()),
    }


def load_abi_from_artifact(path: str) -> list[dict]:
    return json.loads(open(path, encoding="utf-8").read())
