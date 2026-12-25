"""Rolling multi-round validator weights (v0.8.0).

Before v0.8.0 the weights set on-chain came from the last round only, so a
miner that answered 1 round in 10 earned as much as one that answered all 10
(outside audit finding "only the last round counts"). :class:`ScoreHistory`
keeps the last ``window`` COMPLETED rounds and derives weights from them:

* ``avg_score(hk) = sum(hk's scores in the window) / len(window)`` - a missed
  round counts as 0;
* ``avg_share(hk)`` = mean same-answer share over the rounds ``hk`` answered
  with a positive score (``1/N`` when N positive-score hotkeys had the same
  group key that round, else ``1.0``). The group key is the compiled key
  (creation bytecode without solc metadata, :func:`~glassbox.weights.compiled_key`)
  when the grader compiled the answer, else the
  :func:`~glassbox.weights.canonicalize_source` form; the key used is stored
  per hotkey as ``"key"`` (files written before it was added still load);
* ``raw(hk) = (sum(score * share ** (1/3)) / len(window)) ** 3``, normalised to
  sum 1.0 after dropping hotkeys that are no longer registered.

The share is applied inside each round, before averaging. Multiplying the
cubed average by ``avg_share`` instead would let an operator copy one answer
to many hotkeys in most rounds and lift the average share with worthless
unique answers in the rest. With this rule N hotkeys sending the same answer
every round earn exactly one payment. ``avg_share`` is only informational.

A round is only recorded when at least one hotkey scored above zero; empty
rounds and rounds the validator did not finish are never recorded, so they
cannot push older rounds out of the window. Single-round grading and the
per-round ``normalise_scores`` weights are unchanged.

With a ``path`` the history is persisted as atomic JSON (tmp file +
``os.replace``) after every recorded round; a missing or corrupt file starts
an empty history with a warning.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Iterable, Mapping

from .weights import emission_cube, group_keys, same_answer_groups

SCHEMA_VERSION = 1
DEFAULT_SCORE_WINDOW = 10


def same_source_shares(
    scores: Mapping[str, float],
    sources: Mapping | None = None,
    *,
    keys: Mapping | None = None,
) -> dict[str, float]:
    """Per-hotkey same-answer share for one round.

    Hotkeys with a positive score and the same group key (``keys[hk]`` when
    given, else the canonical form of ``sources[hk]``; the same grouping as
    :func:`~glassbox.weights.normalise_scores`) split one share (``1/N``
    each); every other hotkey gets ``1.0``.
    """
    shares = {str(hk): 1.0 for hk in scores}
    if not sources and not keys:
        return shares
    for members in same_answer_groups(scores, sources=sources, keys=keys):
        for hk in members:
            shares[str(hk)] = 1.0 / len(members)
    return shares


def _parse_hotkey_record(value) -> dict:
    rec = {"score": float(value["score"]), "share": float(value["share"])}
    key = value.get("key")
    if key is not None:
        rec["key"] = str(key)
    return rec


class ScoreHistory:
    """Last ``window`` completed rounds of per-hotkey ``{score, share}``."""

    def __init__(
        self,
        window: int = DEFAULT_SCORE_WINDOW,
        path: str | Path | None = None,
        *,
        logger=print,
    ):
        window = int(window)
        if window < 1:
            raise ValueError(f"score window must be >= 1 (got {window})")
        self.window = window
        self.path = Path(path) if path else None
        self.logger = logger
        self.rounds: list[dict] = []

    # ---- construction / persistence ------------------------------------

    @classmethod
    def load(
        cls,
        path: str | Path | None,
        window: int = DEFAULT_SCORE_WINDOW,
        *,
        logger=print,
    ) -> "ScoreHistory":
        """Load the history from ``path`` (in-memory only when ``path`` is None).

        A missing file starts empty silently; an unreadable or malformed file
        starts empty with a warning. Never raises for file contents.
        """
        history = cls(window, path, logger=logger)
        if history.path is None or not history.path.exists():
            return history
        try:
            data = json.loads(history.path.read_text(encoding="utf-8"))
            history.rounds = cls._parse(data)
        except Exception as exc:
            logger(
                f"warning: score history {history.path} is unreadable or corrupt "
                f"({exc}); starting an empty history"
            )
            history.rounds = []
        history._trim()
        return history

    @staticmethod
    def _parse(data) -> list[dict]:
        if not isinstance(data, dict):
            raise ValueError("top level is not an object")
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {data.get('schema_version')!r}")
        rounds = data.get("rounds")
        if not isinstance(rounds, list):
            raise ValueError("rounds is not a list")
        parsed: list[dict] = []
        for entry in rounds:
            hotkeys = entry["hotkeys"]
            if not isinstance(hotkeys, dict):
                raise ValueError("round hotkeys is not an object")
            parsed.append(
                {
                    "round_id": entry["round_id"],
                    "completed": float(entry.get("completed", 0.0)),
                    "hotkeys": {str(hk): _parse_hotkey_record(v) for hk, v in hotkeys.items()},
                }
            )
        return parsed

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "score_window": self.window,
            "rounds": self.rounds,
        }

    def save(self) -> None:
        """Atomically write the history to ``self.path`` (no-op in memory mode)."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(), fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # ---- recording -----------------------------------------------------

    def _trim(self) -> None:
        if len(self.rounds) > self.window:
            del self.rounds[: len(self.rounds) - self.window]

    def record_round(
        self,
        round_id,
        scores: Mapping[str, float],
        sources: Mapping | None = None,
        *,
        keys: Mapping | None = None,
        completed: float | None = None,
    ) -> bool:
        """Record one cleanly completed round; returns True when it was recorded.

        Rounds where no hotkey scored above zero (no valid reveals, or every
        score 0) are not recorded. Callers must not call this for a round the
        validator failed to finish. A round with an already-recorded
        ``round_id`` replaces the earlier entry.

        ``keys`` (hotkey -> group key, e.g. the compiled key) groups answers
        for the share; hotkeys without a key fall back to ``sources``. The
        group key used is stored per hotkey as ``"key"`` when there is one.
        """
        clean = {str(hk): max(0.0, float(s)) for hk, s in (scores or {}).items()}
        if not any(s > 0.0 for s in clean.values()):
            return False
        str_sources = None if sources is None else {str(hk): v for hk, v in sources.items()}
        str_keys = None if keys is None else {str(hk): v for hk, v in keys.items()}
        shares = same_source_shares(clean, str_sources, keys=str_keys)
        used = group_keys(clean, sources=str_sources, keys=str_keys)
        hotkeys = {}
        for hk in sorted(clean):
            rec = {"score": clean[hk], "share": shares[hk]}
            if used[hk] is not None:
                rec["key"] = used[hk]
            hotkeys[hk] = rec
        entry = {
            "round_id": round_id,
            "completed": float(time.time() if completed is None else completed),
            "hotkeys": hotkeys,
        }
        self.rounds = [r for r in self.rounds if r["round_id"] != round_id]
        self.rounds.append(entry)
        self._trim()
        self.save()
        return True

    # ---- weights -------------------------------------------------------

    def window_rounds(self) -> list[dict]:
        return self.rounds[-self.window :]

    def averages(self) -> dict[str, dict[str, float]]:
        """Per-hotkey averages (``avg_paid_score`` sets the weight) over the window."""
        rounds = self.window_rounds()
        n = len(rounds)
        totals: dict[str, float] = {}
        pay_sums: dict[str, float] = {}
        share_sums: dict[str, float] = {}
        answered: dict[str, int] = {}
        for entry in rounds:
            for hk, rec in entry["hotkeys"].items():
                totals[hk] = totals.get(hk, 0.0) + rec["score"]
                pay_sums[hk] = pay_sums.get(hk, 0.0) + rec["score"] * rec["share"] ** (1.0 / 3.0)
                if rec["score"] > 0.0:
                    share_sums[hk] = share_sums.get(hk, 0.0) + rec["share"]
                    answered[hk] = answered.get(hk, 0) + 1
        out: dict[str, dict[str, float]] = {}
        for hk in sorted(totals):
            count = answered.get(hk, 0)
            out[hk] = {
                "avg_score": totals[hk] / n if n else 0.0,
                "avg_paid_score": pay_sums[hk] / n if n else 0.0,
                "avg_share": share_sums[hk] / count if count else 0.0,
                "answered": count,
            }
        return out

    def weights(self, registered_hotkeys: Iterable[str] | None = None) -> dict[str, float]:
        """Rolling hotkey -> weight, summing to 1.0 (``{}`` when nothing earns).

        ``registered_hotkeys`` (when known) drops deregistered hotkeys before
        normalisation; their past rounds stay in the history untouched.
        """
        registered = None if registered_hotkeys is None else {str(hk) for hk in registered_hotkeys}
        raw: dict[str, float] = {}
        for hk, avg in self.averages().items():
            if registered is not None and hk not in registered:
                continue
            raw[hk] = emission_cube(avg["avg_paid_score"])
        total = sum(raw.values())
        if total <= 0.0:
            return {}
        return {hk: raw[hk] / total for hk in sorted(raw)}

    def __len__(self) -> int:
        return len(self.window_rounds())
