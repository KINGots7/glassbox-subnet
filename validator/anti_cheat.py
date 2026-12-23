"""Gate 0: static anti-cheat scanner for candidate Solidity sources.

Rejects shortcuts that would let a miner pass replay without actually
reconstructing the contract: inline assembly, delegatecall/callcode,
selfdestruct, raw hex bytecode blobs, Foundry cheatcodes, and obvious
external forwarding to hardcoded addresses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class AntiCheatResult:
    passed: bool
    violations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"passed": self.passed, "violations": list(self.violations)}


def _strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    source = re.sub(r"//[^\n]*", "", source)
    return source


# Patterns applied to comment-stripped source.
_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("inline assembly", re.compile(r"\bassembly\b")),
    ("delegatecall", re.compile(r"\bdelegatecall\b")),
    ("callcode", re.compile(r"\bcallcode\b")),
    ("selfdestruct", re.compile(r"\bselfdestruct\b|\bsuicide\s*\(")),
    (
        "Foundry cheatcode (vm.)",
        re.compile(r"\b(?:vm|Vm|hevm)\s*\."),
    ),
]

_HEX_STRING = re.compile(r'hex\s*"([0-9a-fA-F\s]*)"')
_HEX_LITERAL = re.compile(r"\b0x([0-9a-fA-F]{2,})\b")
_ADDRESS_LITERAL = re.compile(r"\b0x[0-9a-fA-F]{40}\b")
_LOW_LEVEL_CALL = re.compile(r"\.(?:call|staticcall|delegatecall|callcode)\s*[\{\(]")


def scan_source(source: str) -> AntiCheatResult:
    """Scan Solidity source text. Returns pass/fail plus human-readable reasons."""
    code = _strip_comments(source)
    violations: list[str] = []

    for label, pattern in _RULES:
        if pattern.search(code):
            violations.append(label)

    # Raw hex bytecode blobs: hex"..." of >= 16 bytes, or long 0x literals
    # (>= 32 bytes). 20-byte 0x literals are addresses and handled below.
    for match in _HEX_STRING.finditer(code):
        hex_chars = re.sub(r"\s", "", match.group(1))
        if len(hex_chars) >= 32:
            violations.append("raw hex bytecode blob")
            break
    for match in _HEX_LITERAL.finditer(code):
        hex_chars = match.group(1)
        if len(hex_chars) >= 64 and len(hex_chars) != 40:
            violations.append("raw hex bytecode blob")
            break

    # Obvious forwarding: a hardcoded address literal combined with a
    # low-level call (e.g. ORIGINAL.delegatecall / ORIGINAL.call).
    if _ADDRESS_LITERAL.search(code) and _LOW_LEVEL_CALL.search(code):
        violations.append("external forwarding to hardcoded address")

    # Deduplicate while preserving order.
    seen: set[str] = set()
    unique = []
    for v in violations:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return AntiCheatResult(passed=not unique, violations=unique)


def check_source(source: str) -> AntiCheatResult:
    """Alias for scan_source."""
    return scan_source(source)
