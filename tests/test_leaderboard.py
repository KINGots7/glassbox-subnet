"""docs/LEADERBOARD.md must be exactly what scripts/build_leaderboard.py produces."""

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("build_leaderboard", ROOT / "scripts" / "build_leaderboard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs a git checkout")
def test_leaderboard_matches_script_output():
    mod = _load()
    assert (ROOT / "docs" / "LEADERBOARD.md").read_text() == mod.build()


def test_real_contracts_rows_use_v082_results():
    rows, files = _load().real_rows()
    assert len(rows) == 2 and all("results_v082" in f for f in files)
    assert all("9/9" in r[3] for r in rows)
