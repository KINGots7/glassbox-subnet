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


def f1_score(original_selectors: dict[str, str], candidate_selectors: dict[str, str]) -> dict:
    """Set F1 over 4-byte external function selectors."""
    orig = set(original_selectors)
    cand = set(candidate_selectors)
    tp = len(orig & cand)
    precision = tp / len(cand) if cand else 0.0
    recall = tp / len(orig) if orig else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "f1": round(f1, 6),
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "matched": sorted(orig & cand),
        "missing": sorted(orig - cand),
        "extra": sorted(cand - orig),
    }


def load_abi_from_artifact(path: str) -> list[dict]:
    return json.loads(open(path, encoding="utf-8").read())
