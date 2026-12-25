"""v0.8.1: a rejected weight commit must not stop the validator."""

from __future__ import annotations

import inspect

import pytest

from glassbox import validator_node


def test_a_rejected_commit_is_logged_and_survived(monkeypatch, capsys):
    def reject(*args, **kwargs):
        raise RuntimeError("CommittingWeightsTooFast")

    monkeypatch.setattr(validator_node, "submit_weights", reject)
    assert validator_node.try_submit_weights(None, 768, {4: 1.0}, None, "test", False) is None
    out = capsys.readouterr().out
    assert "weight submission failed" in out and "CommittingWeightsTooFast" in out


def test_a_successful_submission_is_passed_through(monkeypatch):
    seen = []
    monkeypatch.setattr(validator_node, "submit_weights", lambda *a, **k: seen.append(a) or "ok")
    assert validator_node.try_submit_weights(None, 768, {4: 1.0}, None, "test", False) == "ok"
    assert seen == [(None, 768, {4: 1.0}, None, "test", False)]


def test_ctrl_c_still_stops_the_validator(monkeypatch):
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(validator_node, "submit_weights", interrupt)
    with pytest.raises(KeyboardInterrupt):
        validator_node.try_submit_weights(None, 768, {}, None, "test", False)


def test_the_live_loop_uses_the_safe_version():
    source = inspect.getsource(validator_node.run_validator_cli)
    assert "try_submit_weights(" in source
    assert " submit_weights(" not in source
