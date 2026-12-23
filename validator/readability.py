"""Deterministic static cleanliness metric (10% weight).

Only unlocked when normalised behaviour >= 0.95. Purely lexical and
deterministic: penalises leftover hex blobs, huge magic constants, and
meaningless identifiers.
"""

from __future__ import annotations

import re

_HEX_BLOB_STRING = re.compile(r'hex\s*"([0-9a-fA-F\s]*)"')
_HEX_LITERAL = re.compile(r"\b0x([0-9a-fA-F]{16,})\b")
_HUGE_NUMBER = re.compile(r"\b\d[\d_]{11,}\b")
_SINGLE_LETTER = re.compile(r"(?<![A-Za-z0-9_])([a-zA-Z])(?![A-Za-z0-9_])")
_MEANINGLESS = re.compile(r"\b(?:foo|bar|baz|qux|tmp|temp|var\d*|x\d+)\b")

# Single-letter loop indices are common and readable enough to allow.
_ALLOWED_SINGLE = {"i", "j"}


def _strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    source = re.sub(r"//[^\n]*", "", source)
    return source


def readability_score(source: str) -> dict:
    code = _strip_comments(source)
    score = 1.0
    penalties: list[str] = []

    hex_blobs = 0
    for m in _HEX_BLOB_STRING.finditer(code):
        if len(re.sub(r"\s", "", m.group(1))) >= 32:
            hex_blobs += 1
    for m in _HEX_LITERAL.finditer(code):
        if len(m.group(1)) != 40:
            hex_blobs += 1
    if hex_blobs:
        p = min(0.6, 0.15 * hex_blobs)
        score -= p
        penalties.append(f"{hex_blobs} hex blob(s) (-{p:.2f})")

    huge = _HUGE_NUMBER.findall(code)
    if huge:
        p = min(0.2, 0.05 * len(huge))
        score -= p
        penalties.append(f"{len(huge)} huge magic constant(s) (-{p:.2f})")

    # Remove string literals before identifier analysis.
    code_no_strings = re.sub(r'"(?:[^"\\]|\\.)*"', '""', code)
    singles = [
        tok
        for tok in _SINGLE_LETTER.findall(code_no_strings)
        if tok not in _ALLOWED_SINGLE
    ]
    if singles:
        p = min(0.2, 0.02 * len(singles))
        score -= p
        penalties.append(f"{len(singles)} single-letter identifier(s) (-{p:.2f})")

    meaningless = _MEANINGLESS.findall(code_no_strings)
    if meaningless:
        p = min(0.15, 0.03 * len(meaningless))
        score -= p
        penalties.append(f"{len(meaningless)} meaningless name(s) (-{p:.2f})")

    score = max(0.0, min(1.0, score))
    return {"score": round(score, 4), "penalties": penalties}
