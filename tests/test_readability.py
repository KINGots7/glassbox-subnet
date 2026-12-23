from __future__ import annotations

from pathlib import Path

from validator.readability import readability_score

ROOT = Path(__file__).resolve().parent.parent


def test_honest_rebuild_scores_perfect_readability():
    source = (ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text()
    assert readability_score(source)["score"] == 1.0


def test_hex_blobs_penalised():
    source = 'contract C { bytes constant B = hex"' + "ab" * 64 + '"; }'
    result = readability_score(source)
    assert result["score"] < 1.0
    assert any("hex blob" in p for p in result["penalties"])


def test_meaningless_names_penalised():
    source = "contract C { function f() external pure returns (uint) { uint x = 1; return x; } }"
    result = readability_score(source)
    assert result["score"] < 1.0


def test_deterministic():
    source = (ROOT / "contracts" / "fixtures" / "SubtleBugRebuild.sol").read_text()
    assert readability_score(source) == readability_score(source)
