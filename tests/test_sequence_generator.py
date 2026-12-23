from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from validator.differential_replay import SCENARIO
from validator.generator import generate_source, generate_task
from validator.grading import grade_source, load_or_export_original
from validator.sequence_generator import (
    DEFAULT_SEQUENCE_SEED,
    MYSTERY_TOKEN_ABI,
    generate_sequence,
    infer_backdoor_type,
)

ROOT = Path(__file__).resolve().parent.parent


def _source(name: str) -> str:
    return (ROOT / "contracts" / "fixtures" / f"{name}.sol").read_text(encoding="utf-8")


def test_default_seed_reproduces_canonical_mystery_scenario():
    assert generate_sequence(MYSTERY_TOKEN_ABI, DEFAULT_SEQUENCE_SEED) == SCENARIO
    assert len(SCENARIO) >= 40
    assert infer_backdoor_type(MYSTERY_TOKEN_ABI) == "freeze"


def test_different_seeds_produce_different_sequences():
    seed_a = "0x" + hashlib.sha256(b"sequence-a").hexdigest()
    seed_b = "0x" + hashlib.sha256(b"sequence-b").hexdigest()
    seq_a = generate_sequence(MYSTERY_TOKEN_ABI, seed_a)
    seq_b = generate_sequence(MYSTERY_TOKEN_ABI, seed_b)
    assert seq_a != seq_b
    # Both still cover normal paths, guards and the admin/backdoor path.
    ids_a = {s["id"] for s in seq_a}
    assert {"transfer_ok", "transfer_insufficient", "owner_freeze", "unfreeze"} <= ids_a
    assert any(s["group"] == "edge_cases" for s in seq_a)
    # Seeded amounts differ from the canonical sequence and from each other.
    assert [s["args"] for s in seq_a] != [s["args"] for s in SCENARIO]
    assert seq_a != seq_b


def test_generator_is_deterministic_for_same_seed():
    seed = "0x" + hashlib.sha256(b"sequence-determinism").hexdigest()
    assert generate_sequence(MYSTERY_TOKEN_ABI, seed) == generate_sequence(MYSTERY_TOKEN_ABI, seed)


def test_different_seeds_produce_different_sequences_for_generated_tasks():
    task = generate_task("0x" + hashlib.sha256(b"generated-vary").hexdigest())
    # Local/default generated tasks keep the canonical sequence seed.
    assert task.sequence_seed == DEFAULT_SEQUENCE_SEED
    seed_a = "0x" + hashlib.sha256(b"generated-seq-a").hexdigest()
    seed_b = "0x" + hashlib.sha256(b"generated-seq-b").hexdigest()
    seq_a = generate_sequence(task.abi, seed_a, task.metadata)
    seq_b = generate_sequence(task.abi, seed_b, task.metadata)
    assert seq_a != seq_b
    assert seq_a != task.scenario()  # both differ from the canonical sequence
    assert seq_b != task.scenario()
    assert [s["args"] for s in seq_a] != [s["args"] for s in seq_b]
    # Seeded sequences still cover the normal paths, guards and backdoor path.
    ids_a = {s["id"] for s in seq_a}
    assert {"transfer_ok", "transfer_insufficient"} <= ids_a


def test_sequence_generator_works_for_mystery_token_and_reproduces_scores(original):
    seed = "0x" + hashlib.sha256(b"mystery-seeded-round").hexdigest()
    scenario = generate_sequence(original.abi, seed, original.metadata)
    assert scenario == generate_sequence(original.abi, seed, original.metadata)
    honest_source = _source("HonestRebuild")

    first = grade_source("HonestRebuild", honest_source, original, sequence_seed=seed)
    second = grade_source("HonestRebuild", honest_source, original, sequence_seed=seed)
    assert first.breakdown.total == pytest.approx(second.breakdown.total)
    assert first.breakdown.behaviour == pytest.approx(second.breakdown.behaviour)
    assert first.breakdown.total >= 0.95
    assert first.replay is not None and second.replay is not None
    assert first.replay.checks == second.replay.checks
    assert first.replay.raw_score == second.replay.raw_score
    assert first.sequence_seed == seed

    missing = grade_source("MissingBackdoorRebuild", _source("MissingBackdoorRebuild"), original, sequence_seed=seed)
    assert missing.breakdown.backdoor_cap_applied
    assert missing.breakdown.total <= 0.40


def test_sequence_generator_works_on_freshly_generated_procedural_contracts():
    found = {}
    for index in range(500):
        seed = "0x" + hashlib.sha256(f"seq-gen-{index}".encode()).hexdigest()
        _, params = generate_source(seed)
        if params["backdoor_type"] not in found:
            found[params["backdoor_type"]] = seed
        if len(found) == 4:
            break
    sequence_seed = "0x" + hashlib.sha256(b"generated-seq").hexdigest()
    for backdoor_type, seed in found.items():
        task = generate_task(seed, sequence_seed=sequence_seed)
        scenario = generate_sequence(task.abi, sequence_seed, task.metadata)
        assert scenario == task.scenario()
        assert scenario
        # Every step references a function that exists in the generated ABI.
        from validator.sequence_generator import abi_signatures

        sigs = abi_signatures(task.abi)
        for step in scenario:
            assert step["sig"] in sigs, (backdoor_type, step)
        original = task.original_artifact()
        first = grade_source("GeneratedHonest", task.source, original, sequence_seed=sequence_seed)
        second = grade_source("GeneratedHonest", task.source, original, sequence_seed=sequence_seed)
        assert first.breakdown.gates_passed
        assert first.breakdown.total == pytest.approx(second.breakdown.total)
        assert first.breakdown.total >= 0.95
        assert first.replay is not None and second.replay is not None
        assert first.replay.checks == second.replay.checks
        assert first.replay.backdoor_type == backdoor_type
