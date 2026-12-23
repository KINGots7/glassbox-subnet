"""Live-round secret sequence seeds.

Live validator rounds must never default to the public canonical
``DEFAULT_SEQUENCE_SEED``: when ``--sequence-seed`` is not supplied, every
round draws a fresh cryptographically random secret seed (``secrets`` module),
hidden from ``GET /round`` until the reveal deadline and published only in the
post-reveal audit bundle. Local fixture grading, the simulation and the web
demo keep the canonical default so existing scores stay stable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from itertools import islice
from pathlib import Path

from glassbox.protocol import RoundManager, http_get_json
from glassbox.server import RoundServer
from glassbox.validator_node import live_round_bundles, load_task_bundle
from validator.grading import grade_source
from validator.sequence_generator import DEFAULT_SEQUENCE_SEED, generate_sequence

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "contracts" / "fixtures"

_HEX64 = re.compile(r"0x[0-9a-f]{64}")


def _source(name: str) -> str:
    return (FIXTURES / f"{name}.sol").read_text(encoding="utf-8")


def _args(**overrides) -> argparse.Namespace:
    base = {
        "task": "creation",
        "seed": None,
        "seed_file": None,
        "sequence_seed": None,
        "runtime_task_path": None,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


def _fixed_seed(label: str) -> str:
    return "0x" + hashlib.sha256(label.encode() if isinstance(label, str) else label).hexdigest()


# --------------------------------------------------------------------------
# Live defaults: fresh secret seed per round
# --------------------------------------------------------------------------


def test_live_default_draws_fresh_non_canonical_sequence_seed():
    original, task_public, task_id, audit_meta = load_task_bundle("creation")
    seed = original.sequence_seed
    assert seed != DEFAULT_SEQUENCE_SEED
    assert _HEX64.fullmatch(seed)
    assert audit_meta["sequence_seed"] == seed
    # The public task handed to miners must not leak the seed.
    assert seed not in json.dumps(task_public)
    # A second live bundle draws a different secret seed.
    second = load_task_bundle("creation")[0]
    assert second.sequence_seed != seed
    assert _HEX64.fullmatch(second.sequence_seed)


def test_live_generated_task_defaults_to_random_sequence_seed():
    original, task_public, task_id, audit_meta = load_task_bundle("generated")
    assert original.sequence_seed != DEFAULT_SEQUENCE_SEED
    assert _HEX64.fullmatch(original.sequence_seed)
    assert audit_meta["sequence_seed"] == original.sequence_seed
    assert audit_meta["generator_seed"] == original.generator_seed
    assert original.sequence_seed not in json.dumps(task_public)


def test_two_live_rounds_get_different_sequence_seeds():
    bundles = list(islice(live_round_bundles(_args(rounds=0), rounds=0), 3))
    seeds = [bundle[0].sequence_seed for bundle in bundles]
    assert len(set(seeds)) == 3
    assert all(seed != DEFAULT_SEQUENCE_SEED for seed in seeds)
    assert all(_HEX64.fullmatch(seed) for seed in seeds)


def test_generated_rounds_regenerate_contract_without_pinned_seed():
    bundles = list(islice(live_round_bundles(_args(task="generated", rounds=0), rounds=0), 2))
    first, second = (bundle[0] for bundle in bundles)
    assert first.generator_seed != second.generator_seed
    assert first.task_id != second.task_id
    assert first.sequence_seed != second.sequence_seed


def test_pinned_seeds_are_rejected_for_multi_round_runs():
    """v0.6.0: reusing a fixed seed across rounds leaks the published answer."""
    import pytest

    pinned = _fixed_seed(b"pinned-live-sequence")
    for kwargs, rounds in (
        ({"task": "generated", "seed": "0x1234", "sequence_seed": pinned}, 0),
        ({"task": "generated", "seed": "0x1234", "sequence_seed": pinned}, 2),
        ({"sequence_seed": pinned}, 0),
        ({"task": "generated", "seed_file": "/tmp/seed"}, 2),
    ):
        with pytest.raises(ValueError) as exc:
            list(islice(live_round_bundles(_args(**kwargs), rounds=rounds), 1))
        message = str(exc.value)
        assert "cannot be reused across multiple live rounds" in message
        assert "leaks the answer" in message


def test_pinned_seed_is_allowed_for_a_single_round():
    pinned = _fixed_seed(b"pinned-single-round")
    bundles = list(
        live_round_bundles(
            _args(task="generated", seed="0x1234", sequence_seed=pinned), rounds=1
        )
    )
    assert len(bundles) == 1
    assert bundles[0][0].sequence_seed == pinned


# --------------------------------------------------------------------------
# Seed secrecy: hidden pre-reveal, published post-reveal
# --------------------------------------------------------------------------


def _round_with_live_bundle():
    original, task_public, task_id, audit_meta = load_task_bundle("creation")
    now = [1_000_000.0]

    manager = RoundManager("validator-hotkey", set(), clock=lambda: now[0])
    manager.start_round(
        round_id=7,
        task_id=task_id,
        task=task_public,
        commit_window=10.0,
        reveal_window=10.0,
        audit=audit_meta,
    )
    return manager, now, audit_meta["sequence_seed"]


def test_pre_reveal_round_does_not_contain_sequence_seed():
    manager, now, seed = _round_with_live_bundle()
    assert seed != DEFAULT_SEQUENCE_SEED
    with RoundServer(manager, host="127.0.0.1", port=0) as server:
        status, round_info = http_get_json(server.url, "/round")
        assert status == 200
        assert seed not in json.dumps(round_info)
        # The audit endpoint is withheld entirely before the reveal deadline.
        audit_status, audit_resp = http_get_json(server.url, "/round/audit")
    assert audit_status == 409
    assert audit_resp["ok"] is False
    assert seed not in json.dumps(audit_resp)


def test_post_reveal_audit_bundle_publishes_sequence_seed():
    manager, now, seed = _round_with_live_bundle()
    now[0] = manager.round.reveal_deadline + 1.0
    code, bundle = manager.audit_bundle(7)
    assert code == 200
    audit = bundle["audit"]
    assert audit["sequence_seed"] == seed
    # The published scenario is exactly reproducible from the public bundle.
    assert generate_sequence(audit["abi"], audit["sequence_seed"], audit["metadata"]) == audit["scenario"]


# --------------------------------------------------------------------------
# Local defaults stay canonical
# --------------------------------------------------------------------------


def test_local_grading_default_is_canonical_seed(original):
    assert original.sequence_seed == DEFAULT_SEQUENCE_SEED
    result = grade_source("HonestRebuild", _source("HonestRebuild"), original)
    assert result.sequence_seed == DEFAULT_SEQUENCE_SEED
    assert result.breakdown.total > 0.9
