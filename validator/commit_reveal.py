"""Commit-reveal scheme for GlassBox rounds.

commit = sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))

where lp(x) = u64_be(len(x)) || x. Length-prefixing makes the encoding
unambiguous for arbitrary byte strings (salts, source code, etc.), and the
domain tag separates this commitment from any other hash usage.
"""

from __future__ import annotations

import hashlib
import hmac

DOMAIN = b"glassbox-commit-v1"


def _to_bytes(value, name: str) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, int) and name == "round_id":
        return str(value).encode("utf-8")
    raise TypeError(f"{name} must be str, bytes, or int (round_id); got {type(value).__name__}")


def _length_prefixed(data: bytes) -> bytes:
    return len(data).to_bytes(8, "big") + data


def commit_preimage(hotkey, round_id, salt, source) -> bytes:
    """Return the unambiguous byte preimage that is hashed for a commitment."""
    parts = [
        DOMAIN,
        _length_prefixed(_to_bytes(hotkey, "hotkey")),
        _length_prefixed(_to_bytes(round_id, "round_id")),
        _length_prefixed(_to_bytes(salt, "salt")),
        _length_prefixed(_to_bytes(source, "source")),
    ]
    return b"".join(parts)


def compute_commit(hotkey, round_id, salt, source) -> str:
    """Return the commitment as a 64-char lowercase hex string (no 0x prefix)."""
    return hashlib.sha256(commit_preimage(hotkey, round_id, salt, source)).hexdigest()


def verify_commit(commit_hex: str, hotkey, round_id, salt, source) -> bool:
    """Verify a reveal against a previously published commitment."""
    if not isinstance(commit_hex, str):
        return False
    normalized = commit_hex.strip().lower()
    if normalized.startswith("0x"):
        normalized = normalized[2:]
    if len(normalized) != 64:
        return False
    expected = compute_commit(hotkey, round_id, salt, source)
    return hmac.compare_digest(normalized, expected)
