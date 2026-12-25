"""v0.8.0: worthless unique answers must not lift the pay of copied ones."""

from __future__ import annotations

import pytest

from glassbox.score_history import ScoreHistory

GOOD = 0.985


def operator_share(hotkeys: int, copied_rounds: int, junk_score: float = 0.05) -> float:
    """One operator against four miners that answer every round well."""
    history = ScoreHistory(10)
    for r in range(10):
        scores = {f"field{i}": GOOD for i in range(4)}
        keys = {f"field{i}": f"field{i}-{r}" for i in range(4)}
        for j in range(hotkeys):
            copied = r < copied_rounds
            scores[f"op{j}"] = GOOD if copied else junk_score
            keys[f"op{j}"] = f"copy-{r}" if copied else f"junk-{j}-{r}"
        history.record_round(r, scores, keys=keys, completed=r)
    return sum(w for hk, w in history.weights().items() if hk.startswith("op"))


@pytest.mark.parametrize("hotkeys", [1, 2, 10, 50])
def test_copying_every_round_earns_one_payment(hotkeys):
    assert operator_share(hotkeys, 10) == pytest.approx(0.2)


@pytest.mark.parametrize("hotkeys", [2, 10, 50])
@pytest.mark.parametrize("copied_rounds", [9, 8, 7, 5])
def test_junk_rounds_do_not_lift_the_share(hotkeys, copied_rounds):
    assert operator_share(hotkeys, copied_rounds) < 0.2


def test_one_copied_round_only_costs_that_round():
    history = ScoreHistory(10)
    for r in range(10):
        keys = {"a": f"a{r}", "b": "a0" if r == 0 else f"b{r}", "c": f"c{r}"}
        history.record_round(r, dict.fromkeys("abc", GOOD), keys=keys, completed=r)
    w = history.weights()
    assert w["a"] == pytest.approx(w["b"])
    assert w["a"] / w["c"] == pytest.approx(((9 + 0.5 ** (1 / 3)) / 10) ** 3)
