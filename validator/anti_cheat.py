"""Gate 0: anti-cheat scanner for candidate Solidity sources.

Two layers of defence:

1. **Compiler AST inspection** (:func:`scan_ast`) — the authoritative check.
   It walks the solc AST JSON produced by ``forge build --ast`` and rejects
   any ``InlineAssembly`` node (Yul), low-level ``call`` / ``delegatecall`` /
   ``staticcall`` / ``callcode`` member accesses or calls (including
   ``.call{value: ...}`` via ``FunctionCallOptions``), ``selfdestruct`` /
   ``suicide``, Foundry cheatcodes (``vm.*``), and long hex literals. Because
   the AST is produced by solc itself, string literals containing ``/*`` and
   ``*/`` cannot hide ``assembly { ... }`` from it the way they hide it from a
   naive comment stripper.
2. **Regex checks on comment-stripped source** — kept as defence in depth and
   for sources that do not compile (no AST available). A naive comment
   stripper can be fooled by ``"/*"`` / ``"*/"`` string literals, which is
   exactly why the AST layer exists; the regex layer still catches the
   common cases cheaply.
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

_LOW_LEVEL_MEMBERS = {
    "delegatecall": "delegatecall",
    "callcode": "callcode",
    "staticcall": "low-level staticcall",
    "call": "low-level call",
}
_CHEATCODE_BASES = {"vm", "Vm", "hevm"}


def _dedupe(violations: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for v in violations:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique


def _walk_ast(node, visit) -> None:
    """Depth-first walk over arbitrary solc AST JSON (dicts/lists)."""
    if isinstance(node, dict):
        visit(node)
        for value in node.values():
            if isinstance(value, (dict, list)):
                _walk_ast(value, visit)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                _walk_ast(item, visit)


def scan_ast(ast: dict | None) -> AntiCheatResult:
    """Inspect a solc AST JSON document for banned constructs."""
    violations: list[str] = []
    if not isinstance(ast, dict):
        return AntiCheatResult(passed=True, violations=[])

    def visit(node: dict) -> None:
        node_type = node.get("nodeType")
        if node_type == "InlineAssembly":
            violations.append("inline assembly")
            return
        if node_type == "MemberAccess":
            member = node.get("memberName")
            if member in _LOW_LEVEL_MEMBERS:
                violations.append(_LOW_LEVEL_MEMBERS[member])
            base = node.get("expression")
            if isinstance(base, dict) and base.get("nodeType") == "Identifier":
                if base.get("name") in _CHEATCODE_BASES:
                    violations.append("Foundry cheatcode (vm.)")
        if node_type in ("Identifier", "FunctionCall"):
            name = node.get("name")
            if node_type == "FunctionCall":
                expr = node.get("expression")
                if isinstance(expr, dict):
                    name = expr.get("name") or name
            if name in ("selfdestruct", "suicide"):
                violations.append("selfdestruct")
        if node_type == "Literal":
            kind = node.get("kind")
            value = str(node.get("value", "") or "")
            if kind == "hexString" and len(re.sub(r"\s", "", value)) >= 32:
                violations.append("raw hex bytecode blob")
            if kind == "number":
                raw = value[2:] if value.lower().startswith("0x") else ""
                if len(raw) >= 64 and len(raw) != 40:
                    violations.append("raw hex bytecode blob")

    _walk_ast(ast, visit)
    unique = _dedupe(violations)
    return AntiCheatResult(passed=not unique, violations=unique)


def scan_source(source: str, ast: dict | None = None) -> AntiCheatResult:
    """Scan Solidity source text (and optional solc AST). Returns pass/fail + reasons."""
    code = _strip_comments(source)
    violations: list[str] = []

    if ast is not None:
        ast_result = scan_ast(ast)
        violations.extend(ast_result.violations)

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

    unique = _dedupe(violations)
    return AntiCheatResult(passed=not unique, violations=unique)


def check_source(source: str, ast: dict | None = None) -> AntiCheatResult:
    """Alias for scan_source."""
    return scan_source(source, ast=ast)
