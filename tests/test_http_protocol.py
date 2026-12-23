from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from glassbox.auth import DEFAULT_CRYPTO_TYPE, generate_keypair
from glassbox.protocol import (
    RoundManager,
    http_get_json,
    make_creation_task,
    signed_post_json,
)
from glassbox.server import RoundServer
from validator.commit_reveal import compute_commit

ROUND_ID = 7
SOURCE = 'pragma solidity ^0.8.20; contract C { uint256 public x = 1; }'
SALT = "0x" + "ab" * 32


@pytest.fixture
def harness():
    now = [1000.0]
    validator = generate_keypair()
    miners = {name: generate_keypair() for name in ["alice", "bob", "carol", "mallory"]}
    registered = {miners[n].ss58_address for n in ["alice", "bob", "carol"]}
    manager = RoundManager(
        validator.ss58_address,
        registered,
        sender_crypto_types={hk: DEFAULT_CRYPTO_TYPE for hk in registered},
        clock=lambda: now[0],
    )
    manager.start_round(
        round_id=ROUND_ID,
        task_id="TestTask",
        task=make_creation_task("TestTask", "0x60006000"),
        commit_window=10.0,
        reveal_window=10.0,
    )
    with RoundServer(manager) as server:
        yield {
            "now": now,
            "manager": manager,
            "server": server,
            "validator": validator,
            "miners": miners,
            "registered": registered,
        }


def _commit(harness, who, *, commit=None, round_id=ROUND_ID):
    keypair = harness["miners"][who]
    if commit is None:
        commit = compute_commit(keypair.ss58_address, round_id, SALT, SOURCE)
    return signed_post_json(
        harness["server"].url,
        "/commit",
        {"hotkey": keypair.ss58_address, "round_id": round_id, "commit": commit},
        keypair,
        harness["validator"].ss58_address,
    )


def _reveal(harness, who, *, salt=SALT, source=SOURCE, round_id=ROUND_ID, keypair=None):
    signer = keypair or harness["miners"][who]
    return signed_post_json(
        harness["server"].url,
        "/reveal",
        {
            "hotkey": signer.ss58_address,
            "round_id": round_id,
            "salt": salt,
            "source": source,
        },
        signer,
        harness["validator"].ss58_address,
    )


def _raw_post_bytes(url, path, body: bytes, headers: dict | None = None):
    request = urllib.request.Request(
        url + path,
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def _raw_post(url, path, payload: dict, headers: dict | None = None):
    body = json.dumps(payload).encode("utf-8")
    return _raw_post_bytes(url, path, body, headers)


def test_get_round_exposes_task_bytecode_and_deadlines_only(harness):
    status, payload = http_get_json(harness["server"].url, "/round")
    assert status == 200
    assert payload["round_id"] == ROUND_ID
    assert payload["task_id"] == "TestTask"
    assert payload["task"]["creation_bytecode"] == "0x60006000"
    assert payload["task"]["type"] == "creation"
    assert payload["commit_deadline"] == pytest.approx(1010.0)
    assert payload["reveal_deadline"] == pytest.approx(1020.0)
    assert payload["validator_hotkey"] == harness["validator"].ss58_address
    text = json.dumps(payload)
    assert "source" not in payload["task"]
    assert "abi" not in payload["task"]
    assert SOURCE not in text


def test_signed_commit_and_reveal_happy_path(harness):
    status, resp = _commit(harness, "alice")
    assert status == 200 and resp["ok"]
    # Reveal before commit deadline is rejected (commit phase still open).
    status, resp = _reveal(harness, "alice")
    assert status == 409
    assert "reveal phase not open" in resp["error"]
    harness["now"][0] = 1011.0
    status, resp = _reveal(harness, "alice")
    assert status == 200 and resp["ok"]
    accepted = harness["manager"].accepted_reveals()
    assert accepted[harness["miners"]["alice"].ss58_address]["source"] == SOURCE


def test_copied_commit_rejected_at_reveal(harness):
    alice = harness["miners"]["alice"]
    bob = harness["miners"]["bob"]
    copied = compute_commit(alice.ss58_address, ROUND_ID, SALT, SOURCE)
    status, _ = _commit(harness, "alice", commit=copied)
    assert status == 200
    # Bob submits Alice's commit hash under his own hotkey: accepted at commit.
    status, _ = _commit(harness, "bob", commit=copied)
    assert status == 200
    harness["now"][0] = 1011.0
    # Alice reveals fine; Bob's reveal of Alice's salt/source fails verification.
    status, _ = _reveal(harness, "alice")
    assert status == 200
    status, resp = _reveal(harness, "bob")
    assert status == 400
    assert "commitment mismatch" in resp["error"]
    assert bob.ss58_address not in harness["manager"].accepted_reveals()


def test_wrong_round_id_rejected_for_commit_and_reveal(harness):
    status, resp = _commit(harness, "alice", round_id=ROUND_ID + 1)
    assert status == 400 and "wrong round_id" in resp["error"]
    status, _ = _commit(harness, "alice")
    assert status == 200
    harness["now"][0] = 1011.0
    status, resp = _reveal(harness, "alice", round_id=ROUND_ID + 1)
    assert status == 400 and "wrong round_id" in resp["error"]


def test_reveal_without_prior_commit_rejected(harness):
    harness["now"][0] = 1011.0
    status, resp = _reveal(harness, "alice")
    assert status == 409
    assert "no prior commit" in resp["error"]


def test_late_commit_rejected(harness):
    harness["now"][0] = 1010.5
    status, resp = _commit(harness, "alice")
    assert status == 409
    assert "commit deadline passed" in resp["error"]
    assert harness["manager"].round.commits == {}


def test_late_reveal_rejected(harness):
    status, _ = _commit(harness, "alice")
    assert status == 200
    harness["now"][0] = 1020.5
    status, resp = _reveal(harness, "alice")
    assert status == 409
    assert "reveal deadline passed" in resp["error"]
    assert harness["manager"].accepted_reveals() == {}


def test_duplicate_commit_rejected_first_wins(harness):
    first = compute_commit(harness["miners"]["alice"].ss58_address, ROUND_ID, SALT, SOURCE)
    status, _ = _commit(harness, "alice", commit=first)
    assert status == 200
    second = "0x" + "11" * 32
    status, resp = _commit(harness, "alice", commit=second)
    assert status == 409
    assert "duplicate commit" in resp["error"]
    assert harness["manager"].round.commits[harness["miners"]["alice"].ss58_address] == first


def test_unauthenticated_request_rejected(harness):
    alice = harness["miners"]["alice"]
    payload = {
        "hotkey": alice.ss58_address,
        "round_id": ROUND_ID,
        "commit": compute_commit(alice.ss58_address, ROUND_ID, SALT, SOURCE),
    }
    status, resp = _raw_post(harness["server"].url, "/commit", payload)
    assert status == 401
    assert "auth" in resp["error"]


def test_forged_claimed_hotkey_rejected(harness):
    alice = harness["miners"]["alice"]
    bob = harness["miners"]["bob"]
    payload = {
        "hotkey": bob.ss58_address,
        "round_id": ROUND_ID,
        "commit": compute_commit(bob.ss58_address, ROUND_ID, SALT, SOURCE),
    }
    status, resp = signed_post_json(
        harness["server"].url,
        "/commit",
        payload,
        alice,
        harness["validator"].ss58_address,
    )
    assert status == 403
    assert "does not match signing hotkey" in resp["error"]


def test_unregistered_hotkey_rejected(harness):
    mallory = harness["miners"]["mallory"]
    payload = {
        "hotkey": mallory.ss58_address,
        "round_id": ROUND_ID,
        "commit": compute_commit(mallory.ss58_address, ROUND_ID, SALT, SOURCE),
    }
    status, resp = signed_post_json(
        harness["server"].url,
        "/commit",
        payload,
        mallory,
        harness["validator"].ss58_address,
    )
    assert status == 403
    assert "unregistered" in resp["error"]


def test_tampered_body_and_replayed_nonce_rejected(harness):
    from glassbox.auth import sign_request

    alice = harness["miners"]["alice"]
    body = json.dumps(
        {
            "hotkey": alice.ss58_address,
            "round_id": ROUND_ID,
            "commit": compute_commit(alice.ss58_address, ROUND_ID, SALT, SOURCE),
        }
    ).encode()
    headers = sign_request(
        alice, "POST", "/commit", body, receiver_ss58=harness["validator"].ss58_address
    )
    tampered = body + b" "
    status, resp = _raw_post_bytes(harness["server"].url, "/commit", tampered, headers)
    assert status == 401
    # The failed tampered request did not consume the nonce: the original
    # signed body still verifies once.
    status, _ = _raw_post_bytes(harness["server"].url, "/commit", body, headers)
    assert status == 200
    # Same nonce replayed (for a different miner/body to avoid duplicate-commit)
    # is rejected by the nonce store.
    bob = harness["miners"]["bob"]
    bob_body = json.dumps(
        {
            "hotkey": bob.ss58_address,
            "round_id": ROUND_ID,
            "commit": compute_commit(bob.ss58_address, ROUND_ID, SALT, SOURCE),
        }
    ).encode()
    bob_headers = sign_request(
        bob, "POST", "/commit", bob_body, receiver_ss58=harness["validator"].ss58_address
    )
    status, _ = _raw_post_bytes(harness["server"].url, "/commit", bob_body, bob_headers)
    assert status == 200
    status, _ = _raw_post_bytes(harness["server"].url, "/commit", bob_body, bob_headers)
    assert status == 401


def test_oversized_source_rejected(harness):
    manager = harness["manager"]
    manager.max_source_bytes = 64
    big_source = SOURCE + " " * 200
    alice = harness["miners"]["alice"]
    commit = compute_commit(alice.ss58_address, ROUND_ID, SALT, big_source)
    status, _ = _commit(harness, "alice", commit=commit)
    assert status == 200
    harness["now"][0] = 1011.0
    status, resp = _reveal(harness, "alice", source=big_source)
    assert status == 413
    assert "maximum size" in resp["error"]


def test_no_active_round_returns_404(harness):
    harness["manager"].round = None
    status, _ = http_get_json(harness["server"].url, "/round")
    assert status == 404


def test_cli_live_commit_window_default_is_360_and_sim_stays_short():
    from glassbox.cli import _build_parser

    parser = _build_parser()
    live = parser.parse_args(["validator", "serve"])
    assert live.commit_window == 360.0
    assert live.reveal_window == 60.0
    # v0.6.0: live rounds default to freshly generated private contracts, never
    # the public MysteryToken demo fixture.
    assert live.task == "generated"
    sim = parser.parse_args(["sim"])
    assert sim.commit_window == 0.5
    assert sim.reveal_window == 0.7
    # Short live windows remain configurable via CLI flags for local tests.
    short = parser.parse_args(["validator", "run", "--commit-window", "2", "--reveal-window", "3"])
    assert short.commit_window == 2.0 and short.reveal_window == 3.0
    gen = parser.parse_args(
        ["validator", "serve", "--task", "generated", "--seed-file", "/tmp/seed", "--audit-out", "/tmp/audit.json"]
    )
    assert gen.task == "generated"
    assert gen.seed_file == "/tmp/seed"
    assert gen.audit_out == "/tmp/audit.json"
