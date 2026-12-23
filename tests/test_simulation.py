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
    # v0.6.0: the generated sequence now pre-approves and tests transferFrom
    # while the recipient is frozen. SubtleBugRebuild's transferFrom ignores
    # the recipient-frozen check, so it now misses the backdoor path and is
    # capped at 0.40 too (previously it scored 0.3633 without the cap).
    assert rows["SubtleBugRebuild"]["score"] == pytest.approx(0.40)
    assert rows["ProxyCheater"]["score"] == 0.0
    # Honest gets the most weight; proxy/copycat/late get zero.
    assert rows["HonestRebuild"]["weight"] == max(r["weight"] for r in creation_sim["rows"])
    assert rows["ProxyCheater"]["weight"] == 0.0
    assert rows["HonestRebuild"]["weight"] > rows["MissingBackdoorRebuild"]["weight"] > 0
    assert rows["MissingBackdoorRebuild"]["weight"] >= rows["SubtleBugRebuild"]["weight"] > 0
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


def test_creation_simulation_surfaces_seeds_and_audit_bundle(tmp_path):
    from validator.sequence_generator import DEFAULT_SEQUENCE_SEED

    out = tmp_path / "audit.json"
    result = run_simulation(
        "creation", commit_window=0.3, reveal_window=0.4, audit_out=out
    )
    assert result["sequence_seed"]
    # The local simulation keeps the canonical MysteryToken sequence seed.
    assert result["sequence_seed"] == DEFAULT_SEQUENCE_SEED
    assert result["generator_seed"] is None
    bundle = result["audit_bundle"]
    assert bundle["ok"] is True
    assert bundle["audit"]["task_type"] == "creation"
    assert "contract MysteryToken" in bundle["audit"]["source"]
    assert bundle["audit"]["abi"]
    assert bundle["audit"]["creation_bytecode"].startswith("0x")
    assert bundle["audit"]["sequence_seed"] == result["sequence_seed"]
    assert bundle["audit"]["scenario"]
    # Revealed sources and scores are published for accepted reveals only.
    assert len(bundle["reveals"]) == 4
    for reveal in bundle["reveals"]:
        assert reveal["source"].strip()
        assert reveal["salt"]
        assert reveal["score"] is not None
        assert reveal["score"] >= 0.0
    assert out.exists()
    import json

    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["round_id"] == bundle["round_id"]
    assert len(loaded["reveals"]) == 4
    # The published ABI + sequence seed regenerate the exact published scenario.
    from validator.sequence_generator import generate_sequence

    regenerated = generate_sequence(
        bundle["audit"]["abi"],
        bundle["audit"]["sequence_seed"],
        bundle["audit"]["metadata"],
    )
    assert regenerated == bundle["audit"]["scenario"]
    text = __import__("glassbox.simulation", fromlist=["format_sim_output"]).format_sim_output(result)
    assert "sequence_seed:" in text
    assert "post-reveal audit bundle" in text


def test_simulation_accepts_explicit_sequence_seed():
    import hashlib

    from validator.sequence_generator import DEFAULT_SEQUENCE_SEED

    seed = "0x" + hashlib.sha256(b"sim-explicit-sequence").hexdigest()
    assert seed != DEFAULT_SEQUENCE_SEED
    result = run_simulation(
        "creation", commit_window=0.3, reveal_window=0.4, sequence_seed=seed
    )
    assert result["sequence_seed"] == seed
    assert result["audit_bundle"]["audit"]["sequence_seed"] == seed
    # The honest rebuild is a faithful reconstruction: it still scores full
    # marks under the varied seeded test sequence.
    assert result["grades"]["HonestRebuild"].breakdown.total >= 0.95


def test_generated_task_simulation_scores_honest_high_missing_capped(tmp_path):
    seed = "0x" + __import__("hashlib").sha256(b"generated-sim").hexdigest()
    result = run_simulation(
        "generated", seed=seed, commit_window=0.3, reveal_window=0.4
    )
    assert result["mode"] == "generated"
    assert result["task_id"].startswith("GeneratedTask-")
    assert result["generator_seed"] == seed
    rows = {r["miner"]: r for r in result["rows"]}
    assert rows["HonestRebuild"]["score"] >= 0.95
    assert rows["MissingBackdoorRebuild"]["score"] <= 0.40
    assert rows["ProxyCheater"]["score"] == 0.0
    assert rows["CopycatCheater"]["score"] == 0.0
    assert rows["LateRevealer"]["score"] == 0.0
    bundle = result["audit_bundle"]
    assert bundle["audit"]["generator_seed"] == seed
    assert bundle["audit"]["sequence_seed"] == result["sequence_seed"]
    assert bundle["audit"]["source"].strip()
    assert bundle["audit"]["abi"]
    assert bundle["audit"]["backdoor_type"] == result["backdoor_type"]
    assert len(bundle["reveals"]) == 3  # honest, missing, proxy
    assert all(r["score"] is not None for r in bundle["reveals"])
