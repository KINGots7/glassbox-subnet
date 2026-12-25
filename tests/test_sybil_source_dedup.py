"""Same-source Sybil protection: identical revealed sources are paid once.

Swift Bot Labs' audit finding #1: before this fix the same source sent from
N hotkeys was paid N times (1 operator vs 4 equally good miners: 20% -> 33%
-> 56% -> 71% for 1/2/5/10 hotkeys). ``normalise_scores(..., sources=...)``
now groups hotkeys by ``canonicalize_source`` and splits one share between
them. Findings #2-#4 (round averaging, cap-as-factor, burn) are deliberately
NOT changed here, so every published score and weight stays the same.
"""

from __future__ import annotations

import glob
import json
import os

import pytest

from glassbox.weights import canonicalize_source, emission_cube, normalise_scores
from validator.scoring import compute_score

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SOURCE = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Token {
    mapping(address => uint256) public balanceOf;
    string public name = "Glass // Box /* token */";

    function transfer(address to, uint256 amount) external returns (bool) {
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}
"""

# Same code: extra comments, different indentation and line breaks.
SOURCE_REFORMATTED = """// foo
pragma   solidity ^0.8.20; /* bar */
contract Token{ mapping( address=>uint256 ) public balanceOf;
  string public name = "Glass // Box /* token */"; // trailing note
    /* multi
       line */ function transfer(address to,uint256 amount)external returns(bool){
balanceOf[msg.sender]-=amount; balanceOf[to]+=amount; return true; } }
"""


def _field(n: int = 4, score: float = 0.985) -> tuple[dict, dict]:
    scores = {f"honest{i}": score for i in range(n)}
    sources = {f"honest{i}": SOURCE.replace("Token", f"Token{i}") for i in range(n)}
    return scores, sources


# --- canonicalize_source --------------------------------------------------

def test_comments_and_whitespace_do_not_change_the_canonical_form():
    assert canonicalize_source(SOURCE) == canonicalize_source(SOURCE_REFORMATTED)
    assert canonicalize_source("uint x; // foo") == canonicalize_source("uint   x ; /* bar */")


def test_string_literals_are_kept_verbatim():
    canon = canonicalize_source(SOURCE)
    # comment markers inside a string are not comments
    assert '"Glass // Box /* token */"' in canon
    assert canonicalize_source('string s = "a  b";') != canonicalize_source('string s = "a b";')
    assert canonicalize_source("string s = 'x\\'y';") == "string s='x\\'y';"


def test_tokens_are_not_merged():
    assert canonicalize_source("uint256 x") == "uint256 x"
    assert canonicalize_source("uint256/*c*/x") == "uint256 x"
    assert canonicalize_source("return\ntrue") == "return true"
    assert canonicalize_source("uint256 x") != canonicalize_source("uint256x")


def test_different_code_stays_different():
    assert canonicalize_source(SOURCE) != canonicalize_source(SOURCE.replace("-= amount", "-= amount / 2"))


# --- normalise_scores(..., sources=...) -------------------------------------

@pytest.mark.parametrize("n", [1, 2, 5, 10])
def test_an_operator_with_n_identical_hotkeys_keeps_one_share(n):
    scores, sources = _field()
    for i in range(n):
        scores[f"op{i}"] = 0.985
        sources[f"op{i}"] = SOURCE
    weights = normalise_scores(scores, sources=sources)
    operator = sum(weights[f"op{i}"] for i in range(n))
    assert operator == pytest.approx(0.20, abs=1e-12)
    for i in range(n):
        assert weights[f"op{i}"] == pytest.approx(0.20 / n, abs=1e-12)
    for i in range(4):
        assert weights[f"honest{i}"] == pytest.approx(0.20, abs=1e-12)
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize("n, old_share", [(1, 0.20), (2, 1 / 3), (5, 5 / 9), (10, 10 / 14)])
def test_without_sources_the_old_multiplication_is_unchanged(n, old_share):
    """Documents the audit's numbers: 20% / 33% / 56% / 71% when sources are not passed."""
    scores, _ = _field()
    scores.update({f"op{i}": 0.985 for i in range(n)})
    weights = normalise_scores(scores)
    assert sum(weights[f"op{i}"] for i in range(n)) == pytest.approx(old_share, abs=1e-12)


def test_reformatted_copies_still_count_once():
    scores, sources = _field()
    variants = [SOURCE, SOURCE_REFORMATTED, "/* bar */\n" + SOURCE + "\n// foo", SOURCE.replace("    ", "\t")]
    for i, src in enumerate(variants):
        scores[f"op{i}"] = 0.985
        sources[f"op{i}"] = src
    weights = normalise_scores(scores, sources=sources)
    assert sum(weights[f"op{i}"] for i in range(len(variants))) == pytest.approx(0.20, abs=1e-12)


def test_distinct_sources_with_equal_scores_are_not_merged():
    scores, sources = _field(n=5)
    weights = normalise_scores(scores, sources=sources)
    assert weights == normalise_scores(scores)
    assert all(w == pytest.approx(0.20, abs=1e-12) for w in weights.values())


def test_mixed_scores_with_a_duplicate_group():
    scores = {"a": 1.0, "b": 0.5, "c1": 0.8, "c2": 0.8}
    sources = {"a": "contract A {}", "b": "contract B {}", "c1": "contract C {}", "c2": "contract C { } // copy"}
    weights = normalise_scores(scores, sources=sources)
    cubes = {"a": 1.0, "b": 0.125, "c1": 0.512 / 2, "c2": 0.512 / 2}
    total = sum(cubes.values())
    for key, cube in cubes.items():
        assert weights[key] == pytest.approx(cube / total, abs=1e-12)


def test_zero_scores_and_missing_sources():
    # zero-score copies are ignored (they earn nothing anyway)
    assert normalise_scores({"a": 0.0, "b": 0.0}, sources={"a": "x", "b": "x"}) == {}
    # a hotkey with no source in the mapping is treated as unique
    weights = normalise_scores({"a": 1.0, "b": 1.0}, sources={"a": "contract A {}"})
    assert weights == {"a": 0.5, "b": 0.5}
    weights = normalise_scores({"a": 1.0, "b": 1.0, "z": 0.0}, sources={"a": "c", "b": "c", "z": "c"})
    assert weights == {"a": 0.5, "b": 0.5, "z": 0.0}
    assert normalise_scores({}, sources={}) == {}


def test_sources_none_is_identical_to_the_old_behaviour():
    scores = {"x": 0.5, "y": 1.0, "z": 0.4, "w": 0.0}
    cubes = {k: emission_cube(v) for k, v in scores.items()}
    total = sum(cubes.values())
    expected = {k: cubes[k] / total for k in sorted(scores)}
    assert normalise_scores(scores) == expected
    assert normalise_scores(scores, sources=None) == expected
    assert list(normalise_scores(scores)) == sorted(scores)


def test_hotkey_order_changes_nothing():
    scores, sources = _field()
    scores.update({"op0": 0.985, "op1": 0.985})
    sources.update({"op0": SOURCE, "op1": SOURCE_REFORMATTED})
    a = normalise_scores(scores, sources=sources)
    b = normalise_scores(dict(reversed(scores.items())), sources=dict(reversed(sources.items())))
    assert a == b


# --- published results are unchanged ----------------------------------------

PUBLISHED_RUNS = [
    "v0.6.3_ai_miner",
    "v0.6.3_ai_miner_opus",
    "v0.7.0_ai_miner_opus_hard",
    "v0.7.0_ai_miner_sonnet_hard",
    "v0.7.1_ai_miner_opus_hard",
    "live_768_connectivity",
    "live_768_ai_miners",
    "live_768_external_miner",
]


def _published_rounds():
    rounds = []
    for run in PUBLISHED_RUNS:
        for path in sorted(glob.glob(os.path.join(ROOT, "benchmarks", run, "round_*.json"))):
            with open(path) as fh:
                bundle = json.load(fh)
            reveals = [r for r in bundle.get("reveals", []) if "score" in r]
            if reveals:
                rounds.append((f"{run}/{os.path.basename(path)}", reveals))
    return rounds


def test_all_published_grades_reproduce():
    """The 63 grades Swift Bot Labs checked at 08c45fe, plus OoJae's round 1798200323."""
    grades = [r for _, reveals in _published_rounds() for r in reveals]
    assert len(grades) == 64
    for r in grades:
        total = compute_score(
            anti_cheat_ok=r["gates_passed"] is not False,
            compiled_ok=True,
            behaviour_raw=r["behaviour"],
            revert_baseline=0.0,
            abi_f1=r["abi_f1"],
            readability_raw=r["readability"],
            backdoor_ok=r["backdoor_ok"],
            critical_invariant_failed=r["critical_invariant_ok"] is False,
            extra_selectors=["0x00000001"] if r.get("extra_function_cap_applied") else [],
        ).total
        assert total == pytest.approx(r["score"], abs=2e-6), r["hotkey"]


def test_published_round_weights_are_unchanged_by_source_dedup():
    """Every published round had distinct sources, so the dedup changes no published weight."""
    for label, reveals in _published_rounds():
        scores = {r["hotkey"]: r["score"] for r in reveals}
        sources = {r["hotkey"]: r["source"] for r in reveals}
        assert normalise_scores(scores, sources=sources) == normalise_scores(scores), label


# --- live path: ValidatorSession.serve_round passes revealed sources ---------

def test_live_round_pays_an_identical_source_once():
    import threading
    import time

    from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
    from glassbox.protocol import http_get_json, make_creation_task, signed_post_json
    from glassbox.validator_node import ValidatorSession
    from validator.commit_reveal import compute_commit
    from validator.grading import PROJECT_ROOT, load_or_export_original

    def fixture(name: str) -> str:
        return (PROJECT_ROOT / "contracts" / "fixtures" / f"{name}.sol").read_text(encoding="utf-8")

    honest = fixture("HonestRebuild")
    sources_to_send = {
        "op0": honest,
        "op1": "// same answer, second hotkey\n" + honest.replace("    ", "\t") + "\n/* end */\n",
        "other": fixture("SubtleBugRebuild"),
    }
    original = load_or_export_original()
    validator_kp = generate_keypair()
    kps = {name: generate_keypair() for name in sources_to_send}
    registered = {kp.ss58_address for kp in kps.values()}
    session = ValidatorSession(
        validator_kp.ss58_address,
        registered,
        sender_crypto_types={hk: DEFAULT_CRYPTO_TYPE for hk in registered},
    )
    session.start()
    box: dict = {}
    try:
        round_id = 4242
        thread = threading.Thread(
            target=lambda: box.setdefault(
                "result",
                session.serve_round(
                    original=original,
                    task_id="MysteryToken",
                    task_public=make_creation_task("MysteryToken", original.creation_bytecode),
                    round_id=round_id,
                    commit_window=0.4,
                    reveal_window=0.5,
                    sequence_seed=getattr(original, "sequence_seed", None),
                ),
            ),
            daemon=True,
        )
        thread.start()
        info = None
        deadline = time.time() + 10
        while time.time() < deadline:
            status, payload = http_get_json(session.url, "/round")
            if status == 200 and payload.get("round_id") == round_id:
                info = payload
                break
            time.sleep(0.01)
        assert info is not None
        salt = "0x" + "ab" * 32
        for name, src in sources_to_send.items():
            kp = kps[name]
            code, resp = signed_post_json(
                session.url, "/commit",
                {"hotkey": kp.ss58_address, "round_id": round_id,
                 "commit": compute_commit(kp.ss58_address, round_id, salt, src)},
                kp, validator_kp.ss58_address,
            )
            assert code == 200, resp
        remaining = info["commit_deadline"] + 0.02 - time.time()
        if remaining > 0:
            time.sleep(remaining)
        for name, src in sources_to_send.items():
            kp = kps[name]
            code, resp = signed_post_json(
                session.url, "/reveal",
                {"hotkey": kp.ss58_address, "round_id": round_id, "salt": salt, "source": src},
                kp, validator_kp.ss58_address,
            )
            assert code == 200, resp
        thread.join(timeout=60)
        assert not thread.is_alive()
    finally:
        session.stop()

    result = box["result"]
    hk = {name: kp.ss58_address for name, kp in kps.items()}
    scores, weights = result["scores"], result["weights"]
    assert scores[hk["op0"]] == scores[hk["op1"]] > 0
    assert scores[hk["other"]] > 0
    # the two copies split exactly the share one copy alone would get
    solo = normalise_scores({hk["op0"]: scores[hk["op0"]], hk["other"]: scores[hk["other"]]})
    assert weights[hk["op0"]] == pytest.approx(solo[hk["op0"]] / 2, abs=1e-12)
    assert weights[hk["op1"]] == pytest.approx(solo[hk["op0"]] / 2, abs=1e-12)
    assert weights[hk["other"]] == pytest.approx(solo[hk["other"]], abs=1e-12)
