"""Deterministic score^3 -> normalised validator weights."""

from __future__ import annotations

from typing import Mapping


def emission_cube(score: float) -> float:
    """Per-miner emission weight before normalisation: ``max(0, score) ** 3``."""
    return max(0.0, float(score)) ** 3


def normalise_scores(scores: Mapping) -> dict:
    """Map miner key -> normalised weight where weight_i = score_i^3 / sum(score_j^3).

    Returns an empty dict when there are no scores or every score is zero (the
    caller should submit no weights in that case rather than all-zero weights).
    Keys are emitted in sorted order for determinism.
    """
    cubes = {key: emission_cube(scores[key]) for key in sorted(scores, key=str)}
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
