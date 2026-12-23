from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from glassbox.web.server import DEMO_LABEL, DemoServer
from validator.grading import PROJECT_ROOT

FIXTURES = PROJECT_ROOT / "contracts" / "fixtures"


@pytest.fixture(scope="module")
def demo():
    server = DemoServer(host="127.0.0.1", port=0).start_background()
    try:
        yield server
    finally:
        server.stop()


def _request(url, *, method="GET", payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, body, resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8"), exc.headers


def _json(url, *, method="GET", payload=None):
    code, body, _ = _request(url, method=method, payload=payload)
    return code, json.loads(body)


# --------------------------------------------------------------------------
# Static UI + challenge endpoint
# --------------------------------------------------------------------------


def test_root_serves_dashboard(demo):
    code, body, headers = _request(demo.url + "/")
    assert code == 200
    assert "text/html" in headers.get("Content-Type", "")
    assert "GlassBox" in body
    assert "Self-deployed demonstration contract" in body
    assert "Run Live Commit-Reveal Round" in body
    assert "Grade in Isolated Anvil" in body


def test_static_assets_served(demo):
    for path, marker in [("/static/style.css", "--bg"), ("/static/app.js", "fetchJSON")]:
        code, body, _ = _request(demo.url + path)
        assert code == 200
        assert marker in body


def test_challenge_endpoint(demo):
    code, data = _json(demo.url + "/api/challenge")
    assert code == 200
    assert data["task_id"] == "MysteryToken"
    assert data["label"] == DEMO_LABEL == "Self-deployed demonstration contract"
    assert "self-deployed" in data["disclosure"].lower()
    assert "not a formal mathematical proof" in data["disclaimer"]

    # Opaque bytecode is present in both task modes.
    assert data["creation_bytecode"].startswith("0x")
    assert len(data["creation_bytecode"]) > 200
    assert data["runtime_bytecode"].startswith("0x")
    assert len(data["runtime_bytecode"]) > 200
    assert data["runtime_storage"]
    assert all(slot.startswith("0x") and len(slot) == 66 for slot in data["runtime_storage"])

    # Selectors: 4-byte hex, with names available for the presenter toggle.
    selectors = data["selectors"]
    assert len(selectors) >= 6
    for row in selectors:
        assert row["selector"].startswith("0x")
        assert len(row["selector"]) == 10
        int(row["selector"], 16)
        assert row["name"]
        assert "(" in row["signature"]

    # Scoring constants surfaced to the UI.
    assert data["scoring"]["behaviour_weight"] == 0.8
    assert data["scoring"]["abi_weight"] == 0.1
    assert data["scoring"]["readability_weight"] == 0.1
    assert data["scoring"]["backdoor_cap"] == 0.4


def test_fixture_endpoints(demo):
    code, data = _json(demo.url + "/api/fixtures")
    assert code == 200
    assert "HonestRebuild" in data["fixtures"]

    code, data = _json(demo.url + "/api/fixture?name=HonestRebuild")
    assert code == 200
    assert "contract HonestRebuild" in data["source"]

    code, _ = _json(demo.url + "/api/fixture?name=../../etc/passwd")
    assert code == 404


# --------------------------------------------------------------------------
# Live multi-miner round endpoint
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def round_result(demo):
    code, data = _json(demo.url + "/api/round", method="POST", payload={"mode": "creation"})
    assert code == 200, data
    return data


def test_round_returns_all_six_miners(round_result):
    assert round_result["label"] == "Self-deployed demonstration contract"
    assert "not a formal mathematical proof" in round_result["disclaimer"]
    assert round_result["mode"] == "creation"
    miners = {m["miner"]: m for m in round_result["miners"]}
    assert set(miners) == {
        "HonestRebuild",
        "SubtleBugRebuild",
        "MissingBackdoorRebuild",
        "ProxyCheater",
        "CopycatCheater",
        "LateRevealer",
    }
    for miner in miners.values():
        assert miner["commit_hash"]
        assert len(miner["commit_hash"]) == 64
        assert miner["commit_status"] == "accepted"
        assert miner["source"].strip()
        assert miner["reasoning"]
        assert "weight" in miner and "score_cube" in miner


def test_round_expected_outcomes(round_result):
    miners = {m["miner"]: m for m in round_result["miners"]}

    honest = miners["HonestRebuild"]
    assert honest["reveal_status"] == "accepted"
    assert honest["score"] == pytest.approx(1.0)
    assert honest["weight"] == max(m["weight"] for m in miners.values())
    assert honest["weight"] == pytest.approx(1.0, abs=0.2)
    assert honest["grade"]["gates_passed"]
    assert honest["grade"]["replay"]["backdoor_ok"]

    proxy = miners["ProxyCheater"]
    assert proxy["score"] == 0.0
    assert proxy["weight"] == 0.0
    assert proxy["grade"]["gates"]["anti_cheat"] is False
    assert any("delegatecall" in v for v in proxy["grade"]["violations"])

    missing = miners["MissingBackdoorRebuild"]
    assert missing["reveal_status"] == "accepted"
    assert missing["score"] <= 0.40
    assert missing["score"] == pytest.approx(0.40)
    assert missing["backdoor_cap_applied"] is True
    assert missing["grade"]["backdoor_cap_applied"] is True

    copycat = miners["CopycatCheater"]
    assert copycat["commit_status"] == "accepted"
    assert copycat["reveal_status"].startswith("rejected")
    assert "commitment mismatch" in copycat["reveal_status"]
    assert copycat["score"] == 0.0
    assert copycat["weight"] == 0.0
    assert copycat["grade"] is None

    late = miners["LateRevealer"]
    assert late["commit_status"] == "accepted"
    assert late["reveal_status"].startswith("rejected")
    assert "deadline" in late["reveal_status"]
    assert late["score"] == 0.0
    assert late["weight"] == 0.0
    assert late["grade"] is None

    total_weight = sum(m["weight"] for m in miners.values())
    assert total_weight == pytest.approx(1.0)


def test_round_rejects_unknown_mode(demo):
    code, data = _json(demo.url + "/api/round", method="POST", payload={"mode": "bogus"})
    assert code == 400
    assert data["ok"] is False


# --------------------------------------------------------------------------
# Custom Solidity grader endpoint
# --------------------------------------------------------------------------


def test_custom_grade_honest_source_high(demo):
    source = (FIXTURES / "HonestRebuild.sol").read_text(encoding="utf-8")
    code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": source})
    assert code == 200
    assert data["ok"] is True
    assert data["score"] >= 0.95
    assert data["score"] == pytest.approx(1.0)
    assert data["behaviour"] == pytest.approx(1.0)
    assert data["gates_passed"] is True
    assert data["backdoor_ok"] is True
    assert data["reasoning"]
    assert data["failed_checks"] == []
    assert data["replay"]["original_code_on_candidate"] == "0x"


def test_custom_grade_assembly_rejected(demo):
    source = (FIXTURES / "AssemblyCheater.sol").read_text(encoding="utf-8")
    code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": source})
    assert code == 200
    assert data["score"] == 0.0
    assert data["gates_passed"] is False
    assert data["gates"]["anti_cheat"] is False
    assert "inline assembly" in data["violations"]
    assert data["replay"] is None
    assert any("anti-cheat" in line.lower() for line in data["reasoning"])


def test_custom_grade_compile_error_handled(demo):
    source = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\ncontract Broken { this is not solidity }\n"
    code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": source})
    assert code == 200
    assert data["ok"] is True
    assert data["score"] == 0.0
    assert data["gates"]["compiles"] is False
    assert data["compile"]["ok"] is False
    assert data["compile"]["error"]
    assert data["replay"] is None
    assert any("compile" in line.lower() for line in data["reasoning"])


def test_custom_grade_oversized_rejected(demo):
    source = "// " + "x" * (260 * 1024)
    code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": source})
    assert code == 413
    assert data["ok"] is False
    assert "maximum size" in data["error"]


def test_custom_grade_empty_and_invalid_json(demo):
    code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": "   "})
    assert code == 400
    assert data["ok"] is False

    req = urllib.request.Request(
        demo.url + "/api/grade",
        data=b"not json",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=30)
        raise AssertionError("expected HTTP 400")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400
        body = json.loads(exc.read().decode("utf-8"))
        assert body["ok"] is False


def test_concurrent_heavy_run_guarded(demo):
    source = (FIXTURES / "HonestRebuild.sol").read_text(encoding="utf-8")
    lock = demo._httpd.run_lock
    assert lock.acquire(blocking=False)
    try:
        code, data = _json(demo.url + "/api/grade", method="POST", payload={"source": source})
        assert code == 409
        assert data["ok"] is False
        assert "in progress" in data["error"]
    finally:
        lock.release()


def test_round_surfaces_published_seed_and_audit_bundle(round_result):
    from validator.sequence_generator import DEFAULT_SEQUENCE_SEED

    assert round_result["sequence_seed"]
    # The web demo keeps the canonical MysteryToken sequence seed by default.
    assert round_result["sequence_seed"] == DEFAULT_SEQUENCE_SEED
    assert "audit bundle" in round_result["reproducibility"].lower()
    bundle = round_result["audit_bundle"]
    assert bundle["ok"] is True
    audit = bundle["audit"]
    assert "contract MysteryToken" in audit["source"]
    assert audit["abi"]
    assert audit["creation_bytecode"].startswith("0x")
    assert audit["sequence_seed"] == round_result["sequence_seed"]
    assert audit["scenario"]
    assert len(bundle["reveals"]) == 4
    for reveal in bundle["reveals"]:
        assert reveal["source"].strip()
        assert reveal["score"] is not None
    # Reproduce the exact sequence from the published ABI + sequence seed.
    from validator.sequence_generator import generate_sequence

    assert (
        generate_sequence(audit["abi"], audit["sequence_seed"], audit["metadata"])
        == audit["scenario"]
    )


def test_web_demo_round_accepts_explicit_sequence_seed(demo):
    import hashlib

    from validator.sequence_generator import DEFAULT_SEQUENCE_SEED

    seed = "0x" + hashlib.sha256(b"web-demo-explicit-sequence").hexdigest()
    assert seed != DEFAULT_SEQUENCE_SEED
    code, data = _json(
        demo.url + "/api/round", method="POST", payload={"mode": "creation", "sequence_seed": seed}
    )
    assert code == 200, data
    assert data["sequence_seed"] == seed
    assert data["audit_bundle"]["audit"]["sequence_seed"] == seed
    # The honest rebuild still scores full marks under the varied sequence.
    honest = next(m for m in data["miners"] if m["miner"] == "HonestRebuild")
    assert honest["score"] >= 0.95

    # Malformed seeds are rejected without running a round.
    code, err = _json(
        demo.url + "/api/round", method="POST", payload={"mode": "creation", "sequence_seed": 42}
    )
    assert code == 400
    assert err["ok"] is False


def test_challenge_and_dashboard_describe_post_reveal_audit_bundle(demo):
    code, data = _json(demo.url + "/api/challenge")
    assert code == 200
    assert "audit bundle" in data["reproducibility"].lower()
    code, body, _ = _request(demo.url + "/")
    assert code == 200
    assert "Published Audit Bundle" in body
    assert "sequence seed" in body.lower()
