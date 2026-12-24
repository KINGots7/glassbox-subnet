"""In-source ``@glassbox-fn`` / ``@glassbox-event`` annotation maps.

GlassBox grades **behaviour, not names**: bytecode only carries 4-byte function
selectors and 32-byte event ``topic0`` hashes, so a functionally perfect rebuild
that renames non-standard functions, public state-variable getters or events
would otherwise fail ABI F1, have its renamed backdoor calls reverted during
replay and its renamed events mismatched — capping an honest rebuild at 0.40.

A miner may therefore annotate its **revealed source** with comment lines:

    // @glassbox-fn 0x<original 4-byte selector> freezeWallet(address,bool)
    // @glassbox-event 0x<original 32-byte topic0 hash> WalletFrozen(address,bool)

The target may also be a bare function/event *name* when it resolves
unambiguously to one entry of the **original** task ABI:

    // @glassbox-fn freezeAccount lockAccount(address,bool)

Because the annotations live inside the committed source, the existing
commitment ``sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) ||
lp(source))`` covers the map. The selector map is covered by the commit hash,
so it can't be changed after the commit deadline. What stops dishonest maps is
the strict validation below:

* **1-to-1 bijection** — each original selector maps to at most one rebuilt
  function and each rebuilt function is used at most once (same for events);
  duplicate or conflicting entries are dropped entirely.
* **Type identity** — the mapped candidate function must exist in the compiled
  candidate ABI with exactly the same canonical input types as the original
  function (public state-variable getters included: they are ordinary ABI
  function entries with their own selectors).
* **Event identity** — the mapped candidate event must exist with exactly the
  same input types AND the same indexed positions as the original event.
* **Ownership** — the original selector/topic0 must belong to the task's
  original functions/events.

Bad, malformed, mismatched, duplicate or conflicting entries are ignored and
score nothing. Rejection reasons are kept for the **post-reveal** audit bundle
only; they never appear in miner-facing responses before the round ends.

With no annotation lines at all, :func:`build_name_map` returns ``None`` and
grading is exactly as before (plain name/selector matching).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .abi_matcher import function_signature, keccak256, selector_for_signature

_ANNOTATION_RE = re.compile(
    r"^\s*//\s*@glassbox-(?P<kind>fn|event)\s+(?P<target>\S+)\s+(?P<value>\S+)\s*$"
)
_SIG_RE = re.compile(r"^(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\((?P<types>.*)\)$")
_NAME_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_HEX_RE = re.compile(r"^(0x)?[0-9a-fA-F]+$")


def parse_signature(text: str) -> tuple[str, list[str]] | None:
    """Parse ``name(type,type)`` into (name, types); None when malformed."""
    match = _SIG_RE.match(text.strip())
    if not match:
        return None
    types_raw = match.group("types").strip()
    types = [t.strip() for t in types_raw.split(",")] if types_raw else []
    for type_ in types:
        if not type_ or not re.fullmatch(r"[A-Za-z0-9_]+(\[\d*\])*(\[\d*\])*", type_):
            return None
    return match.group("name"), types


def _normalise_hex_target(target: str, length: int) -> str | None:
    """Normalise a ``0x``-prefixed hex target to exactly ``length`` hex chars."""
    text = target.strip().lower()
    if not text.startswith("0x"):
        return None
    body = text[2:]
    if len(body) != length or not _HEX_RE.match("0x" + body):
        return None
    return "0x" + body


def event_signature(entry: dict) -> str:
    inputs = ",".join(inp.get("type", "") for inp in entry.get("inputs", []))
    return f"{entry['name']}({inputs})"


def event_topic0(entry: dict) -> str:
    return "0x" + keccak256(event_signature(entry).encode("utf-8")).hex()


def _input_types(entry: dict) -> list[str]:
    return [str(inp.get("type", "")) for inp in entry.get("inputs", [])]


def _indexed_positions(entry: dict) -> list[bool]:
    return [bool(inp.get("indexed", False)) for inp in entry.get("inputs", [])]


def parse_annotations(source: str) -> list[dict]:
    """Return raw parsed annotation entries (no validation yet).

    Each entry: ``{"kind": "fn"|"event", "target": ..., "value": ..., "line": n}``.
    Malformed lines (wrong arity, bad identifier/hex syntax) are skipped.
    """
    entries: list[dict] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        match = _ANNOTATION_RE.match(line)
        if not match:
            continue
        kind = match.group("kind")
        target = match.group("target")
        value = match.group("value")
        if kind == "fn":
            target_ok = _normalise_hex_target(target, 8) is not None or _NAME_RE.match(
                target
            )
        else:
            target_ok = _normalise_hex_target(target, 64) is not None or _NAME_RE.match(
                target
            )
        value_sig = parse_signature(value)
        value_ok = value_sig is not None or bool(_NAME_RE.match(value))
        if not target_ok or not value_ok:
            continue
        entries.append(
            {"kind": kind, "target": target, "value": value, "line": lineno}
        )
    return entries


@dataclass
class NameMap:
    """Validated original->candidate name map for one revealed source."""

    fn_map: dict[str, str] = field(default_factory=dict)  # orig selector -> cand selector
    fn_reverse: dict[str, str] = field(default_factory=dict)
    event_map: dict[str, str] = field(default_factory=dict)  # orig topic0 -> cand topic0
    event_reverse: dict[str, str] = field(default_factory=dict)
    entries: list[dict] = field(default_factory=list)  # audit trail (post-reveal only)

    @property
    def has_functions(self) -> bool:
        return bool(self.fn_map)

    @property
    def has_events(self) -> bool:
        return bool(self.event_map)

    def to_dict(self) -> dict:
        return {
            "functions": {
                "map": dict(self.fn_map),
                "count": len(self.fn_map),
            },
            "events": {
                "map": dict(self.event_map),
                "count": len(self.event_map),
            },
            "entries": [dict(e) for e in self.entries],
        }


def _resolve_original_function(target: str, original_abi: list[dict]) -> tuple[dict | None, str]:
    """Resolve an annotation target to the original ABI function entry."""
    by_selector: dict[str, dict] = {}
    by_name: dict[str, list[dict]] = {}
    for entry in original_abi or []:
        if entry.get("type") != "function" or not entry.get("name"):
            continue
        by_selector[selector_for_signature(function_signature(entry))] = entry
        by_name.setdefault(entry["name"], []).append(entry)
    hex_target = _normalise_hex_target(target, 8)
    if hex_target is not None:
        entry = by_selector.get(hex_target)
        if entry is None:
            return None, "target selector is not in the original ABI"
        return entry, ""
    matches = by_name.get(target, [])
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, "target name is not an original function"
    return None, "target name is ambiguous in the original ABI"


def _resolve_original_event(target: str, original_abi: list[dict]) -> tuple[dict | None, str]:
    by_topic: dict[str, dict] = {}
    by_name: dict[str, list[dict]] = {}
    for entry in original_abi or []:
        if entry.get("type") != "event" or not entry.get("name"):
            continue
        by_topic[event_topic0(entry)] = entry
        by_name.setdefault(entry["name"], []).append(entry)
    hex_target = _normalise_hex_target(target, 64)
    if hex_target is not None:
        entry = by_topic.get(hex_target)
        if entry is None:
            return None, "target topic0 is not an original event"
        return entry, ""
    matches = by_name.get(target, [])
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, "target name is not an original event"
    return None, "target name is ambiguous in the original ABI"


def _resolve_candidate_function(value: str, candidate_abi: list[dict]) -> tuple[dict | None, str]:
    """Resolve an annotation value to the compiled candidate ABI function."""
    by_name: dict[str, list[dict]] = {}
    for entry in candidate_abi or []:
        if entry.get("type") != "function" or not entry.get("name"):
            continue
        by_name.setdefault(entry["name"], []).append(entry)
    parsed = parse_signature(value)
    if parsed is not None:
        name, types = parsed
        matches = [e for e in by_name.get(name, []) if _input_types(e) == types]
        if len(matches) == 1:
            return matches[0], ""
        if not matches:
            return None, "mapped function is not in the candidate ABI with those input types"
        return None, "mapped function signature is ambiguous in the candidate ABI"
    matches = by_name.get(value, [])
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, "mapped function is not in the candidate ABI"
    return None, "mapped function name is ambiguous in the candidate ABI"


def _resolve_candidate_event(value: str, candidate_abi: list[dict]) -> tuple[dict | None, str]:
    by_name: dict[str, list[dict]] = {}
    for entry in candidate_abi or []:
        if entry.get("type") != "event" or not entry.get("name"):
            continue
        by_name.setdefault(entry["name"], []).append(entry)
    parsed = parse_signature(value)
    if parsed is not None:
        name, types = parsed
        matches = [e for e in by_name.get(name, []) if _input_types(e) == types]
        if len(matches) == 1:
            return matches[0], ""
        if not matches:
            return None, "mapped event is not in the candidate ABI with those input types"
        return None, "mapped event signature is ambiguous in the candidate ABI"
    matches = by_name.get(value, [])
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, "mapped event is not in the candidate ABI"
    return None, "mapped event name is ambiguous in the candidate ABI"


def build_name_map(
    source: str,
    original_abi: list[dict],
    candidate_abi: list[dict],
) -> NameMap | None:
    """Build the validated annotation map for a revealed source.

    Returns ``None`` when the source contains no ``@glassbox-fn`` /
    ``@glassbox-event`` comment lines at all, so grading without annotations is
    exactly as before. Entries that fail validation, or that break the 1-to-1
    bijection, are ignored and score nothing; their reasons are recorded in
    ``NameMap.entries`` for the post-reveal audit bundle only.
    """
    raw = parse_annotations(source)
    if not raw:
        return None

    entries: list[dict] = []
    fn_pairs: list[tuple[dict, dict, dict]] = []  # (raw, orig, cand)
    event_pairs: list[tuple[dict, dict, dict]] = []

    for item in raw:
        kind = item["kind"]
        record = {
            "kind": kind,
            "target": item["target"],
            "value": item["value"],
            "line": item["line"],
            "valid": False,
            "reason": "",
        }
        entries.append(record)
        if kind == "fn":
            orig, reason = _resolve_original_function(item["target"], original_abi)
            if orig is None:
                record["reason"] = reason
                continue
            cand, reason = _resolve_candidate_function(item["value"], candidate_abi)
            if cand is None:
                record["reason"] = reason
                continue
            if _input_types(cand) != _input_types(orig):
                record["reason"] = (
                    "mapped function input types differ from the original function"
                )
                continue
            fn_pairs.append((record, orig, cand))
        else:
            orig, reason = _resolve_original_event(item["target"], original_abi)
            if orig is None:
                record["reason"] = reason
                continue
            cand, reason = _resolve_candidate_event(item["value"], candidate_abi)
            if cand is None:
                record["reason"] = reason
                continue
            if _input_types(cand) != _input_types(orig) or _indexed_positions(
                cand
            ) != _indexed_positions(orig):
                record["reason"] = (
                    "mapped event input types or indexed positions differ from the original event"
                )
                continue
            event_pairs.append((record, orig, cand))

    def _identifiers(abi: list[dict], kind: str, key) -> set[str]:
        return {key(e) for e in abi or [] if e.get("type") == kind and e.get("name")}

    def _apply_bijection(
        pairs: list[tuple[dict, dict, dict]], orig_key, cand_key, orig_ids: set[str], cand_ids: set[str]
    ) -> dict:
        """Keep only 1-to-1 pairs; drop duplicates/conflicts entirely.

        Natural matches always win. An original entry the rebuild already
        exposes under its own identifier can't be redirected elsewhere, and a
        rebuilt entry that already matches an original can't stand in for a
        second one. Otherwise a rebuild could ship a dead ``transfer()`` and
        have a hidden working copy graded in its place.
        """
        remaining = []
        for record, orig, cand in pairs:
            ok, ck = orig_key(orig), cand_key(cand)
            if ok == ck:
                record["reason"] = "redundant: entry already matches by name"
            elif ok in cand_ids:
                record["reason"] = "original already matches by name and can't be redirected"
            elif ck in orig_ids:
                record["reason"] = "rebuilt entry already matches another original by name"
            else:
                remaining.append((record, orig, cand))
        pairs = remaining
        kept: dict = {}
        by_orig: dict = {}
        by_cand: dict = {}
        for record, orig, cand in pairs:
            ok, ck = orig_key(orig), cand_key(cand)
            by_orig.setdefault(ok, set()).add(ck)
            by_cand.setdefault(ck, set()).add(ok)
        for record, orig, cand in pairs:
            ok, ck = orig_key(orig), cand_key(cand)
            if len(by_orig[ok]) > 1:
                record["reason"] = "duplicate target: original maps to more than one rebuilt entry"
                continue
            if len(by_cand[ck]) > 1:
                record["reason"] = "conflict: rebuilt entry claimed by more than one original"
                continue
            record["valid"] = True
            record["original"] = ok
            record["candidate"] = ck
            kept[ok] = ck
        return kept

    name_map = NameMap()
    name_map.fn_map = _apply_bijection(
        fn_pairs,
        lambda orig: selector_for_signature(function_signature(orig)),
        lambda cand: selector_for_signature(function_signature(cand)),
        _identifiers(original_abi, "function", lambda e: selector_for_signature(function_signature(e))),
        _identifiers(candidate_abi, "function", lambda e: selector_for_signature(function_signature(e))),
    )
    name_map.fn_reverse = {v: k for k, v in name_map.fn_map.items()}
    name_map.event_map = _apply_bijection(
        event_pairs,
        event_topic0,
        event_topic0,
        _identifiers(original_abi, "event", event_topic0),
        _identifiers(candidate_abi, "event", event_topic0),
    )
    name_map.event_reverse = {v: k for k, v in name_map.event_map.items()}
    name_map.entries = entries
    return name_map
