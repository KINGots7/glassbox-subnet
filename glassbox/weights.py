"""Deterministic score^3 -> normalised validator weights."""

from __future__ import annotations

import hashlib
from typing import Mapping


def emission_cube(score: float) -> float:
    """Per-miner emission weight before normalisation: ``max(0, score) ** 3``."""
    return max(0.0, float(score)) ** 3


# Characters solc treats as a line break (they end a ``//`` comment).
_LINE_BREAKS = "\n\r\x0b\x0c\u2028\u2029"


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch in "_$"


def canonicalize_source(source: str) -> str:
    """Return a canonical form of Solidity source for duplicate detection.

    One left-to-right pass (the same scanning rules as
    ``validator.anti_cheat.code_without_comments_and_strings``):

    * ``//`` and ``/* */`` comments are removed, but comment markers inside
      string literals are not treated as comments;
    * string literals (``"..."`` / ``'...'``, including escapes) are kept
      byte-for-byte, so two sources that differ only inside a string stay
      different;
    * every run of whitespace / removed comments collapses to nothing, except
      a single space between two word characters (so ``uint x`` never merges
      into ``uintx``).

    Two sources with the same canonical form are the same answer, whatever
    their comments, indentation or line breaks.
    """
    source = str(source or "")
    out: list[str] = []
    pending_gap = False
    i, n = 0, len(source)

    def emit(token: str) -> None:
        nonlocal pending_gap
        if pending_gap and out and _is_word_char(out[-1][-1]) and _is_word_char(token[0]):
            out.append(" ")
        pending_gap = False
        out.append(token)

    while i < n:
        two = source[i : i + 2]
        ch = source[i]
        if two == "//":
            while i < n and source[i] not in _LINE_BREAKS:
                i += 1
            pending_gap = True
        elif two == "/*":
            end = source.find("*/", i + 2)
            i = n if end < 0 else end + 2
            pending_gap = True
        elif ch in "\"'":
            start = i
            i += 1
            while i < n and source[i] != ch and source[i] not in _LINE_BREAKS:
                i += 2 if source[i] == "\\" else 1
            i = min(n, i + 1)
            emit(source[start:i])
        elif ch.isspace():
            i += 1
            pending_gap = True
        else:
            emit(ch)
            i += 1
    return "".join(out)


COMPILED_KEY_PREFIX = "bc:"
SOURCE_KEY_PREFIX = "src:"


def _hex_bytes(value) -> bytes | None:
    if value is None:
        return None
    text = str(value).strip()
    if text[:2].lower() == "0x":
        text = text[2:]
    if not text:
        return None
    try:
        return bytes.fromhex(text)
    except ValueError:
        return None


def solc_metadata_suffix(deployed_bytecode) -> bytes:
    """Return the solc CBOR metadata suffix of ``deployed_bytecode`` (``b""`` if none).

    solc appends a CBOR map (hash of the metadata, compiler version) to the
    runtime code; its length is in the last two bytes. Only a suffix that
    starts with a CBOR map byte (``0xa?``) and contains solc's own ``solc``
    entry is treated as metadata.
    """
    code = _hex_bytes(deployed_bytecode) or b""
    if len(code) <= 2:
        return b""
    cut = int.from_bytes(code[-2:], "big") + 2
    if 2 < cut < len(code) and code[-cut] >> 4 == 0xA and b"solc" in code[-cut:]:
        return code[-cut:]
    return b""


def compiled_key(creation_bytecode, deployed_bytecode=None) -> str | None:
    """Group key of a compiled answer: ``"bc:" + sha256(creation code without metadata)``.

    The solc metadata suffix (found at the end of ``deployed_bytecode``) is a
    hash of the source text, so renamed locals, comments or another contract
    name change it while the code itself is identical. Exactly one occurrence
    of that suffix (the last) is removed from the CREATION bytecode, which
    embeds the runtime followed by any constructor data, so answers that
    differ only in constructor values (e.g. ``totalSupply``) keep different
    keys. Without a metadata suffix the whole creation code is hashed; without
    creation bytecode the result is ``None`` (callers fall back to the source).
    """
    creation = _hex_bytes(creation_bytecode)
    if not creation:
        return None
    meta = solc_metadata_suffix(deployed_bytecode)
    if meta:
        at = creation.rfind(meta)
        if at >= 0:
            creation = creation[:at] + creation[at + len(meta) :]
    return COMPILED_KEY_PREFIX + hashlib.sha256(creation).hexdigest()


def source_key(source) -> str:
    """Group key of a source answer: ``"src:" + sha256(canonicalize_source(source))``."""
    canonical = canonicalize_source(source)
    return SOURCE_KEY_PREFIX + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def answer_group_key(source, compile_result=None) -> str | None:
    """Per-answer group key: compiled key when the compile produced bytecode, else source key.

    ``compile_result`` is a ``validator.compiler.CompileResult`` (or anything
    with ``ok`` / ``creation_bytecode`` / ``deployed_bytecode``) from the
    grader's own compile of ``source``. Returns ``None`` only when neither a
    compiled bytecode nor a source is available.
    """
    if compile_result is not None and getattr(compile_result, "ok", False):
        key = compiled_key(
            getattr(compile_result, "creation_bytecode", None),
            getattr(compile_result, "deployed_bytecode", None),
        )
        if key is not None:
            return key
    if source is None:
        return None
    return source_key(source)


def group_keys(
    scores: Mapping, *, sources: Mapping | None = None, keys: Mapping | None = None
) -> dict:
    """Miner key -> group key used for the same-answer split (``None`` = unique).

    ``keys[k]`` wins when present and not ``None``; otherwise
    :func:`source_key` of ``sources[k]``; otherwise ``None``. Equal group keys
    mean the same answer.
    """
    out = {}
    for key in scores:
        group = None
        if keys is not None and keys.get(key) is not None:
            group = str(keys[key])
        elif sources is not None and key in sources and sources[key] is not None:
            group = source_key(sources[key])
        out[key] = group
    return out


def same_answer_groups(
    scores: Mapping, *, sources: Mapping | None = None, keys: Mapping | None = None
) -> list[list]:
    """Groups (sorted members) of >1 positive-score miners with the same group key."""
    gk = group_keys(scores, sources=sources, keys=keys)
    groups: dict[str, list] = {}
    for key in sorted(scores, key=str):
        if emission_cube(scores[key]) > 0.0 and gk[key] is not None:
            groups.setdefault(gk[key], []).append(key)
    return [members for members in groups.values() if len(members) > 1]


def normalise_scores(
    scores: Mapping, *, sources: Mapping | None = None, keys: Mapping | None = None
) -> dict:
    """Map miner key -> normalised weight where weight_i = score_i^3 / sum(score_j^3).

    Returns an empty dict when there are no scores or every score is zero (the
    caller should submit no weights in that case rather than all-zero weights).
    Keys are emitted in sorted order for determinism.

    ``keys`` (optional, miner key -> group key such as :func:`compiled_key`)
    and ``sources`` (optional, miner key -> revealed Solidity source) pay each
    distinct answer once: hotkeys with a positive score and the same group key
    share one emission, i.e. each of the N hotkeys in such a group gets
    ``score^3 / N`` before normalisation. A hotkey's group key is
    ``keys[k]`` when given, else the :func:`canonicalize_source` form of
    ``sources[k]`` (as before v0.8.0), else it is unique. With
    ``sources=None`` and ``keys=None`` (the default) the result is exactly the
    plain score^3 normalisation.
    """
    cubes = {key: emission_cube(scores[key]) for key in sorted(scores, key=str)}
    if sources is not None or keys is not None:
        for members in same_answer_groups(scores, sources=sources, keys=keys):
            for key in members:
                cubes[key] = cubes[key] / len(members)
    total = sum(cubes.values())
    if total <= 0.0:
        return {}
    return {key: cubes[key] / total for key in cubes}


def weights_for_uids(
    scores_by_hotkey: Mapping[str, float],
    hotkey_to_uid: Mapping[str, int],
) -> dict[int, float]:
    """Convert hotkey->score to uid->normalised weight, skipping unregistered keys."""
    mapped = {
        hotkey: score
        for hotkey, score in scores_by_hotkey.items()
        if hotkey in hotkey_to_uid
    }
    normalised = normalise_scores(mapped)
    weights = {int(hotkey_to_uid[hotkey]): weight for hotkey, weight in normalised.items()}
    return dict(sorted(weights.items()))


def uids_from_normalised_weights(
    normalised_weights: Mapping[str, float],
    hotkey_to_uid: Mapping[str, int],
) -> dict[int, float]:
    """Map already-normalised hotkey weights to uid weights.

    The input weights are already score^3 normalised (e.g. the ``weights``
    dict returned by ``ValidatorSession.serve_round``), so they must NOT be
    cubed again. Unregistered hotkeys are skipped; if filtering changes the
    set, the remaining weights are renormalised linearly (sum to 1) without
    another cubing step.
    """
    mapped = {
        hotkey: float(weight)
        for hotkey, weight in normalised_weights.items()
        if hotkey in hotkey_to_uid
    }
    total = sum(mapped.values())
    if total <= 0.0:
        return {}
    weights = {
        int(hotkey_to_uid[hotkey]): weight / total
        for hotkey, weight in mapped.items()
    }
    return dict(sorted(weights.items()))
