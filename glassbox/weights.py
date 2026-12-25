"""Deterministic score^3 -> normalised validator weights."""

from __future__ import annotations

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


def normalise_scores(scores: Mapping, *, sources: Mapping | None = None) -> dict:
    """Map miner key -> normalised weight where weight_i = score_i^3 / sum(score_j^3).

    Returns an empty dict when there are no scores or every score is zero (the
    caller should submit no weights in that case rather than all-zero weights).
    Keys are emitted in sorted order for determinism.

    ``sources`` (optional, miner key -> revealed Solidity source) pays each
    distinct answer once: hotkeys with a positive score whose sources have the
    same :func:`canonicalize_source` form share one emission, i.e. each of
    the N hotkeys in such a group gets ``score^3 / N`` before normalisation.
    Sending the same source from more hotkeys therefore never earns the
    operator more than sending it once. Hotkeys without a source in the
    mapping are treated as unique. With ``sources=None`` (the default) the
    result is exactly the plain score^3 normalisation.
    """
    cubes = {key: emission_cube(scores[key]) for key in sorted(scores, key=str)}
    if sources is not None:
        groups: dict[str, list] = {}
        for key, cube in cubes.items():
            if cube > 0.0 and key in sources and sources[key] is not None:
                groups.setdefault(canonicalize_source(sources[key]), []).append(key)
        for members in groups.values():
            if len(members) > 1:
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
