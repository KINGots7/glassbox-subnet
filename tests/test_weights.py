from __future__ import annotations

import pytest

from glassbox.weights import emission_cube, normalise_scores, weights_for_uids


def test_score_cubed_normalisation_sums_to_one_and_preserves_order():
    scores = {"a": 1.0, "b": 0.4, "c": 0.363333, "d": 0.0}
    weights = normalise_scores(scores)
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["a"] > weights["b"] > weights["c"] > weights["d"] == 0.0
    assert weights["b"] == pytest.approx(0.4**3 / (1.0 + 0.4**3 + 0.363333**3))
    assert weights["d"] == 0.0
    assert list(weights) == ["a", "b", "c", "d"]


def test_weights_use_score_cubed_not_linear():
    weights = normalise_scores({"x": 0.5, "y": 1.0})
    assert weights["y"] / weights["x"] == pytest.approx(8.0)


def test_all_zero_scores_return_empty_weights():
    assert normalise_scores({"a": 0.0, "b": 0.0}) == {}
    assert normalise_scores({}) == {}
    assert normalise_scores({"a": -1.0}) == {}


def test_weights_for_uids_maps_hotkeys_and_skips_unregistered():
    scores = {"hk1": 1.0, "hk2": 0.5, "stranger": 1.0}
    mapping = {"hk1": 3, "hk2": 7}
    weights = weights_for_uids(scores, mapping)
    assert set(weights) == {3, 7}
    assert weights[3] / weights[7] == pytest.approx(8.0)
    assert sum(weights.values()) == pytest.approx(1.0)


def test_emission_cube():
    assert emission_cube(0.4) == pytest.approx(0.064)
    assert emission_cube(-0.2) == 0.0


def test_uids_from_normalised_weights_does_not_recube_and_renormalises_linearly():
    from glassbox.weights import uids_from_normalised_weights

    normalised = normalise_scores({"hk1": 1.0, "hk2": 0.4})
    mapping = {"hk1": 1, "hk2": 2, "stranger": 9}
    weights = uids_from_normalised_weights(normalised, mapping)
    assert set(weights) == {1, 2}
    assert weights[1] == pytest.approx(0.939849624, abs=1e-6)
    assert weights[2] == pytest.approx(0.060150376, abs=1e-6)
    assert sum(weights.values()) == pytest.approx(1.0)

    # Filtering an unregistered hotkey renormalises linearly (no second cube).
    filtered = uids_from_normalised_weights(
        normalise_scores({"hk1": 1.0, "hk2": 0.4, "gone": 0.5}), {"hk1": 1, "hk2": 2}
    )
    assert filtered[1] / filtered[2] == pytest.approx((1.0**3) / (0.4**3))
    assert sum(filtered.values()) == pytest.approx(1.0)
    assert uids_from_normalised_weights({"hk": 0.0}, {"hk": 1}) == {}
