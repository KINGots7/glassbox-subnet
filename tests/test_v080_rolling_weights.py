"""v0.8.0: rolling multi-round weights (outside audit: "only the last round counts").

Weights are now mean(score * share**(1/3))**3 over the last N completed rounds
(missed rounds count 0), so answering 1 round in 10 earns 0.001/1.001 of what
answering all 10 earns. Single-round grading is unchanged.
"""

from __future__ import annotations

import json
import os
import sys
import types

import pytest

from glassbox.score_history import SCHEMA_VERSION, ScoreHistory, same_source_shares
from glassbox.weights import normalise_scores

from tests.test_sybil_source_dedup import (
    SOURCE,
    SOURCE_REFORMATTED,
    _published_rounds,
    test_all_published_grades_reproduce as _published_grades_check,
)

S = 0.985


def _src(i: int) -> str:
    return SOURCE.replace("Token", f"Token{i}")


def _history_with(rounds: list[dict], window: int = 10, path=None, sources=None) -> ScoreHistory:
    h = ScoreHistory(window, path)
    for i, scores in enumerate(rounds):
        assert h.record_round(i, scores, sources[i] if sources else None, completed=1000.0 + i)
    return h


# --- a/b. sparse and new miners ---------------------------------------------

def test_one_round_in_ten_vs_ten_in_ten():
    rounds = [{"full": S} for _ in range(10)]
    rounds[3]["sparse"] = S
    w = _history_with(rounds).weights()
    assert w["sparse"] == pytest.approx(0.001 / 1.001, rel=1e-12)
    assert w["full"] == pytest.approx(1 / 1.001, rel=1e-12)
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-12)


def test_new_miner_five_of_ten_ramps_up():
    rounds = [{"old": S} for _ in range(10)]
    for i in range(5, 10):
        rounds[i]["new"] = S
    w = _history_with(rounds).weights()
    assert w["new"] == pytest.approx(0.125 / 1.125, rel=1e-12)
    assert w["old"] == pytest.approx(1 / 1.125, rel=1e-12)


def test_only_the_last_round_used_to_count():
    """The audit's finding: by the last round alone both miners got 50%."""
    assert normalise_scores({"sparse": S, "full": S}) == {"full": 0.5, "sparse": 0.5}


# --- c. empty / failed rounds -------------------------------------------------

def test_empty_rounds_are_not_recorded_and_do_not_push_rounds_out():
    h = _history_with([{"a": S}] * 9 + [{"a": S, "b": S}])
    before = h.weights()
    assert len(h) == 10
    assert h.record_round(100, {}) is False  # 0 valid reveals
    assert h.record_round(101, {"a": 0.0, "b": 0.0}) is False  # all scores 0
    assert h.record_round(102, {"a": -1.0}) is False
    assert len(h) == 10
    assert [r["round_id"] for r in h.rounds] == list(range(10))
    assert h.weights() == before
    assert h.weights()["b"] == pytest.approx(0.001 / 1.001, rel=1e-12)


def test_empty_history_gives_no_weights():
    h = ScoreHistory(10)
    assert h.weights() == {}
    assert h.record_round(1, {"a": 0.0}) is False
    assert h.weights() == {}


def test_failed_round_in_validator_loop_is_not_recorded(tmp_path, monkeypatch, capsys):
    hist = tmp_path / "hist.json"
    plan = [
        {"a": S, "b": S},
        RuntimeError("grading crashed"),
        {"a": S},
        {},  # nobody revealed
    ]
    captured = _run_cli(monkeypatch, plan, hist, rounds=4)
    data = json.loads(hist.read_text())
    assert len(data["rounds"]) == 2  # the failed and the empty round are not recorded
    out = capsys.readouterr().out
    assert "failed and was not recorded" in out
    assert "not recorded in the rolling history" in out
    # 3 submissions: rounds 1, 3 and the empty round 4 (history unchanged); none for the failure
    assert len(captured) == 3
    expected = {1: 1 / 1.125, 2: 0.125 / 1.125}
    for key, value in expected.items():
        assert captured[-1][key] == pytest.approx(value, rel=1e-12)
        assert captured[-2][key] == pytest.approx(value, rel=1e-12)


# --- d. persistence ---------------------------------------------------------

def test_restart_reload_gives_identical_weights(tmp_path):
    path = tmp_path / "score_history.json"
    rounds = [{"a": 0.91 + 0.007 * i, "b": 0.5 + 0.03 * i} for i in range(7)]
    rounds[2]["c"] = 0.333333333
    sources = [{"a": SOURCE, "b": SOURCE_REFORMATTED, "c": _src(1)} for _ in range(7)]
    h = _history_with(rounds, path=path, sources=sources)
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["schema_version"] == SCHEMA_VERSION
    assert [r["round_id"] for r in data["rounds"]] == list(range(7))
    assert data["rounds"][0]["completed"] == 1000.0
    # v0.8.0: the group key used (here the canonical-source fallback) is stored too
    from glassbox.weights import source_key

    assert data["rounds"][0]["hotkeys"]["a"] == {"score": 0.91, "share": 0.5, "key": source_key(SOURCE)}
    assert data["rounds"][0]["hotkeys"]["b"]["key"] == source_key(SOURCE)  # reformatted copy
    reloaded = ScoreHistory.load(path, 10)
    assert reloaded.rounds == h.rounds
    assert reloaded.weights() == h.weights()
    assert reloaded.weights({"a", "c"}) == h.weights({"a", "c"})
    # atomic write: no temp file left behind
    assert sorted(os.listdir(tmp_path)) == ["score_history.json"]


@pytest.mark.parametrize(
    "content",
    ["{not json", "[]", '{"schema_version": 999, "rounds": []}', '{"schema_version": 1, "rounds": [{"x": 1}]}', ""],
)
def test_corrupt_file_starts_empty_without_crashing(tmp_path, content):
    path = tmp_path / "h.json"
    path.write_text(content)
    logs: list[str] = []
    h = ScoreHistory.load(path, 10, logger=logs.append)
    assert h.rounds == [] and h.weights() == {}
    assert logs and "warning" in logs[0]
    # the next recorded round overwrites the corrupt file atomically
    assert h.record_round(5, {"a": S})
    assert ScoreHistory.load(path, 10).weights() == {"a": 1.0}
    assert sorted(os.listdir(tmp_path)) == ["h.json"]


def test_missing_file_starts_empty_and_memory_mode_writes_nothing(tmp_path):
    h = ScoreHistory.load(tmp_path / "nope" / "h.json", 10)
    assert h.rounds == []
    mem = ScoreHistory.load(None, 10)
    mem.record_round(1, {"a": S})
    assert mem.weights() == {"a": 1.0}
    assert os.listdir(tmp_path) == []
    h.record_round(1, {"a": S})  # parent directory is created on first save
    assert (tmp_path / "nope" / "h.json").exists()


def test_window_must_be_positive():
    with pytest.raises(ValueError):
        ScoreHistory(0)


# --- e. same-source Sybils across rounds --------------------------------------

@pytest.mark.parametrize("reformat", [False, True])
def test_sybil_group_with_identical_source_earns_one_honest_share(reformat):
    variants = [SOURCE, SOURCE_REFORMATTED, "/* x */\n" + SOURCE + "\n// y", SOURCE.replace("    ", "\t")]
    rounds, sources = [], []
    for r in range(10):
        scores = {f"honest{i}": S for i in range(4)}
        srcs = {f"honest{i}": _src(i) for i in range(4)}
        for j in range(10):
            scores[f"sybil{j}"] = S
            srcs[f"sybil{j}"] = variants[(j + r) % len(variants)] if reformat else SOURCE
        rounds.append(scores)
        sources.append(srcs)
    h = _history_with(rounds, sources=sources)
    w = h.weights()
    sybil_total = sum(w[f"sybil{j}"] for j in range(10))
    assert sybil_total == pytest.approx(w["honest0"], rel=1e-12)
    assert sybil_total == pytest.approx(0.20, abs=1e-12)
    for i in range(4):
        assert w[f"honest{i}"] == pytest.approx(0.20, abs=1e-12)
    assert h.averages()["sybil0"]["avg_share"] == pytest.approx(0.1)


def test_share_is_applied_per_round_before_averaging():
    # "x" answers 4 rounds: 2 alone (share 1), 2 copied with "y" (share 1/2);
    # "y" answers only the 2 copied rounds. "z" answers all 10 alone.
    rounds, sources = [], []
    for r in range(10):
        scores, srcs = {"z": 0.8}, {"z": "contract Z {}"}
        if r in (0, 1):
            scores["x"], srcs["x"] = 0.9, "contract X {}"
        if r in (2, 3):
            scores["x"], srcs["x"] = 0.9, "contract C {}"
            scores["y"], srcs["y"] = 0.9, "contract C { } // copy"
        rounds.append(scores)
        sources.append(srcs)
    h = _history_with(rounds, sources=sources)
    avg = h.averages()
    assert avg["x"]["avg_share"] == pytest.approx(0.75)
    assert avg["y"]["avg_share"] == pytest.approx(0.5)
    raw = {
        "x": (0.9 * (2 + 2 * 0.5 ** (1 / 3)) / 10) ** 3,
        "y": (0.9 * 2 / 10) ** 3 * 0.5,
        "z": 0.8**3 * 1.0,
    }
    total = sum(raw.values())
    w = h.weights()
    for key, value in raw.items():
        assert w[key] == pytest.approx(value / total, rel=1e-12)


def test_same_source_shares_matches_normalise_scores_grouping():
    scores = {"a": 1.0, "b": 0.5, "c1": 0.8, "c2": 0.8, "z": 0.0}
    sources = {"a": "contract A {}", "b": "contract B {}", "c1": "contract C {}", "c2": "contract C { } // copy", "z": "contract C {}"}
    assert same_source_shares(scores, sources) == {"a": 1.0, "b": 1.0, "c1": 0.5, "c2": 0.5, "z": 1.0}
    # one round in the rolling history == today's per-round normalise_scores
    h = ScoreHistory(10)
    h.record_round(1, scores, sources)
    expected = normalise_scores(scores, sources=sources)
    w = h.weights()
    for key, value in expected.items():
        assert w[key] == pytest.approx(value, rel=1e-12)


# --- f. deregistered hotkeys ---------------------------------------------------

def test_deregistered_hotkey_is_excluded_and_rest_renormalised(tmp_path):
    path = tmp_path / "h.json"
    rounds = [{"a": 1.0, "b": 0.8, "gone": 0.9} for _ in range(5)]
    h = _history_with(rounds, path=path)
    full = h.weights()
    w = h.weights(registered_hotkeys={"a", "b", "someone-else"})
    assert set(w) == {"a", "b"}
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-12)
    assert w["a"] / w["b"] == pytest.approx(full["a"] / full["b"], rel=1e-12)
    assert w["b"] / w["a"] == pytest.approx(0.512, rel=1e-12)
    # history itself is untouched
    assert all("gone" in r["hotkeys"] for r in json.loads(path.read_text())["rounds"])
    assert h.weights(registered_hotkeys=set()) == {}


# --- g/h. single miner and window trimming --------------------------------------

def test_single_miner_always_gets_full_weight():
    h = ScoreHistory(10)
    for i in range(1, 11):
        h.record_round(i, {"solo": 0.3 + 0.05 * i})
        assert h.weights() == {"solo": 1.0}


def test_only_the_last_ten_of_fifteen_rounds_count(tmp_path):
    path = tmp_path / "h.json"
    h = ScoreHistory(10, path)
    for i in range(15):
        scores = {"steady": S}
        if i < 5:
            scores["early"] = S  # only in rounds 0..4, which fall out of the window
        if i == 14:
            scores["late"] = S
        h.record_round(i, scores)
    assert [r["round_id"] for r in h.window_rounds()] == list(range(5, 15))
    assert len(json.loads(path.read_text())["rounds"]) == 10
    w = h.weights()
    assert "early" not in w
    assert w["late"] == pytest.approx(0.001 / 1.001, rel=1e-12)
    # a window of 3 over the same rounds uses only the last 3
    small = ScoreHistory.load(path, 3)
    assert [r["round_id"] for r in small.rounds] == [12, 13, 14]
    assert small.weights()["late"] == pytest.approx((1 / 27) / (1 + 1 / 27), rel=1e-12)


# --- i. validator wiring ------------------------------------------------------

HK = {"a": "5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk", "b": "5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47"}
HOTKEY_TO_UID = {HK["a"]: 1, HK["b"]: 2}


def _run_cli(monkeypatch, plan, history_path, *, rounds, window=10, metagraph=None, sources=None, start_time=None):
    """Drive run_validator_cli with fake chain/session (tests/test_v063_fixes.py pattern)."""
    from glassbox.cli import _build_parser
    from glassbox.validator_node import run_validator_cli

    mapping = dict(metagraph or HOTKEY_TO_UID)

    class _FakeWallet:
        def __init__(self, **kwargs):
            self.hotkey = types.SimpleNamespace(ss58_address="validator-hotkey")

    fake_bt = types.ModuleType("bittensor")
    fake_bt.Wallet = _FakeWallet
    fake_bt.Subtensor = lambda **kwargs: object()
    monkeypatch.setitem(sys.modules, "bittensor", fake_bt)
    monkeypatch.setattr("glassbox.validator_node.require_bittensor", lambda: None)
    monkeypatch.setattr(
        "glassbox.validator_node.connect_metagraph",
        lambda network, netuid, fetch=None: (object(), object(), dict(mapping)),
    )
    steps = iter(plan)

    class _FakeSession:
        url = "http://127.0.0.1:0"

        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def update_registered_hotkeys(self, **kwargs):
            pass

        def serve_round(self, **kwargs):
            step = next(steps)
            if isinstance(step, Exception):
                raise step
            scores = {HK[k]: v for k, v in step.items()}
            return {
                "round_id": kwargs["round_id"],
                "scores": scores,
                "sources": {hk: (sources or {}).get(hk, f"contract {hk[:6]} {{}}") for hk in scores},
                "weights": normalise_scores(scores),
                "audit_bundle": {"ok": True, "reveals": []},
                "sequence_seed": kwargs.get("sequence_seed"),
                "generator_seed": None,
            }

    monkeypatch.setattr("glassbox.validator_node.ValidatorSession", _FakeSession)

    def _bundles(args, *, rounds):
        n = 0
        while rounds == 0 or n < rounds:
            n += 1
            yield (
                types.SimpleNamespace(generator_seed=None, sequence_seed="0xabc"),
                {"task_id": "FakeTask", "type": "creation", "creation_bytecode": "0x6000"},
                "FakeTask",
                {"task_id": "FakeTask"},
            )

    monkeypatch.setattr("glassbox.validator_node.live_round_bundles", _bundles)
    if start_time is not None:
        # round_id = int(time.time()) for the first round: give each simulated
        # validator (re)start its own clock so round ids never collide.
        import time as _time

        monkeypatch.setattr(
            "glassbox.validator_node.time",
            types.SimpleNamespace(time=lambda: float(start_time), sleep=_time.sleep),
        )
    captured: list[dict[int, float]] = []

    def _fake_submit(subtensor, netuid, weights_by_uid, wallet, network, dry_run):
        if weights_by_uid:
            captured.append(dict(weights_by_uid))

    monkeypatch.setattr("glassbox.validator_node.submit_weights", _fake_submit)
    argv = [
        "validator", "serve", "--netuid", "768", "--rounds", str(rounds), "--dry-run",
        "--round-interval", "0", "--score-window", str(window),
    ]
    if history_path is not None:
        argv += ["--score-history", str(history_path)]
    args = _build_parser().parse_args(argv)
    assert run_validator_cli(args, metagraph_fetch=lambda: dict(mapping)) == 0
    return captured


def test_validator_loop_submits_rolling_weights_and_persists_history(tmp_path, monkeypatch):
    hist = tmp_path / "score_history.json"
    plan = [{"a": S} for _ in range(9)] + [{"a": S, "b": S}]
    captured = _run_cli(monkeypatch, plan, hist, rounds=10, start_time=1_000_000)
    assert len(captured) == 10
    assert all(c == {1: 1.0} for c in captured[:9])
    # last round alone would give 50/50; the rolling window gives 1/1.001 vs 0.001/1.001
    assert captured[-1][1] == pytest.approx(1 / 1.001, rel=1e-12)
    assert captured[-1][2] == pytest.approx(0.001 / 1.001, rel=1e-12)
    data = json.loads(hist.read_text())
    assert len(data["rounds"]) == 10
    assert sorted(os.listdir(tmp_path)) == ["score_history.json"]

    # restart: the reloaded history continues where it stopped
    expected = ScoreHistory.load(hist, 10)
    expected.record_round(2_000_000, {HK["a"]: S, HK["b"]: S})
    captured2 = _run_cli(monkeypatch, [{"a": S, "b": S}], hist, rounds=1, start_time=2_000_000)
    assert captured2[0][2] == pytest.approx(0.008 / 1.008, rel=1e-12)
    want = expected.weights()
    assert captured2[0][1] == pytest.approx(want[HK["a"]], rel=1e-12)
    assert captured2[0][2] == pytest.approx(want[HK["b"]], rel=1e-12)


def test_validator_loop_drops_deregistered_hotkeys(tmp_path, monkeypatch):
    hist = tmp_path / "h.json"
    _run_cli(monkeypatch, [{"a": S, "b": 0.8}] * 3, hist, rounds=3, start_time=1_000_000)
    captured = _run_cli(monkeypatch, [{"a": S}], hist, rounds=1, metagraph={HK["a"]: 1}, start_time=2_000_000)
    assert captured[-1] == {1: 1.0}
    rounds = json.loads(hist.read_text())["rounds"]
    assert len(rounds) == 4 and all(HK["a"] in r["hotkeys"] for r in rounds)
    assert sum(HK["b"] in r["hotkeys"] for r in rounds) == 3


def test_validator_loop_without_history_path_keeps_history_in_memory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GLASSBOX_SCORE_HISTORY", raising=False)
    captured = _run_cli(monkeypatch, [{"a": S}, {"a": S, "b": S}], None, rounds=2)
    assert captured[0] == {1: 1.0}
    assert captured[1][2] == pytest.approx(0.125 / 1.125, rel=1e-12)
    assert os.listdir(tmp_path) == []


def test_cli_flags_and_env_defaults(monkeypatch):
    from glassbox.cli import _build_parser

    monkeypatch.delenv("GLASSBOX_SCORE_WINDOW", raising=False)
    monkeypatch.delenv("GLASSBOX_SCORE_HISTORY", raising=False)
    args = _build_parser().parse_args(["validator", "serve"])
    assert args.score_window == 10 and args.score_history is None
    monkeypatch.setenv("GLASSBOX_SCORE_WINDOW", "7")
    monkeypatch.setenv("GLASSBOX_SCORE_HISTORY", "/data/x.json")
    args = _build_parser().parse_args(["validator", "serve"])
    assert args.score_window == 7 and args.score_history == "/data/x.json"
    args = _build_parser().parse_args(["validator", "run", "--score-window", "3", "--score-history", "h.json"])
    assert args.score_window == 3 and args.score_history == "h.json"


def test_railway_entrypoint_passes_score_history_and_window():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "scripts", "railway_validator_entrypoint.sh")) as fh:
        script = fh.read()
    assert '"${GLASSBOX_SCORE_HISTORY:-/data/score_history.json}"' in script
    assert '"${GLASSBOX_SCORE_WINDOW:-10}"' in script
    assert '--score-history "$SCORE_HISTORY"' in script
    assert '--score-window "$SCORE_WINDOW"' in script


def test_run_validator_round_empty_round_is_not_recorded():
    """Real HTTP session: no reveals -> no positive score -> nothing recorded, no weights."""
    from glassbox.auth import generate_keypair
    from glassbox.protocol import make_creation_task
    from glassbox.validator_node import run_validator_round
    from validator.grading import load_or_export_original

    original = load_or_export_original()
    history = ScoreHistory(10)
    result = run_validator_round(
        validator_hotkey=generate_keypair().ss58_address,
        registered_hotkeys={generate_keypair().ss58_address},
        original=original,
        task_id="MysteryToken",
        task_public=make_creation_task("MysteryToken", original.creation_bytecode),
        round_id=77,
        commit_window=0.1,
        reveal_window=0.1,
        score_history=history,
    )
    assert result["scores"] == {} and result["sources"] == {} and result["weights"] == {}
    assert result["round_recorded"] is False
    assert result["rolling_weights"] == {} and result["score_window"] == 10
    assert history.rounds == []


# --- j. published grades unchanged ------------------------------------------

def test_all_64_published_grades_still_reproduce():
    _published_grades_check()


def test_published_rounds_as_single_round_history_match_published_weights():
    for label, reveals in _published_rounds():
        scores = {r["hotkey"]: r["score"] for r in reveals}
        sources = {r["hotkey"]: r["source"] for r in reveals}
        h = ScoreHistory(10)
        h.record_round(label, scores, sources)
        expected = normalise_scores(scores, sources=sources)
        got = h.weights()
        assert set(k for k, v in expected.items() if v > 0) == set(k for k, v in got.items() if v > 0), label
        for key, value in expected.items():
            assert got.get(key, 0.0) == pytest.approx(value, rel=1e-12, abs=1e-15), label
