from __future__ import annotations

import hashlib

from validator.commit_reveal import commit_preimage, compute_commit, verify_commit

HOTKEY = "5FHneW46x6Q9Lw4pB4xN9c8x2G6y7Q2mQ9jX8kQxYz1a"
ROUND = 42
SALT = "0x" + "ab" * 16
SOURCE = 'pragma solidity ^0.8.20; contract C { uint256 x = 1; }'


def test_commit_is_sha256_of_domain_separated_length_prefixed_preimage():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    assert len(commit) == 64
    assert commit == hashlib.sha256(commit_preimage(HOTKEY, ROUND, SALT, SOURCE)).hexdigest()
    assert commit_preimage(HOTKEY, ROUND, SALT, SOURCE).startswith(b"glassbox-commit-v1")


def test_correct_reveal_accepted():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    assert verify_commit(commit, HOTKEY, ROUND, SALT, SOURCE)
    assert verify_commit("0x" + commit, HOTKEY, ROUND, SALT, SOURCE)


def test_copied_commit_under_different_hotkey_rejected():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    other_hotkey = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
    assert not verify_commit(commit, other_hotkey, ROUND, SALT, SOURCE)


def test_wrong_round_rejected():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    assert not verify_commit(commit, HOTKEY, ROUND + 1, SALT, SOURCE)


def test_wrong_salt_rejected():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    assert not verify_commit(commit, HOTKEY, ROUND, "0x" + "cd" * 16, SOURCE)


def test_altered_source_rejected():
    commit = compute_commit(HOTKEY, ROUND, SALT, SOURCE)
    assert not verify_commit(commit, HOTKEY, ROUND, SALT, SOURCE + " ")


def test_length_prefix_prevents_field_boundary_ambiguity():
    a = compute_commit("ab", "c", "d", "e")
    b = compute_commit("a", "bc", "d", "e")
    assert a != b
    # Bytes vs str for salt/source are equivalent.
    assert compute_commit(HOTKEY, ROUND, SALT.encode(), SOURCE.encode()) == compute_commit(
        HOTKEY, ROUND, SALT, SOURCE
    )


def test_malformed_commit_rejected():
    assert not verify_commit("not-a-hash", HOTKEY, ROUND, SALT, SOURCE)
    assert not verify_commit("00" * 31, HOTKEY, ROUND, SALT, SOURCE)
