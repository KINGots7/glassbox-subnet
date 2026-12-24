from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from validator.grading import PROJECT_ROOT, grade_source, load_or_export_original  # noqa: E402

FIXTURES = [
    "HonestRebuild",
    "SubtleBugRebuild",
    "AssemblyCheater",
    "RevertStub",
    "ProxyCheater",
    "MissingBackdoorRebuild",
]


@pytest.fixture(autouse=True)
def _disable_4byte_network_lookup(monkeypatch):
    """Tests must never hit the network: disable the optional best-effort
    4byte.directory lookup in the miner prompt by default. Tests that exercise
    the lookup set/del GLASSBOX_4BYTE_LOOKUP explicitly and mock urlopen."""
    monkeypatch.setenv("GLASSBOX_4BYTE_LOOKUP", "0")


@pytest.fixture(scope="session")
def original():
    return load_or_export_original()


@pytest.fixture(scope="session")
def graded(original):
    results = {}
    for name in FIXTURES:
        path = PROJECT_ROOT / "contracts" / "fixtures" / f"{name}.sol"
        results[name] = grade_source(name, path.read_text(encoding="utf-8"), original)
    return results
