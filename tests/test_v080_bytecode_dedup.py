"""v0.8.0: same-answer grouping by COMPILED creation bytecode (solc metadata removed).

Idea and audit: Swift Bot Labs. ``canonicalize_source`` (v0.7.3) only caught
other comments and whitespace; a renamed local variable, another contract
name, ``uint`` for ``uint256`` etc. made a "new" answer. The grader already
compiles every reveal with one fixed solc; solc's CBOR metadata at the end of
the runtime is a hash of the source text, so with that suffix removed the
nine edits in ``tests/fixtures/swiftbot_variants.json`` compile to the same
code. CREATION bytecode is hashed (not deployed) so answers that differ only
in constructor values such as ``totalSupply`` stay apart.

All compiles go through ``validator.compiler.compile_source`` - the grader's
own path (solc 0.8.20, optimizer 200 runs, no via-IR).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time

import pytest

from glassbox.score_history import ScoreHistory, same_source_shares
from glassbox.weights import (
    COMPILED_KEY_PREFIX,
    answer_group_key,
    canonicalize_source,
    compiled_key,
    normalise_scores,
    solc_metadata_suffix,
    source_key,
)
from validator import compiler
from validator.compiler import CompileResult, compile_source

from tests.test_sybil_source_dedup import (
    _published_rounds,
    test_all_published_grades_reproduce as _published_grades_check,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VARIANTS_PATH = os.path.join(ROOT, "tests", "fixtures", "swiftbot_variants.json")
S = 0.985
SUPPLY_LITERAL = "totalSupply = 0x028e2dfcceca43c0700000;"

pytestmark = pytest.mark.skipif(
    not (compiler.shutil.which("forge") or os.path.exists(os.path.expanduser("~/.foundry/bin/forge"))),
    reason="Foundry (forge) is required for real compilation",
)


def _variants() -> list[dict]:
    with open(VARIANTS_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _compile(source: str) -> CompileResult:
    # Same call grade_source makes (file_stem = task id; the name only lands
    # in the metadata, which is stripped).
    result = compile_source(source, file_stem="GeneratedTask")
    assert result.ok, result.error
    return result


@pytest.fixture(scope="module")
def variant_compiles():
    return [(v, _compile(v["source"])) for v in _variants()]


@pytest.fixture(scope="module")
def supply_compiles():
    """Four answers that differ ONLY in the constructor totalSupply literal."""
    base = _variants()[0]["source"]
    assert base.count(SUPPLY_LITERAL) == 1
    out = []
    for i in range(4):
        src = base.replace(SUPPLY_LITERAL, f"totalSupply = 0x028e2dfcceca43c070000{i + 1};")
        out.append((src, _compile(src)))
    return out


# --- settings sanity --------------------------------------------------------

def test_grader_compile_settings_are_the_audited_ones(variant_compiles):
    _, comp = variant_compiles[0]
    assert comp.settings["solc_version"] == "0.8.20"
    assert comp.settings["optimizer"] is True and comp.settings["optimizer_runs"] == 200
    assert comp.settings["via_ir"] is False


# --- a. all ten variants give one compiled key ------------------------------

def test_fixture_is_the_ten_swiftbot_variants():
    variants = _variants()
    assert len(variants) == 10
    assert variants[0]["change"] == "as sent"
    assert any("renamed" in v["change"] and "variable" in v["change"] for v in variants)


def test_all_ten_variants_have_the_same_compiled_key(variant_compiles):
    keys = {v["change"]: compiled_key(c.creation_bytecode, c.deployed_bytecode) for v, c in variant_compiles}
    assert all(k is not None and k.startswith(COMPILED_KEY_PREFIX) for k in keys.values())
    assert len(set(keys.values())) == 1, keys
    # the raw creation bytecode differs (the metadata hash differs per source) ...
    assert len({c.creation_bytecode for _, c in variant_compiles}) > 1
    # ... and every compile carried a solc metadata suffix that was removed
    assert all(solc_metadata_suffix(c.deployed_bytecode) for _, c in variant_compiles)


def test_canonical_source_does_not_dedupe_all_variants(variant_compiles):
    canon = {canonicalize_source(v["source"]) for v, _ in variant_compiles}
    assert len(canon) == 9  # only "other comments and spaces" collapses into "as sent"
    assert len({source_key(v["source"]) for v, _ in variant_compiles}) == 9


# --- b. ten variants from ten hotkeys vs four honest miners -----------------

def test_ten_variant_hotkeys_share_one_payment(variant_compiles, supply_compiles):
    scores, sources, keys = {}, {}, {}
    for i, (v, comp) in enumerate(variant_compiles):
        hk = f"op{i}"
        scores[hk], sources[hk] = S, v["source"]
        keys[hk] = answer_group_key(v["source"], comp)
    for i, (src, comp) in enumerate(supply_compiles):
        hk = f"honest{i}"
        scores[hk], sources[hk] = S, src
        keys[hk] = answer_group_key(src, comp)
    assert len({keys[f"honest{i}"] for i in range(4)} | {keys["op0"]}) == 5

    weights = normalise_scores(scores, sources=sources, keys=keys)
    group = sum(w for hk, w in weights.items() if hk.startswith("op"))
    assert group == pytest.approx(0.20, abs=1e-12)
    for i in range(4):
        assert weights[f"honest{i}"] == pytest.approx(0.20, abs=1e-12)
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-12)

    # v0.7.3 grouping by canonical source: the operator still takes ~69%
    by_source = normalise_scores(scores, sources=sources)
    old_group = sum(w for hk, w in by_source.items() if hk.startswith("op"))
    assert 0.68 < old_group < 0.70
    # no grouping at all (v0.7.2): ~71%
    plain = normalise_scores(scores)
    assert sum(w for hk, w in plain.items() if hk.startswith("op")) == pytest.approx(10 / 14)

    # the rolling history computes the same shares from the same keys
    h = ScoreHistory(10)
    assert h.record_round(1, scores, sources, keys=keys)
    assert h.weights() == pytest.approx(weights, abs=1e-12)


# --- c. constructor-only differences are NOT grouped ------------------------

def test_total_supply_difference_gives_different_keys(supply_compiles):
    (src_a, a), (src_b, b) = supply_compiles[0], supply_compiles[1]
    key_a = compiled_key(a.creation_bytecode, a.deployed_bytecode)
    key_b = compiled_key(b.creation_bytecode, b.deployed_bytecode)
    assert key_a != key_b

    # Why creation bytecode: the metadata-stripped DEPLOYED code is identical,
    # so a deployed-code key would have merged them.
    def stripped_deployed(c):
        code = bytes.fromhex(c.deployed_bytecode)
        meta = solc_metadata_suffix(c.deployed_bytecode)
        return code[: len(code) - len(meta)]

    assert stripped_deployed(a) == stripped_deployed(b)

    scores = {"right": S, "wrong": S}
    keys = {"right": key_a, "wrong": key_b}
    weights = normalise_scores(scores, sources={"right": src_a, "wrong": src_b}, keys=keys)
    assert weights == {"right": 0.5, "wrong": 0.5}
    assert same_source_shares(scores, keys=keys) == {"right": 1.0, "wrong": 1.0}


# --- d. compiled_key edge cases ---------------------------------------------

def _fake_meta(body: bytes = b"\xa2\x64ipfs\x42\x12\x34\x64solc\x43\x00\x08\x14") -> bytes:
    return body + len(body).to_bytes(2, "big")


def test_compiled_key_without_metadata_hashes_whole_creation_code():
    creation = bytes.fromhex("6080604052600a600055")
    deployed = bytes.fromhex("6000546000")  # no CBOR/solc suffix
    want = COMPILED_KEY_PREFIX + hashlib.sha256(creation).hexdigest()
    assert solc_metadata_suffix(deployed.hex()) == b""
    assert compiled_key(creation.hex(), deployed.hex()) == want
    assert compiled_key("0x" + creation.hex(), "0x" + deployed.hex()) == want
    assert compiled_key(creation.hex(), None) == want
    assert compiled_key(creation.hex(), "") == want


def test_compiled_key_strips_exactly_one_metadata_occurrence():
    meta = _fake_meta()
    runtime = bytes.fromhex("600054") + meta
    init = bytes.fromhex("60806040")
    ctor = (12345).to_bytes(32, "big")
    creation = init + runtime + ctor
    assert solc_metadata_suffix(runtime.hex()) == meta
    assert compiled_key(creation.hex(), runtime.hex()) == (
        COMPILED_KEY_PREFIX + hashlib.sha256(init + bytes.fromhex("600054") + ctor).hexdigest()
    )
    # constructor data keeps keys apart
    other = init + runtime + (54321).to_bytes(32, "big")
    assert compiled_key(other.hex(), runtime.hex()) != compiled_key(creation.hex(), runtime.hex())
    # only the LAST occurrence is removed
    twice = init + runtime + meta
    assert compiled_key(twice.hex(), runtime.hex()) == (
        COMPILED_KEY_PREFIX + hashlib.sha256(init + runtime).hexdigest()
    )


def test_suffix_without_solc_entry_is_not_metadata():
    body = b"\xa1\x64ipfs\x42\x12\x34"
    deployed = bytes.fromhex("6000") + body + len(body).to_bytes(2, "big")
    assert solc_metadata_suffix(deployed.hex()) == b""


def test_missing_creation_bytecode_falls_back_to_canonical_source():
    assert compiled_key("", "6000") is None
    assert compiled_key(None, None) is None
    assert compiled_key("0x", "6000") is None
    src = "contract A { uint x; }"
    failed = CompileResult(ok=False, error="compile gate failed")
    assert answer_group_key(src, failed) == source_key(src)
    assert answer_group_key(src, None) == source_key(src)
    assert answer_group_key(src, CompileResult(ok=True, creation_bytecode="")) == source_key(src)
    assert answer_group_key(None, None) is None

    # keys=None for a hotkey -> its source decides, exactly as before v0.8.0
    scores = {"a": S, "b": S, "c": S}
    sources = {"a": src, "b": "// copy\n" + src, "c": "contract C {}"}
    assert normalise_scores(scores, sources=sources, keys={"a": None, "b": None}) == normalise_scores(
        scores, sources=sources
    )
    assert normalise_scores(scores, sources=sources, keys={"a": None, "b": None})["a"] == pytest.approx(0.25)
    # keys win over sources when present
    w = normalise_scores(scores, sources=sources, keys={"a": "bc:1", "b": "bc:2"})
    assert w == normalise_scores(scores)
    # no sources, no keys -> plain cube normalisation
    assert normalise_scores(scores, sources=None, keys=None) == normalise_scores(scores)


# --- e. rolling history records the key and groups by it --------------------

def test_history_records_key_and_uses_it_for_shares(tmp_path, variant_compiles):
    (va, ca), (vb, cb) = variant_compiles[0], variant_compiles[3]  # as sent / renamed local
    path = tmp_path / "h.json"
    h = ScoreHistory(10, path)
    scores = {"a": S, "b": S, "c": 0.9, "z": 0.0}
    sources = {"a": va["source"], "b": vb["source"], "c": "contract C {}", "z": "contract Z {}"}
    keys = {"a": answer_group_key(va["source"], ca), "b": answer_group_key(vb["source"], cb)}
    assert keys["a"] == keys["b"]
    assert h.record_round(7, scores, sources, keys=keys)
    rec = h.rounds[-1]["hotkeys"]
    assert rec["a"]["key"] == rec["b"]["key"] == keys["a"]
    assert rec["c"]["key"] == source_key("contract C {}")  # no compile -> canonical source
    assert rec["z"]["key"] == source_key("contract Z {}")
    assert rec["a"]["share"] == rec["b"]["share"] == 0.5
    assert rec["c"]["share"] == 1.0 and rec["z"]["share"] == 1.0
    assert h.weights() == pytest.approx(normalise_scores(scores, sources=sources, keys=keys), abs=1e-12)

    # persisted and reloaded with the key
    data = json.loads(path.read_text())
    assert data["rounds"][0]["hotkeys"]["a"]["key"] == keys["a"]
    again = ScoreHistory.load(path, 10)
    assert again.rounds == h.rounds

    # without keys the canonical source would not have grouped a and b
    h2 = ScoreHistory(10)
    h2.record_round(7, scores, sources)
    assert h2.rounds[-1]["hotkeys"]["a"]["share"] == 1.0


def test_old_history_file_without_key_still_loads(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "score_window": 10,
        "rounds": [
            {"round_id": 1, "completed": 1.0,
             "hotkeys": {"a": {"score": S, "share": 0.5}, "b": {"score": S, "share": 0.5}}},
            {"round_id": 2, "completed": 2.0, "hotkeys": {"a": {"score": S, "share": 1.0}}},
        ],
    }))
    logs: list[str] = []
    h = ScoreHistory.load(path, 10, logger=logs.append)
    assert logs == []
    assert len(h) == 2
    assert all("key" not in rec for r in h.rounds for rec in r["hotkeys"].values())
    assert h.averages()["a"]["avg_share"] == pytest.approx(0.75)
    # a new round with keys appends next to the old ones
    h.record_round(3, {"a": S}, keys={"a": "bc:abc"})
    assert h.rounds[-1]["hotkeys"]["a"] == {"score": S, "share": 1.0, "key": "bc:abc"}
    assert len(ScoreHistory.load(path, 10).rounds) == 3


# --- live path: serve_round groups by compiled key --------------------------

def test_live_round_groups_renamed_copy_by_compiled_key():
    from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
    from glassbox.protocol import http_get_json, make_creation_task, signed_post_json
    from glassbox.validator_node import ValidatorSession, apply_score_history
    from validator.commit_reveal import compute_commit
    from validator.grading import PROJECT_ROOT, load_or_export_original

    def fixture(name: str) -> str:
        return (PROJECT_ROOT / "contracts" / "fixtures" / f"{name}.sol").read_text(encoding="utf-8")

    honest = fixture("HonestRebuild")
    renamed = (
        "// second hotkey, renamed contract and parameter\n"
        + honest.replace("contract HonestRebuild", "contract HonestRebuildTwo")
        .replace("recipient", "to_")
    )
    assert canonicalize_source(renamed) != canonicalize_source(honest)
    sources_to_send = {"op0": honest, "op1": renamed, "other": fixture("SubtleBugRebuild")}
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
    round_id = 4343
    try:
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
        salt = "0x" + "cd" * 32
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
    keys, scores, weights = result["group_keys"], result["scores"], result["weights"]
    assert all(k.startswith(COMPILED_KEY_PREFIX) for k in keys.values())
    assert keys[hk["op0"]] == keys[hk["op1"]] != keys[hk["other"]]
    for name in sources_to_send:
        g = result["grades"][hk[name]]
        assert keys[hk[name]] == compiled_key(g.compile.creation_bytecode, g.compile.deployed_bytecode)
    assert scores[hk["op0"]] > 0 and scores[hk["op1"]] > 0 and scores[hk["other"]] > 0
    assert weights == normalise_scores(scores, keys=keys)
    assert weights != normalise_scores(scores, sources=result["sources"])
    # scores themselves are untouched by grouping
    for name in sources_to_send:
        assert scores[hk[name]] == result["grades"][hk[name]].breakdown.total
    # audit bundle: new "group_key" field per reveal
    by_hk = {r["hotkey"]: r for r in result["audit_bundle"]["reveals"]}
    for name in sources_to_send:
        assert by_hk[hk[name]]["group_key"] == keys[hk[name]]
    # rolling history records the same keys and shares
    history = ScoreHistory(10)
    apply_score_history(result, history, registered)
    rec = history.rounds[-1]["hotkeys"]
    assert rec[hk["op0"]]["key"] == keys[hk["op0"]] and rec[hk["op0"]]["share"] == 0.5
    assert rec[hk["op1"]]["share"] == 0.5 and rec[hk["other"]]["share"] == 1.0
    assert result["rolling_weights"] == pytest.approx(weights, abs=1e-12)


# --- f. published grades and weights unchanged ------------------------------

def test_all_published_grades_still_reproduce():
    _published_grades_check()


def test_published_round_weights_unchanged_by_compiled_keys():
    """Re-compile every published reveal with the grader's compiler: no round had two
    hotkeys with the same compiled answer, so no published weight changes."""
    checked = 0
    for label, reveals in _published_rounds():
        scores = {r["hotkey"]: r["score"] for r in reveals}
        sources = {r["hotkey"]: r["source"] for r in reveals}
        keys = {hk: answer_group_key(src, compile_source(src, file_stem="GeneratedTask")) for hk, src in sources.items()}
        checked += len(keys)
        assert normalise_scores(scores, sources=sources, keys=keys) == normalise_scores(scores), label
    grades = [r for _, reveals in _published_rounds() for r in reveals]
    assert len(grades) >= 66
    assert checked == len(grades)
