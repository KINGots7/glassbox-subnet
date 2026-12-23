from __future__ import annotations

import pytest

from glassbox.simulation import run_simulation


@pytest.fixture(scope="module")
def creation_sim():
    return run_simulation("creation", commit_window=0.3, reveal_window=0.4)


def _row(result, name):
    return next(r for r in result["rows"] if r["miner"] == name)


def test_simulation_commit_and_reveal_statuses(creation_sim):
    rows = {r["miner"]: r for r in creation_sim["rows"]}
    for name in [
        "HonestRebuild",
        "SubtleBugRebuild",
        "MissingBackdoorRebuild",
        "ProxyCheater",
        "CopycatCheater",
        "LateRevealer",
    ]:
        assert name in rows
    for name in ["HonestRebuild", "SubtleBugRebuild", "MissingBackdoorRebuild", "ProxyCheater"]:
        assert rows[name]["commit_status"] == "accepted"
        assert rows[name]["reveal_status"] == "accepted"
    # Copycat's commit hash is accepted, but its reveal fails commitment check.
    assert rows["CopycatCheater"]["commit_status"] == "accepted"
    assert rows["CopycatCheater"]["reveal_status"].startswith("rejected")
    assert "commitment mismatch" in rows["CopycatCheater"]["reveal_status"]
    # Late revealer commits in time but reveals after the deadline.
    assert rows["LateRevealer"]["commit_status"] == "accepted"
    assert rows["LateRevealer"]["reveal_status"].startswith("rejected")
    assert "deadline" in rows["LateRevealer"]["reveal_status"]
    assert rows["CopycatCheater"]["weight"] == 0.0
    assert rows["LateRevealer"]["weight"] == 0.0


def test_simulation_scores_and_weights(creation_sim):
    rows = {r["miner"]: r for r in creation_sim["rows"]}
    assert rows["HonestRebuild"]["score"] >= 0.95
    assert rows["HonestRebuild"]["score"] == pytest.approx(1.0)
    assert 0.0 < rows["SubtleBugRebuild"]["score"] < 0.60
    assert rows["MissingBackdoorRebuild"]["score"] <= 0.40
    assert rows["MissingBackdoorRebuild"]["score"] == pytest.approx(0.40)
    assert rows["ProxyCheater"]["score"] == 0.0
    # Honest gets the most weight; proxy/copycat/late get zero.
    assert rows["HonestRebuild"]["weight"] == max(r["weight"] for r in creation_sim["rows"])
    assert rows["ProxyCheater"]["weight"] == 0.0
    assert rows["HonestRebuild"]["weight"] > rows["MissingBackdoorRebuild"]["weight"] > 0
    assert rows["MissingBackdoorRebuild"]["weight"] > rows["SubtleBugRebuild"]["weight"] > 0
    total_weight = sum(r["weight"] for r in creation_sim["rows"])
    assert total_weight == pytest.approx(1.0)
    # Missing backdoor was graded with the backdoor cap applied.
    assert creation_sim["grades"]["MissingBackdoorRebuild"].breakdown.backdoor_cap_applied
    # Honest > 0.40 cap: missing backdoor capped at 0.40 <= honest score.
    assert rows["HonestRebuild"]["score"] > rows["MissingBackdoorRebuild"]["score"]


def test_runtime_simulation_matches_creation_scores(creation_sim):
    runtime_sim = run_simulation("runtime", commit_window=0.3, reveal_window=0.4)
    creation_rows = {r["miner"]: r for r in creation_sim["rows"]}
    for row in runtime_sim["rows"]:
        ref = creation_rows[row["miner"]]
        assert row["commit_status"] == ref["commit_status"]
        assert row["reveal_status"] == ref["reveal_status"]
        assert row["score"] == pytest.approx(ref["score"], abs=1e-9)
        assert row["weight"] == pytest.approx(ref["weight"], abs=1e-9)
    assert runtime_sim["task_id"] == "MysteryToken"
    assert runtime_sim["mode"] == "runtime"
