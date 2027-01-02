"""Off-chain challenge / commit-reveal round protocol.

The validator hosts one active round at a time. ``GET /round`` is public and
returns only the task's raw bytecode (plus deployment context for runtime
tasks) and the commit/reveal deadlines — never source or ABI. After the
reveal deadline, ``GET /round/{round_id}/audit`` (or ``GET /round/audit``)
publishes the audit bundle: task source, ABI, bytecode, generator seed,
sequence seed, and the revealed miner sources/scores, so anyone can reproduce
the exact test sequence and re-grade every submission. ``POST /commit`` and
``POST /reveal`` must be signed with the miner's Bittensor 11 hotkey via
``bt.http_auth`` and bound to the validator's hotkey as receiver.

Anti-copy / anti-replay rules enforced server-side:

* the claimed ``hotkey`` must equal the signing hotkey (verified signature);
* only registered hotkeys (metagraph in live mode, the sim's hotkeys locally)
  may participate;
* ``round_id`` must match the active round;
* commits after the commit deadline are rejected; reveals outside the reveal
  window (before commit close or after reveal deadline) are rejected;
* reveals with no prior commit are rejected;
* the commitment is recomputed as
  ``sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))``
  using the *revealer's* hotkey, so copied commits fail at reveal;
* duplicate commits are rejected — the first valid commit for a hotkey wins;
* sources larger than ``max_source_bytes`` are rejected.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from validator.commit_reveal import verify_commit

from .auth import (
    DEFAULT_CRYPTO_TYPE,
    HAVE_BT,
    header_hotkey,
    new_nonce_store,
    sign_request,
    verify_request,
)

MAX_SOURCE_BYTES = 256 * 1024
MAX_BODY_BYTES = 1024 * 1024


def make_creation_task(task_id: str, creation_bytecode: str) -> dict:
    return {
        "type": "creation",
        "task_id": task_id,
        "creation_bytecode": creation_bytecode,
    }


@dataclass
class RoundState:
    round_id: int
    task_id: str
    task: dict
    created_at: float
    commit_deadline: float
    reveal_deadline: float
    commits: dict[str, str] = field(default_factory=dict)
    reveals: dict[str, dict] = field(default_factory=dict)
    audit_meta: dict = field(default_factory=dict)

    def public_dict(self, validator_hotkey: str, now: float) -> dict:
        return {
            "round_id": self.round_id,
            "task_id": self.task_id,
            "task": dict(self.task),
            "commit_deadline": self.commit_deadline,
            "reveal_deadline": self.reveal_deadline,
            "validator_hotkey": validator_hotkey,
            "now": now,
        }


class RoundManager:
    """Thread-safe state machine for one validator's active round."""

    def __init__(
        self,
        validator_hotkey: str,
        registered_hotkeys: set[str],
        *,
        sender_crypto_types: dict[str, int] | None = None,
        default_crypto_type: int = DEFAULT_CRYPTO_TYPE,
        clock: Callable[[], float] = time.time,
        max_source_bytes: int = MAX_SOURCE_BYTES,
        audit_grader: Callable[[str], object] | None = None,
    ):
        self.validator_hotkey = validator_hotkey
        self.registered_hotkeys = set(registered_hotkeys)
        self.sender_crypto_types = dict(sender_crypto_types or {})
        self.default_crypto_type = default_crypto_type
        self.clock = clock
        self.max_source_bytes = max_source_bytes
        self.audit_grader = audit_grader
        self.nonce_store = new_nonce_store() if HAVE_BT else None
        self.round: RoundState | None = None
        self.events: list[dict] = []
        self.commit_status: dict[str, str] = {}
        self.reveal_status: dict[str, str] = {}
        self._audit_scores: dict[str, dict] = {}
        # Completed post-reveal audit bundles keyed by round_id, kept in memory
        # across rounds so a persistent validator server can serve past rounds.
        self._completed_audits: dict[str, dict] = {}
        self._completed_order: list[str] = []
        import threading

        self._lock = threading.RLock()

    def update_registered_hotkeys(
        self,
        registered_hotkeys,
        sender_crypto_types: dict[str, int] | None = None,
    ) -> None:
        """Replace the allowed registered hotkey set in place.

        Used by the live validator to refresh the metagraph before every round
        so miners that register after startup are accepted without restarting
        the HTTP server. Existing sender crypto types are preserved; newly
        registered hotkeys get ``default_crypto_type``.
        """
        hotkeys = {str(hk) for hk in registered_hotkeys}
        with self._lock:
            self.registered_hotkeys = hotkeys
            for hk in hotkeys:
                self.sender_crypto_types.setdefault(hk, self.default_crypto_type)
            if sender_crypto_types:
                self.sender_crypto_types.update(
                    {str(hk): int(ct) for hk, ct in sender_crypto_types.items()}
                )
            for hk in list(self.sender_crypto_types):
                if hk not in hotkeys:
                    del self.sender_crypto_types[hk]

    # ------------------------------------------------------------------
    # Round lifecycle
    # ------------------------------------------------------------------

    def start_round(
        self,
        round_id: int,
        task_id: str,
        task: dict,
        commit_window: float,
        reveal_window: float,
        audit: dict | None = None,
    ) -> RoundState:
        with self._lock:
            now = float(self.clock())
            commit_deadline = now + float(commit_window)
            reveal_deadline = commit_deadline + float(reveal_window)
            self.round = RoundState(
                round_id=int(round_id),
                task_id=task_id,
                task=dict(task),
                created_at=now,
                commit_deadline=commit_deadline,
                reveal_deadline=reveal_deadline,
                audit_meta=dict(audit or {}),
            )
            self.events = []
            self.commit_status = {}
            self.reveal_status = {}
            self._audit_scores = {}
            return self.round

    def public_round(self) -> dict | None:
        with self._lock:
            if self.round is None:
                return None
            return self.round.public_dict(self.validator_hotkey, float(self.clock()))

    def accepted_reveals(self) -> dict[str, dict]:
        with self._lock:
            if self.round is None:
                return {}
            return {hk: dict(val) for hk, val in self.round.reveals.items()}

    def record_audit_scores(self, scores: dict[str, dict]) -> None:
        """Record already-computed per-hotkey grade summaries for the audit bundle."""
        with self._lock:
            self._audit_scores = {str(hk): dict(val) for hk, val in (scores or {}).items()}

    def record_audit_bundle(self, round_id: int, bundle: dict) -> None:
        """Store a completed, graded post-reveal audit bundle for ``round_id``."""
        with self._lock:
            key = str(round_id)
            self._completed_audits[key] = dict(bundle)
            if key not in self._completed_order:
                self._completed_order.append(key)

    def list_rounds(self) -> dict:
        """List rounds known to this manager (completed audits + active round)."""
        with self._lock:
            now = float(self.clock())
            rounds: list[dict] = []
            seen: set[str] = set()
            for key in self._completed_order:
                bundle = self._completed_audits.get(key)
                if not bundle:
                    continue
                seen.add(key)
                rounds.append(
                    {
                        "round_id": bundle.get("round_id", key),
                        "task_id": bundle.get("task_id"),
                        "commit_deadline": bundle.get("commit_deadline"),
                        "reveal_deadline": bundle.get("reveal_deadline"),
                        "published_at": bundle.get("published_at"),
                        "graded": True,
                        "audit_available": True,
                        "reveals": len(bundle.get("reveals") or []),
                    }
                )
            active = None
            if self.round is not None:
                key = str(self.round.round_id)
                active = {
                    "round_id": self.round.round_id,
                    "task_id": self.round.task_id,
                    "commit_deadline": self.round.commit_deadline,
                    "reveal_deadline": self.round.reveal_deadline,
                    "graded": key in self._completed_audits,
                    "audit_available": key in self._completed_audits or now > self.round.reveal_deadline,
                    "reveals": len(self.round.reveals),
                }
                if key not in seen:
                    rounds.append(active)
            return {
                "ok": True,
                "rounds": rounds,
                "active_round_id": self.round.round_id if self.round is not None else None,
                "now": now,
            }

    def finalize_round(self, round_id: int | None = None) -> bool:
        """Validator-initiated early close of the active round's reveal window.

        Used by the local benchmark once its (single) miner has finished or
        failed: no further reveal can arrive, so the validator closes the
        reveal window, grading runs and the audit bundle can be published
        without waiting out the window. This is an explicit validator action
        on the manager object — the external HTTP rule is unchanged:
        ``GET /round/{id}/audit`` is still refused with 409 before the reveal
        deadline unless the validator has finalized the round here.
        """
        with self._lock:
            if self.round is None:
                return False
            if round_id is not None and str(round_id) != str(self.round.round_id):
                return False
            now = float(self.clock())
            if now < self.round.reveal_deadline:
                self.round.reveal_deadline = now - 0.001
            return True

    def audit_bundle(self, round_id: int | None = None, grader=None) -> tuple[int, dict]:
        """Return the post-reveal audit bundle, or 404/409 before publication.

        The bundle is published strictly after the reveal deadline and contains
        the task source, ABI, bytecode, generator seed, sequence seed, the
        derived scenario, and every revealed miner source with its score.
        Completed graded bundles for past rounds are served from memory keyed
        by ``round_id``.
        """
        with self._lock:
            if round_id is not None:
                stored = self._completed_audits.get(str(round_id))
                if stored is not None:
                    return 200, dict(stored)
            if self.round is None:
                return 404, {"ok": False, "error": "no active round"}
            if round_id is not None and str(round_id) != str(self.round.round_id):
                return 404, {"ok": False, "error": "round not found"}
            now = float(self.clock())
            if now <= self.round.reveal_deadline:
                return 409, {
                    "ok": False,
                    "error": "audit bundle is published only after the reveal deadline",
                    "reveal_deadline": self.round.reveal_deadline,
                    "now": now,
                }
            active_grader = grader or self.audit_grader
            reveals = []
            for hotkey in sorted(self.round.reveals):
                reveal = self.round.reveals[hotkey]
                score_info = dict(self._audit_scores.get(hotkey, {}))
                if "score" not in score_info and active_grader is not None:
                    try:
                        score_info = _normalise_grade(active_grader(reveal["source"]))
                    except Exception as exc:  # pragma: no cover - defensive
                        score_info = {"score": None, "error": f"grading failed: {exc}"}
                reveals.append(
                    {
                        "hotkey": hotkey,
                        "commit": self.round.commits.get(hotkey, ""),
                        "salt": reveal["salt"],
                        "source": reveal["source"],
                        **score_info,
                    }
                )
            bundle = {
                "ok": True,
                "round_id": self.round.round_id,
                "task_id": self.round.task_id,
                "commit_deadline": self.round.commit_deadline,
                "reveal_deadline": self.round.reveal_deadline,
                "published_at": now,
                "audit": dict(self.round.audit_meta),
                # v0.7.0 task difficulty tier (missing in older bundles means
                # "standard").
                "difficulty": str(self.round.audit_meta.get("difficulty") or "standard"),
                "reveals": reveals,
                "reproducibility": (
                    "Reproduce the exact test sequence from the published ABI and "
                    "sequence_seed with validator.sequence_generator.generate_sequence, "
                    "then re-grade each revealed source with validator.grading.grade_source "
                    "against the published task bytecode/ABI. A generated task's bytecode "
                    "is rebuilt with validator.generator.generate_task(generator_seed, "
                    "sequence_seed=sequence_seed, difficulty=difficulty)."
                ),
            }
            # v0.7.1: hard-mode transfer arithmetic rules, surfaced top-level
            # for post-run analysis (reading vs guessing). Present only when
            # the task's audit metadata carries them (hard generated tasks),
            # so standard bundles keep exactly their v0.7.0 keys. This bundle
            # is only ever built after the reveal deadline.
            if "transfer_rules" in self.round.audit_meta:
                bundle["transfer_rules"] = dict(self.round.audit_meta["transfer_rules"])
            return 200, bundle

    def _event(self, kind: str, hotkey: str | None, status: str, reason: str = "") -> None:
        self.events.append(
            {
                "round_id": self.round.round_id if self.round else None,
                "kind": kind,
                "hotkey": hotkey,
                "status": status,
                "reason": reason,
            }
        )

    def _reject(self, kind: str, hotkey: str | None, code: int, reason: str):
        if hotkey:
            status_map = self.commit_status if kind == "commit" else self.reveal_status
            if hotkey not in status_map or not status_map[hotkey].startswith("accepted"):
                status_map[hotkey] = f"rejected: {reason}"
        self._event(kind, hotkey, "rejected", reason)
        return code, {"ok": False, "error": reason}

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def _authenticate(self, headers, body: bytes, method: str, path: str, claimed_hotkey):
        if not HAVE_BT:
            return None, (503, {"ok": False, "error": "bittensor auth unavailable"})
        signing_hotkey = header_hotkey(headers)
        if not signing_hotkey:
            return None, (401, {"ok": False, "error": "missing auth headers"})
        if signing_hotkey not in self.registered_hotkeys:
            return None, (403, {"ok": False, "error": "unregistered hotkey"})
        expected = self.sender_crypto_types.get(signing_hotkey, self.default_crypto_type)
        try:
            caller = verify_request(
                headers,
                body,
                method,
                path,
                self.validator_hotkey,
                expected_crypto_type=expected,
                nonce_store=self.nonce_store,
            )
        except Exception as exc:
            return None, (401, {"ok": False, "error": f"auth failed: {type(exc).__name__}"})
        if claimed_hotkey != caller.hotkey_ss58:
            return None, (
                403,
                {"ok": False, "error": "claimed hotkey does not match signing hotkey"},
            )
        if caller.hotkey_ss58 not in self.registered_hotkeys:
            return None, (403, {"ok": False, "error": "unregistered hotkey"})
        return caller.hotkey_ss58, None

    @staticmethod
    def _parse_body(body: bytes) -> tuple[dict | None, str]:
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            return None, "invalid JSON body"
        if not isinstance(payload, dict):
            return None, "JSON body must be an object"
        return payload, ""

    @staticmethod
    def _normalise_commit(value) -> str | None:
        if not isinstance(value, str):
            return None
        commit = value.strip().lower()
        if commit.startswith("0x"):
            commit = commit[2:]
        if len(commit) != 64:
            return None
        try:
            int(commit, 16)
        except ValueError:
            return None
        return commit

    # ------------------------------------------------------------------
    # Endpoints
    # ------------------------------------------------------------------

    def handle_commit(self, headers, body: bytes) -> tuple[int, dict]:
        payload, err = self._parse_body(body)
        if payload is None:
            with self._lock:
                return self._reject("commit", None, 400, err)
        claimed = payload.get("hotkey")
        if not isinstance(claimed, str) or not claimed:
            with self._lock:
                return self._reject("commit", None, 400, "missing hotkey")

        with self._lock:
            signer, auth_err = self._authenticate(headers, body, "POST", "/commit", claimed)
            if auth_err is not None:
                return self._reject("commit", claimed, auth_err[0], auth_err[1]["error"])
            if self.round is None:
                return self._reject("commit", signer, 409, "no active round")
            round_id = payload.get("round_id")
            if round_id is None or str(round_id) != str(self.round.round_id):
                return self._reject("commit", signer, 400, "wrong round_id")
            now = float(self.clock())
            if now > self.round.commit_deadline:
                return self._reject("commit", signer, 409, "commit deadline passed")
            commit = self._normalise_commit(payload.get("commit"))
            if commit is None:
                return self._reject("commit", signer, 400, "malformed commit hash")
            if signer in self.round.commits:
                return self._reject("commit", signer, 409, "duplicate commit (first commit wins)")
            self.round.commits[signer] = commit
            self.commit_status[signer] = "accepted"
            self._event("commit", signer, "accepted")
            return 200, {"ok": True, "round_id": self.round.round_id}

    def handle_reveal(self, headers, body: bytes) -> tuple[int, dict]:
        payload, err = self._parse_body(body)
        if payload is None:
            with self._lock:
                return self._reject("reveal", None, 400, err)
        claimed = payload.get("hotkey")
        if not isinstance(claimed, str) or not claimed:
            with self._lock:
                return self._reject("reveal", None, 400, "missing hotkey")

        with self._lock:
            signer, auth_err = self._authenticate(headers, body, "POST", "/reveal", claimed)
            if auth_err is not None:
                return self._reject("reveal", claimed, auth_err[0], auth_err[1]["error"])
            if self.round is None:
                return self._reject("reveal", signer, 409, "no active round")
            round_id = payload.get("round_id")
            if round_id is None or str(round_id) != str(self.round.round_id):
                return self._reject("reveal", signer, 400, "wrong round_id")
            if signer not in self.round.commits:
                return self._reject("reveal", signer, 409, "no prior commit")
            now = float(self.clock())
            if now < self.round.commit_deadline:
                return self._reject("reveal", signer, 409, "reveal phase not open")
            if now > self.round.reveal_deadline:
                return self._reject("reveal", signer, 409, "reveal deadline passed")
            if signer in self.round.reveals:
                return self._reject("reveal", signer, 409, "duplicate reveal")

            salt = payload.get("salt")
            source = payload.get("source")
            if not isinstance(salt, str) or not isinstance(source, str):
                return self._reject("reveal", signer, 400, "salt and source must be strings")
            if len(source.encode("utf-8")) > self.max_source_bytes:
                return self._reject("reveal", signer, 413, "source exceeds maximum size")

            commit = self.round.commits[signer]
            if not verify_commit(commit, signer, self.round.round_id, salt, source):
                return self._reject("reveal", signer, 400, "commitment mismatch")

            self.round.reveals[signer] = {"salt": salt, "source": source}
            self.reveal_status[signer] = "accepted"
            self._event("reveal", signer, "accepted")
            return 200, {"ok": True, "round_id": self.round.round_id}


# --------------------------------------------------------------------------
# Audit bundle helpers
# --------------------------------------------------------------------------


def _normalise_grade(result) -> dict:
    """Convert a GradeResult / ScoreBreakdown / dict / float to audit score info."""
    if isinstance(result, (int, float)):
        return {"score": float(result)}
    if isinstance(result, dict):
        info = dict(result)
        if "score" not in info and "total" in info:
            info["score"] = info["total"]
        return info
    breakdown = getattr(result, "breakdown", None)
    if breakdown is not None:
        return {
            "score": breakdown.total,
            "behaviour": breakdown.behaviour,
            "abi_f1": breakdown.abi_f1,
            "readability": breakdown.readability,
            "backdoor_ok": breakdown.backdoor_ok,
            "backdoor_cap_applied": breakdown.backdoor_cap_applied,
            "gates_passed": breakdown.gates_passed,
            "violations": list(breakdown.violations),
            "emission_weight": breakdown.emission_weight,
            "sequence_seed": getattr(result, "sequence_seed", None),
        }
    return {"score": None}


def resolve_audit_out_path(
    base: str | Path, round_id: int, multi_round: bool = False
) -> Path:
    """Resolve the per-round audit file path for ``--audit-out``.

    * directory (existing dir or trailing slash) -> ``<dir>/round_<round_id>.json``
    * file path in multi-round mode -> ``audit_<round_id>.json`` (never
      overwrites an earlier round's bundle)
    * file path in single-round mode -> used as-is
    """
    import os
    from pathlib import Path

    raw = str(base)
    target = Path(base)
    if target.is_dir() or raw.endswith(("/", os.sep)):
        return target / f"round_{round_id}.json"
    if multi_round:
        if target.suffix:
            return target.with_name(f"{target.stem}_{round_id}{target.suffix}")
        return target.with_name(f"{target.name}_{round_id}")
    return target


def save_audit_bundle(bundle: dict, path: str) -> str:
    """Write an audit bundle JSON document to ``path`` (export to file)."""
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return str(target)


# --------------------------------------------------------------------------
# HTTP client helpers
# --------------------------------------------------------------------------


def _parse_http_response(raw: bytes) -> dict:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        return {"error": raw.decode("utf-8", errors="replace")[:500]}
    return parsed if isinstance(parsed, dict) else {"result": parsed}


def http_get_json(base_url: str, path: str, timeout: float = 15.0) -> tuple[int, dict]:
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _parse_http_response(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _parse_http_response(exc.read())
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        # HTTPException covers IncompleteRead: the connection dropped mid-response.
        # It is not an OSError, so status 0 lets polling callers try again.
        return 0, {"ok": False, "error": f"request failed: {exc}"}


def signed_post_json(
    base_url: str,
    path: str,
    payload: dict,
    signer,
    validator_hotkey: str,
    timeout: float = 30.0,
) -> tuple[int, dict]:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    headers = sign_request(signer, "POST", path, body, receiver_ss58=validator_hotkey)
    headers = dict(headers)
    headers["Content-Type"] = "application/json"
    headers["Content-Length"] = str(len(body))
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _parse_http_response(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _parse_http_response(exc.read())
    except (urllib.error.URLError, OSError) as exc:
        return 0, {"ok": False, "error": f"request failed: {exc}"}


def difficulty_of(record: dict | None) -> str:
    """Difficulty tier of a saved round audit bundle / benchmark summary.

    Reads the top-level ``difficulty`` field, then the nested task ``audit``
    metadata. Files written before v0.7.0 have neither and read as
    ``"standard"`` (the only tier that existed).
    """
    from validator.compiler import normalise_difficulty

    if not isinstance(record, dict):
        return normalise_difficulty(None)
    value = record.get("difficulty")
    if value is None and isinstance(record.get("audit"), dict):
        value = record["audit"].get("difficulty")
    return normalise_difficulty(value)
