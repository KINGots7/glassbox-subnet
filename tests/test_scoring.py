from __future__ import annotations

import pytest

from validator.scoring import compute_score, normalise_behaviour


def test_normalise_behaviour_removes_revert_baseline():
    assert normalise_behaviour(0.20, 0.20) == pytest.approx(0.0)
    assert normalise_behaviour(1.00, 0.20) == pytest.approx(1.0)
    assert normalise_behaviour(0.60, 0.20) == pytest.approx(0.5)
    assert normalise_behaviour(0.10, 0.20) == 0.0  # clamped at zero
    assert normalise_behaviour(0.50, 1.0) == 0.0


def test_score_formula_weights_and_emission():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.2,
        abi_f1=0.9,
        readability_raw=0.8,
        backdoor_ok=True,
    )
    # 0.80 * 1.0 + 0.10 * 0.9 + 0.10 * 0.8
    assert b.behaviour == pytest.approx(1.0)
    assert b.readability == pytest.approx(0.8)
    assert b.total == pytest.approx(0.97)
    assert b.emission_weight == pytest.approx(0.97 ** 3)
    assert not b.backdoor_cap_applied


def test_readability_locked_below_threshold():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=0.90,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=True,
    )
    assert b.behaviour == pytest.approx(0.90)
    assert not b.readability_unlocked
    assert b.readability == 0.0
    assert b.total == pytest.approx(0.80 * 0.90 + 0.10 * 1.0)


def test_gate_failure_zeroes_score():
    for kwargs in (
        {"anti_cheat_ok": False, "compiled_ok": True},
        {"anti_cheat_ok": True, "compiled_ok": False},
        {"anti_cheat_ok": False, "compiled_ok": False},
    ):
        b = compute_score(
            behaviour_raw=1.0,
            revert_baseline=0.0,
            abi_f1=1.0,
            readability_raw=1.0,
            backdoor_ok=True,
            **kwargs,
        )
        assert b.total == 0.0
        assert b.emission_weight == 0.0
        assert not b.gates_passed


def test_revert_baseline_behaviour_zeroes_score():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=0.2,
        revert_baseline=0.2,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=False,
    )
    assert b.behaviour == 0.0
    assert b.total == 0.0
    assert b.emission_weight == 0.0


def test_backdoor_miss_caps_total_at_040():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=False,
        original_has_backdoor=True,
    )
    assert b.total_before_cap == pytest.approx(1.0)
    assert b.total == pytest.approx(0.40)
    assert b.backdoor_cap_applied
    assert b.emission_weight == pytest.approx(0.40 ** 3)


def test_backdoor_cap_does_not_raise_low_score():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=0.3,
        revert_baseline=0.0,
        abi_f1=0.5,
        readability_raw=1.0,
        backdoor_ok=False,
        original_has_backdoor=True,
    )
    assert b.total_before_cap == pytest.approx(0.8 * 0.3 + 0.1 * 0.5)
    assert b.total == pytest.approx(b.total_before_cap)
    assert b.backdoor_cap_applied


def test_no_cap_when_original_has_no_backdoor():
    b = compute_score(
        anti_cheat_ok=True,
        compiled_ok=True,
        behaviour_raw=1.0,
        revert_baseline=0.0,
        abi_f1=1.0,
        readability_raw=1.0,
        backdoor_ok=False,
        original_has_backdoor=False,
    )
    assert b.total == pytest.approx(1.0)
    assert not b.backdoor_cap_applied
