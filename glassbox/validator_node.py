"""Bittensor 11 validator: rounds, grading, score^3 weights, bt.set_weights.

Axon/Dendrite/Synapse do not exist in Bittensor 11, so rounds are served over
plain HTTP authenticated with ``bt.http_auth``. On-chain weights are submitted
with ``bt.set_weights(netuid, {uid: weight}, wallet=wallet, network=network)``.

Live defaults and freshness rules:

* live ``validator run`` / ``validator serve`` default to ``--task generated``
  (never the public MysteryToken demo fixture);
* a fixed seed (``--seed`` / ``--seed-file`` / ``--generator-seed`` /
  ``--sequence-seed``) is rejected when more than one round is run
  (``--rounds 0`` or ``> 1``) because reusing a seed after the post-reveal
  audit bundle is published leaks the answer;
* the HTTP server is kept alive across rounds and after grading, with
  completed per-round audit bundles retained in memory keyed by ``round_id``.
"""

from __future__ import annotations

import json
import secrets
import signal
import time
from pathlib import Path

from validator.compiler import DEFAULT_DIFFICULTY, DIFFICULTY_STANDARD, normalise_difficulty
from validator.generator import generate_task, new_secret_seed
from validator.grading import (
    ARTIFACTS_DIR,
    RUNTIME_TASK_PATH,
    grade_source,
    load_or_export_original,
    load_runtime_original,
    original_from_runtime_task,
    task_audit_metadata,
)
from validator.state_snapshot import RuntimeTask, load_runtime_task

from .auth import DEFAULT_CRYPTO_TYPE, require_bittensor
from .protocol import (
    RoundManager,
    make_creation_task,
    resolve_audit_out_path,
    save_audit_bundle,
)
from .score_history import ScoreHistory
from .server import RoundServer
from .simulation import format_sim_output, run_simulation
from .weights import answer_group_key, emission_cube, normalise_scores, uids_from_normalised_weights

FIXED_SEED_FLAGS = ("seed_file", "seed", "generator_seed", "sequence_seed")


# --------------------------------------------------------------------------
# Task pool (real unverified contract bundles)
# --------------------------------------------------------------------------


class TaskPoolError(RuntimeError):
    pass


def _load_pool_bundle(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or "runtime_bytecode" not in data:
        return None
    abi = data.get("abi") or []
    if not abi:
        for candidate in (
            path.with_name(path.stem + ".abi.json"),
            path.with_suffix(".abi.json"),
        ):
            if candidate.exists():
                try:
                    loaded = json.loads(candidate.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    loaded = []
                if isinstance(loaded, list):
                    abi = loaded
                    break
    data["abi"] = abi
    task = RuntimeTask.from_dict(data)
    # Pool bundles have no generator metadata: by default there is no planted
    # backdoor, so no backdoor cap is applied unless the bundle explicitly
    # declares backdoor metadata (e.g. {"backdoor_types": ["freeze"]}).
    metadata = dict(task.metadata or {})
    if "backdoor_types" not in metadata and "backdoor_type" not in metadata:
        metadata["backdoor_types"] = []
    task.metadata = metadata
    original = original_from_runtime_task(task, source=task.source)
    audit_meta = task_audit_metadata(original)
    return {
        "original": original,
        "task_public": task.public_dict(),
        "task_id": task.task_id,
        "audit_meta": audit_meta,
        "origin": "pool",
        "label": str(data.get("label", "")),
    }


class TaskPool:
    """Directory of real unverified contract task bundles (runtime+storage).

    Experimental: each bundle is served at most once per run. A contract that
    has already been served/published is never re-picked; once the pool is
    exhausted ``choose()`` returns ``None`` and the caller falls back to
    generated contracts.
    """

    def __init__(self, entries: list[dict], source_dir: str | Path | None = None):
        self.entries = list(entries)
        self.source_dir = str(source_dir) if source_dir else None
        self.served: set[str] = set()
        self._remaining: list[dict] = list(self.entries)

    def __len__(self) -> int:
        return len(self.entries)

    @property
    def exhausted(self) -> bool:
        return not self._remaining

    @property
    def remaining(self) -> int:
        return len(self._remaining)

    def choose(self) -> dict | None:
        """Pick an unserved entry, or ``None`` when the pool is exhausted."""
        while self._remaining:
            entry = secrets.choice(self._remaining)
            self._remaining.remove(entry)
            task_id = str(entry.get("task_id", ""))
            if task_id and task_id in self.served:
                continue
            if task_id:
                self.served.add(task_id)
            return entry
        return None


def load_task_pool(pool_dir: str | Path) -> TaskPool:
    directory = Path(pool_dir)
    if not directory.is_dir():
        raise TaskPoolError(f"--task-pool is not a directory: {directory}")
    entries: list[dict] = []
    for path in sorted(directory.glob("*.json")):
        entry = _load_pool_bundle(path)
        if entry is not None:
            entries.append(entry)
    if not entries:
        raise TaskPoolError(
            f"--task-pool {directory} contains no runtime task bundles "
            "(expected JSON with runtime_bytecode + storage)"
        )
    return TaskPool(entries, source_dir=directory)


def _fresh_pool_bundle(entry: dict, sequence_seed: str) -> tuple:
    """Return a fresh (original, task_public, task_id, audit_meta) for a pool entry."""
    original = entry["original"]
    # Rebuild a per-round original so the per-round sequence seed is isolated.
    fresh = original_from_runtime_task(original.runtime_task, source=original.source)
    fresh.sequence_seed = sequence_seed
    audit_meta = task_audit_metadata(fresh, sequence_seed=sequence_seed)
    return fresh, dict(entry["task_public"]), entry["task_id"], audit_meta


# --------------------------------------------------------------------------
# Task loading
# --------------------------------------------------------------------------


def load_task_bundle(
    task_name: str = "generated",
    runtime_task_path: str | Path | None = None,
    *,
    seed: str | None = None,
    seed_file: str | Path | None = None,
    generator_seed: str | None = None,
    sequence_seed: str | None = None,
    difficulty: str | None = DEFAULT_DIFFICULTY,
):
    """Return (original_artifact, public_task_dict, task_id, audit_meta).

    ``difficulty`` (v0.7.0, default ``standard``) selects how the generated
    ORIGINAL is compiled; ``hard`` (via_ir + stripped revert strings) is only
    available for ``generated`` tasks, whose source the validator compiles.

    Live-round behaviour: when ``sequence_seed`` is not supplied, a fresh
    cryptographically random secret sequence seed (``secrets.token_hex`` via
    :func:`validator.generator.new_secret_seed`) is drawn on every call, so
    live rounds never fall back to the public canonical
    ``DEFAULT_SEQUENCE_SEED``. Local fixture grading (``validator.cli``), the
    local simulation and the web demo keep the canonical default so their
    published scores stay stable.
    """
    name = (task_name or "generated").lower()
    difficulty = normalise_difficulty(difficulty)
    if difficulty != DIFFICULTY_STANDARD and name != "generated":
        raise ValueError(
            f"--difficulty {difficulty} requires --task generated "
            "(creation/runtime fixtures have fixed bytecode)"
        )
    if sequence_seed is None:
        # Live rounds get a fresh secret sequence seed per call; it is held
        # private until the reveal deadline and published only in the
        # post-reveal audit bundle.
        sequence_seed = new_secret_seed()
    if name == "generated":
        if seed_file:
            seed_value = Path(seed_file).read_text(encoding="utf-8").strip()
        else:
            seed_value = str(seed or generator_seed) if (seed or generator_seed) else new_secret_seed()
        task = generate_task(seed_value, sequence_seed=sequence_seed, difficulty=difficulty)
        original = task.original_artifact()
        audit_meta = task.audit_meta()
        audit_meta.update(
            {
                "task_type": "creation",
                "scenario": task.scenario(),
                "metadata": dict(task.metadata),
            }
        )
        return original, task.public_task(), task.task_id, audit_meta
    if name in ("runtime", "runtime_task"):
        path = runtime_task_path or RUNTIME_TASK_PATH
        task = load_runtime_task(path)
        original = load_runtime_original(path)
        if sequence_seed is not None:
            original.sequence_seed = sequence_seed
        audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)
        return original, task.public_dict(), task.task_id, audit_meta
    original = load_or_export_original()
    if sequence_seed is not None:
        original.sequence_seed = sequence_seed
    task_id = original.task_id
    audit_meta = task_audit_metadata(original, sequence_seed=sequence_seed)
    return original, make_creation_task(task_id, original.creation_bytecode), task_id, audit_meta


# --------------------------------------------------------------------------
# Seed-reuse policy
# --------------------------------------------------------------------------


def _fixed_seed_flags(args) -> list[str]:
    used: list[str] = []
    for flag in FIXED_SEED_FLAGS:
        if getattr(args, flag, None):
            used.append("--" + flag.replace("_", "-"))
    return used


def check_seed_reuse_policy(args, rounds: int) -> str | None:
    """Reject a fixed seed when running more than one live round.

    ``rounds == 0`` means run forever and ``rounds > 1`` runs multiple rounds;
    in both cases a reused seed would let anyone replay the published
    post-reveal audit bundle (task source/ABI + sequence seed) to know the
    answer for every later round.
    """
    if int(rounds) == 1:
        return None
    used = _fixed_seed_flags(args)
    if not used:
        return None
    return (
        "error: fixed seed(s) "
        + ", ".join(used)
        + " cannot be reused across multiple live rounds "
        f"(--rounds {rounds}{' = forever' if int(rounds) == 0 else ''}). "
        "After the reveal deadline the post-reveal audit bundle publishes the "
        "task source/ABI and sequence seed, so reusing a seed leaks the answer "
        "for every later round. Omit the fixed seed (fresh secret seed per "
        "round) or run a single round with --rounds 1."
    )


def _wait_until(timestamp: float, pad: float = 0.0) -> None:
    remaining = float(timestamp) + pad - time.time()
    if remaining > 0:
        time.sleep(remaining)


# --------------------------------------------------------------------------
# Persistent validator session (server kept alive across rounds)
# --------------------------------------------------------------------------


class ValidatorSession:
    """One persistent HTTP server + RoundManager serving multiple rounds."""

    def __init__(
        self,
        validator_hotkey: str,
        registered_hotkeys: set[str],
        *,
        sender_crypto_types: dict[str, int] | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        clock=time.time,
    ):
        self.validator_hotkey = validator_hotkey
        self.registered_hotkeys = set(registered_hotkeys)
        crypto = sender_crypto_types or {
            hk: DEFAULT_CRYPTO_TYPE for hk in self.registered_hotkeys
        }
        self.manager = RoundManager(
            validator_hotkey,
            self.registered_hotkeys,
            sender_crypto_types=crypto,
            clock=clock,
        )
        self.server = RoundServer(self.manager, host=host, port=port)
        self._started = False

    @property
    def url(self) -> str:
        return self.server.url

    def update_registered_hotkeys(
        self,
        hotkey_to_uid: dict[str, int] | None = None,
        registered_hotkeys: set[str] | None = None,
    ) -> None:
        """Refresh the allowed hotkeys on the running session in place."""
        if registered_hotkeys is not None:
            hotkeys = {str(hk) for hk in registered_hotkeys}
        else:
            hotkeys = {str(hk) for hk in (hotkey_to_uid or {})}
        self.registered_hotkeys = hotkeys
        self.manager.update_registered_hotkeys(hotkeys)

    def start(self) -> "ValidatorSession":
        self.server.start()
        self._started = True
        return self

    def stop(self) -> None:
        if self._started:
            self.server.stop()
            self._started = False

    def __enter__(self) -> "ValidatorSession":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def serve_round(
        self,
        *,
        original,
        task_id: str,
        task_public: dict,
        round_id: int,
        commit_window: float,
        reveal_window: float,
        audit_meta: dict | None = None,
        sequence_seed: str | None = None,
        audit_out: str | Path | None = None,
        multi_round: bool = False,
        announce: bool = False,
        stop_waiting=None,
    ) -> dict:
        """Serve one round on the persistent server, grade, and retain audit.

        ``stop_waiting`` is an optional ``threading.Event``: when set (e.g.
        the benchmark's miner has already revealed, or failed to produce a
        reveal) the wait for the reveal deadline ends early and grading runs
        on whatever reveals were accepted. Defaults to waiting the full window.
        """
        self.manager.start_round(
            round_id=round_id,
            task_id=task_id,
            task=task_public,
            commit_window=commit_window,
            reveal_window=reveal_window,
            audit=audit_meta,
        )
        if announce:
            print(
                f"round {round_id}: serving {task_id} on {self.url} "
                f"(commit {commit_window}s, reveal {reveal_window}s)"
            )
        wait_deadline = self.manager.round.reveal_deadline + 0.05
        stopped_early = False
        while time.time() < wait_deadline:
            if stop_waiting is not None and stop_waiting.is_set():
                stopped_early = True
                break
            time.sleep(min(0.05, max(0.0, wait_deadline - time.time())))
        if stopped_early:
            # The caller (e.g. the local benchmark) ended the round early
            # because its miner already revealed or failed: no further reveal
            # can arrive, so the validator explicitly closes the reveal
            # window. External GET /round/{id}/audit is still refused before
            # the reveal deadline unless the validator finalized here.
            self.manager.finalize_round(round_id)

        grades = {}
        scores_by_hotkey = {}
        audit_scores: dict[str, dict] = {}
        sources_by_hotkey: dict[str, str] = {}
        group_keys_by_hotkey: dict[str, str | None] = {}
        active_seed = (
            sequence_seed if sequence_seed is not None else getattr(original, "sequence_seed", None)
        )
        for hotkey, reveal in self.manager.accepted_reveals().items():
            result = grade_source(task_id, reveal["source"], original, sequence_seed=active_seed)
            grades[hotkey] = result
            b = result.breakdown
            scores_by_hotkey[hotkey] = b.total
            sources_by_hotkey[hotkey] = reveal["source"]
            # v0.8.0: same-answer group key from the grader's own compile
            # (creation bytecode, solc metadata removed); canonical source
            # when the source did not compile. Never changes the score.
            group_key = answer_group_key(reveal["source"], getattr(result, "compile", None))
            group_keys_by_hotkey[hotkey] = group_key
            audit_scores[hotkey] = {
                "score": b.total,
                "behaviour": b.behaviour,
                "abi_f1": b.abi_f1,
                "readability": b.readability,
                "backdoor_ok": b.backdoor_ok,
                "backdoor_cap_applied": b.backdoor_cap_applied,
                "critical_invariant_ok": b.critical_invariant_ok,
                "critical_cap_applied": b.critical_cap_applied,
                "critical_failures": list(b.critical_failures),
                "extra_function_cap_applied": b.extra_function_cap_applied,
                "gates_passed": b.gates_passed,
                "violations": list(b.violations),
                "emission_weight": b.emission_weight,
                # Parsed @glassbox-fn / @glassbox-event annotation map with
                # per-entry validation status (post-reveal audit only; never
                # sent to miners before the round ends).
                "name_map": (
                    getattr(result, "name_map", None)
                    if getattr(result, "name_map", None) is not None
                    else {"present": False}
                ),
                # v0.8.0 (new field): key used for the same-answer split.
                "group_key": group_key,
            }
        # The same answer from several hotkeys is paid once, split between
        # those hotkeys (same-source Sybil protection). v0.8.0 compares the
        # compiled creation bytecode (metadata stripped), so renamed
        # variables / comments / contract names no longer count as new
        # answers; uncompiled answers fall back to the canonical source.
        weights = normalise_scores(
            scores_by_hotkey, sources=sources_by_hotkey, keys=group_keys_by_hotkey
        )
        self.manager.record_audit_scores(audit_scores)
        audit_code, audit_bundle = self.manager.audit_bundle(round_id)
        if audit_code != 200:  # pragma: no cover - defensive
            audit_bundle = {
                "ok": False,
                "error": audit_bundle.get("error", "audit unavailable"),
                "round_id": round_id,
                "audit": audit_meta or {},
                "reveals": [],
            }
        # Store the completed graded bundle keyed by round_id so it stays
        # reachable via /round/{round_id}/audit after later rounds start.
        self.manager.record_audit_bundle(round_id, audit_bundle)
        audit_path = None
        if audit_out:
            target = resolve_audit_out_path(audit_out, round_id, multi_round)
            save_audit_bundle(audit_bundle, str(target))
            audit_path = str(target)
        return {
            "round_id": round_id,
            "manager": self.manager,
            "url": self.url,
            "grades": grades,
            "scores": scores_by_hotkey,
            "sources": sources_by_hotkey,
            "group_keys": group_keys_by_hotkey,
            "weights": weights,
            "sequence_seed": active_seed,
            "generator_seed": getattr(original, "generator_seed", None),
            "difficulty": normalise_difficulty(getattr(original, "difficulty", None)),
            "audit_bundle": audit_bundle,
            "audit_out": audit_path,
        }


def run_validator_round(
    *,
    validator_hotkey: str,
    registered_hotkeys: set[str],
    original,
    task_id: str,
    task_public: dict,
    round_id: int,
    commit_window: float,
    reveal_window: float,
    host: str = "127.0.0.1",
    port: int = 0,
    sender_crypto_types: dict[str, int] | None = None,
    audit_meta: dict | None = None,
    sequence_seed: str | None = None,
    audit_out: str | Path | None = None,
    multi_round: bool = False,
    audit_hold_seconds: float = 0.0,
    score_history: ScoreHistory | None = None,
) -> dict:
    """Serve one HTTP round on a fresh server, grade, retain audit, then stop.

    With ``score_history`` the graded round is recorded in the rolling
    history and the result gains ``rolling_weights`` / ``score_window``.
    """
    session = ValidatorSession(
        validator_hotkey,
        registered_hotkeys,
        sender_crypto_types=sender_crypto_types,
        host=host,
        port=port,
    )
    session.start()
    try:
        result = session.serve_round(
            original=original,
            task_id=task_id,
            task_public=task_public,
            round_id=round_id,
            commit_window=commit_window,
            reveal_window=reveal_window,
            audit_meta=audit_meta,
            sequence_seed=sequence_seed,
            audit_out=audit_out,
            multi_round=multi_round,
            announce=True,
        )
        if score_history is not None:
            apply_score_history(result, score_history, registered_hotkeys)
        if audit_hold_seconds > 0:
            time.sleep(float(audit_hold_seconds))
        return result
    finally:
        session.stop()


def apply_score_history(result: dict, history: ScoreHistory, registered_hotkeys=None) -> dict:
    """Record a cleanly graded round and attach the rolling weights to ``result``.

    Adds ``rolling_weights`` (hotkey -> weight over the last ``score_window``
    completed rounds, deregistered hotkeys dropped), ``score_window`` and
    ``round_recorded`` (False for empty rounds, which are never recorded).
    Existing fields (``scores``, per-round ``weights``) are left unchanged.
    """
    recorded = history.record_round(
        result["round_id"],
        result.get("scores") or {},
        result.get("sources"),
        keys=result.get("group_keys"),
    )
    result["round_recorded"] = recorded
    result["score_window"] = history.window
    result["score_window_rounds"] = len(history)
    result["rolling_weights"] = history.weights(registered_hotkeys)
    return result


def score_history_from_args(args, *, logger=print) -> ScoreHistory:
    """Build the rolling score history from ``--score-window`` / ``--score-history``."""
    window = int(getattr(args, "score_window", None) or 10)
    path = getattr(args, "score_history", None) or None
    history = ScoreHistory.load(path, window, logger=logger)
    where = path if path else "memory only"
    logger(
        f"rolling weights: last {window} completed round(s); "
        f"{len(history)} round(s) loaded ({where})"
    )
    return history


def _render_live_table(result: dict, hotkey_to_uid: dict[str, int]) -> str:
    rolling = result.get("rolling_weights")
    headers = ["Hotkey", "UID", "Score", "Score^3", "Weight"]
    if rolling is not None:
        headers.append(f"Rolling({result.get('score_window', '-')})")
    rows = []
    hotkeys = set(result["scores"]) | set(rolling or {})
    for hotkey in sorted(hotkeys, key=lambda hk: (hotkey_to_uid.get(hk, 1 << 30), hk)):
        score = result["scores"].get(hotkey)
        row = [
            hotkey,
            str(hotkey_to_uid.get(hotkey, "-")),
            f"{score:.4f}" if score is not None else "-",
            f"{emission_cube(score):.6f}" if score is not None else "-",
            f"{result['weights'].get(hotkey, 0.0):.6f}",
        ]
        if rolling is not None:
            row.append(f"{rolling.get(hotkey, 0.0):.6f}")
        rows.append(row)
    widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) if rows else len(headers[i]) for i in range(len(headers))]
    lines = [
        "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |",
        "| " + " | ".join("-" * widths[i] for i in range(len(headers))) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    return "\n".join(lines)


def hotkey_to_uid_from_metagraph(metagraph) -> dict[str, int]:
    """Extract ``{hotkey: uid}`` from a metagraph or a plain mapping."""
    if isinstance(metagraph, dict):
        return {str(hk): int(uid) for hk, uid in metagraph.items()}
    mapping: dict[str, int] = {}
    for neuron in getattr(metagraph, "neurons", []):
        mapping[str(neuron.hotkey)] = int(neuron.uid)
    return mapping


def refresh_metagraph_hotkeys(
    fetch,
    previous: dict[str, int],
    *,
    logger=print,
) -> dict[str, int]:
    """Fetch the current metagraph mapping, falling back to ``previous``.

    ``fetch`` is an injected zero-argument callable returning either a
    metagraph object (with ``.neurons``) or a ``{hotkey: uid}`` mapping. Any
    transient RPC error is logged as a warning and the previous list is kept
    unchanged rather than crashing the validator.
    """
    try:
        result = fetch()
    except Exception as exc:
        logger(
            "warning: metagraph refresh failed; keeping previous "
            f"{len(previous)} registered hotkey(s): {exc}"
        )
        return dict(previous)
    try:
        return hotkey_to_uid_from_metagraph(result)
    except Exception as exc:  # malformed metagraph payload
        logger(
            "warning: metagraph refresh returned malformed data; keeping previous "
            f"{len(previous)} registered hotkey(s): {exc}"
        )
        return dict(previous)


def refresh_session_registered_hotkeys(
    session: ValidatorSession,
    fetch,
    hotkey_to_uid: dict[str, int],
    *,
    logger=print,
) -> dict[str, int]:
    """Refresh the metagraph mapping and update ``session`` in place."""
    mapping = refresh_metagraph_hotkeys(fetch, hotkey_to_uid, logger=logger)
    session.update_registered_hotkeys(hotkey_to_uid=mapping)
    return mapping


def connect_metagraph(network: str, netuid: int, *, fetch=None):
    """Connect to the chain metagraph (or use an injected ``fetch``)."""
    require_bittensor()
    import bittensor as bt

    subtensor = bt.Subtensor(network=network)
    if fetch is not None:
        metagraph = fetch()
    else:
        metagraph = subtensor.subnets.metagraph(netuid)
    hotkey_to_uid = hotkey_to_uid_from_metagraph(metagraph)
    return subtensor, metagraph, hotkey_to_uid


def submit_weights(subtensor, netuid: int, weights_by_uid: dict[int, float], wallet, network: str, dry_run: bool):
    if not weights_by_uid:
        print("no weights (empty rolling history, or all scores zero): skipping weight submission")
        return None
    print(f"computed weights (uid -> weight): {weights_by_uid}")
    if dry_run:
        print("dry-run: not submitting weights")
        return None
    import bittensor as bt

    result = bt.set_weights(netuid, weights_by_uid, wallet=wallet, network=network)
    print(f"submitted weights: {result}")
    return result


def try_submit_weights(*args, **kwargs):
    """Submit weights without letting a chain error stop the validator.

    The chain rejects a commit sent too soon after the previous one (about 100
    blocks), and RPC calls can fail. The graded round is already in the
    rolling history, so the next round submits weights that include it.
    """
    try:
        return submit_weights(*args, **kwargs)
    except Exception as exc:
        print(
            f"warning: weight submission failed: {exc!r}; "
            "keeping the validator running, the next round will try again"
        )
        return None


def live_round_bundles(args, *, rounds: int):
    """Yield one (original, task_public, task_id, audit_meta) bundle per live round.

    Freshness rules for live rounds:

    * a fixed seed is rejected when ``rounds == 0`` (forever) or ``rounds > 1``;
    * every round draws a fresh cryptographically random secret sequence seed;
    * with ``--task generated`` and no pinned generator seed every round also
      gets a freshly generated contract;
    * with ``--task-pool DIR`` (experimental) pool bundles (real
      runtime+storage tasks) are randomly mixed with procedurally generated
      contracts during live rounds. Each pool contract is served at most once
      per run; when the pool is exhausted, rounds fall back to generated
      contracts.
    """
    policy_error = check_seed_reuse_policy(args, rounds)
    if policy_error:
        raise ValueError(policy_error)

    task_name = (getattr(args, "task", "generated") or "generated").lower()
    difficulty = normalise_difficulty(getattr(args, "difficulty", None))
    fixed_sequence_seed = getattr(args, "sequence_seed", None)
    fixed_generator_seed = None
    if task_name == "generated":
        seed_file = getattr(args, "seed_file", None)
        if seed_file:
            fixed_generator_seed = Path(seed_file).read_text(encoding="utf-8").strip()
        else:
            fixed_generator_seed = getattr(args, "seed", None) or getattr(
                args, "generator_seed", None
            )
        if fixed_generator_seed is not None:
            fixed_generator_seed = str(fixed_generator_seed)

    pool = None
    pool_dir = getattr(args, "task_pool", None)
    if pool_dir and task_name == "generated":
        if difficulty != DIFFICULTY_STANDARD:
            raise ValueError(
                f"--task-pool cannot be combined with --difficulty {difficulty} "
                "(pool bundles have fixed bytecode)"
            )
        pool = load_task_pool(pool_dir)

    completed = 0
    while rounds == 0 or completed < rounds:
        entry = None
        if pool is not None and not pool.exhausted and secrets.randbelow(2) == 0:
            entry = pool.choose()
        if entry is not None:
            seq_seed = fixed_sequence_seed or new_secret_seed()
            yield _fresh_pool_bundle(entry, seq_seed)
        else:
            # Pool exhausted (or not selected): fall back to generated tasks.
            yield load_task_bundle(
                task_name,
                getattr(args, "runtime_task_path", None),
                seed=fixed_generator_seed,
                seed_file=None,
                sequence_seed=fixed_sequence_seed,
                difficulty=difficulty,
            )
        completed += 1


def _install_stop_handlers() -> tuple[dict, dict]:
    stop = {"flag": False}

    def _handler(signum, frame):  # pragma: no cover - signal path
        stop["flag"] = True

    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, _handler)
        except (ValueError, OSError):  # not main thread
            pass
    return stop, previous


def _restore_stop_handlers(previous: dict) -> None:
    for sig, handler in previous.items():
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):  # pragma: no cover
            pass


def _sleep_interruptible(seconds: float, stop: dict) -> None:
    deadline = time.time() + float(seconds)
    while time.time() < deadline and not stop["flag"]:
        time.sleep(min(0.1, max(0.0, deadline - time.time())))


def difficulty_args_error(args) -> str | None:
    """Validate ``--difficulty`` against the task options; None when valid."""
    try:
        difficulty = normalise_difficulty(getattr(args, "difficulty", None))
    except ValueError as exc:
        return f"error: {exc}"
    if difficulty == DIFFICULTY_STANDARD:
        return None
    if getattr(args, "local_sim", False):
        if (getattr(args, "sim_mode", "creation") or "creation") != "generated":
            return f"error: --difficulty {difficulty} with --local-sim requires --sim-mode generated"
        return None
    if (getattr(args, "task", "generated") or "generated").lower() != "generated":
        return f"error: --difficulty {difficulty} requires --task generated"
    if getattr(args, "task_pool", None):
        return f"error: --task-pool cannot be combined with --difficulty {difficulty}"
    return None


def run_validator_cli(args, *, metagraph_fetch=None) -> int:
    difficulty_error = difficulty_args_error(args)
    if difficulty_error:
        print(difficulty_error)
        return 2
    if getattr(args, "local_sim", False):
        mode = getattr(args, "sim_mode", "creation") or "creation"
        result = run_simulation(
            difficulty=normalise_difficulty(getattr(args, "difficulty", None)),
            mode=mode,
            commit_window=float(getattr(args, "sim_commit_window", 0.5)),
            reveal_window=float(getattr(args, "sim_reveal_window", 0.7)),
            seed=getattr(args, "seed", None),
            sequence_seed=getattr(args, "sequence_seed", None),
            audit_out=getattr(args, "audit_out", None),
        )
        print(format_sim_output(result))
        return 0

    rounds = int(getattr(args, "rounds", 1) or 0)
    policy_error = check_seed_reuse_policy(args, rounds)
    if policy_error:
        print(policy_error)
        return 2

    pool_dir = getattr(args, "task_pool", None)
    if pool_dir:
        try:
            load_task_pool(pool_dir)
        except TaskPoolError as exc:
            print(f"error: {exc}")
            return 2

    require_bittensor()
    import bittensor as bt

    if args.netuid is None:
        print("error: --netuid is required for live validator mode (or use --local-sim)")
        return 2
    try:
        score_window = int(getattr(args, "score_window", None) or 10)
    except (TypeError, ValueError):
        score_window = 0
    if score_window < 1:
        print(f"error: --score-window must be >= 1 (got {getattr(args, 'score_window', None)!r})")
        return 2
    score_history = score_history_from_args(args)
    if not getattr(args, "dry_run", False) and args.netuid is None:
        return 2

    injected_fetch = metagraph_fetch or getattr(args, "metagraph_fetch", None)
    subtensor, metagraph, hotkey_to_uid = connect_metagraph(
        args.network, int(args.netuid), fetch=injected_fetch
    )
    registered = set(hotkey_to_uid)
    print(
        f"connected to {args.network} netuid={args.netuid}: "
        f"{len(registered)} registered hotkeys"
    )

    def _fetch_metagraph():
        if injected_fetch is not None:
            return injected_fetch()
        return subtensor.subnets.metagraph(int(args.netuid))

    wallet_kwargs = {"name": args.wallet_name, "hotkey": args.hotkey}
    if getattr(args, "wallet_path", None):
        wallet_kwargs["path"] = args.wallet_path
    wallet = bt.Wallet(**wallet_kwargs)
    validator_hotkey = wallet.hotkey.ss58_address
    print(f"validator hotkey: {validator_hotkey}")

    interval = float(getattr(args, "round_interval", 1.0))
    multi_round = rounds == 0 or rounds > 1
    keep_alive = bool(getattr(args, "keep_alive", False))
    audit_hold_seconds = float(getattr(args, "audit_hold_seconds", 0.0) or 0.0)
    stop, previous_handlers = _install_stop_handlers()
    completed = 0
    round_id = 0
    session = ValidatorSession(
        validator_hotkey,
        registered,
        sender_crypto_types={hk: DEFAULT_CRYPTO_TYPE for hk in registered},
        host=args.host,
        port=int(args.port),
    )
    session.start()
    try:
        for original, task_public, task_id, audit_meta in live_round_bundles(args, rounds=rounds):
            if stop["flag"]:
                break
            # Refresh the metagraph / allowed hotkeys before every round so
            # miners who registered after startup are accepted without a
            # restart. A transient RPC failure keeps the previous list.
            previous_hotkeys = set(hotkey_to_uid)
            hotkey_to_uid = refresh_session_registered_hotkeys(
                session, _fetch_metagraph, hotkey_to_uid
            )
            added = sorted(set(hotkey_to_uid) - previous_hotkeys)
            removed = sorted(previous_hotkeys - set(hotkey_to_uid))
            if added or removed:
                print(
                    f"metagraph refreshed: {len(hotkey_to_uid)} registered hotkeys "
                    f"(+{len(added)} / -{len(removed)})"
                )
            if getattr(original, "generator_seed", None):
                print(
                    f"generated private task seed: {original.generator_seed} "
                    "(published in the post-reveal audit bundle)"
                )
            print(f"sequence seed (secret until the reveal deadline): {original.sequence_seed}")
            print(f"difficulty: {getattr(original, 'difficulty', DIFFICULTY_STANDARD)}")
            round_id = int(time.time()) if completed == 0 else round_id + 1
            try:
                result = session.serve_round(
                    original=original,
                    task_id=task_id,
                    task_public=task_public,
                    round_id=round_id,
                    commit_window=float(args.commit_window),
                    reveal_window=float(args.reveal_window),
                    audit_meta=audit_meta,
                    sequence_seed=original.sequence_seed,
                    audit_out=getattr(args, "audit_out", None),
                    multi_round=multi_round,
                    announce=True,
                )
            except Exception as exc:
                # A round the validator could not finish (grading exception,
                # aborted round) is NOT recorded in the rolling history and
                # no weights are submitted for it; the validator keeps going.
                print(f"warning: round {round_id} failed and was not recorded: {exc!r}")
                completed += 1
                if rounds != 0 and completed >= rounds:
                    break
                _sleep_interruptible(interval, stop)
                continue
            # v0.8.0: weights come from the rolling history of the last
            # --score-window completed rounds (empty rounds are not recorded).
            apply_score_history(result, score_history, set(hotkey_to_uid))
            if not result["round_recorded"]:
                print(f"round {round_id}: no positive score; not recorded in the rolling history")
            print("")
            print(_render_live_table(result, hotkey_to_uid))
            print("")
            print(f"sequence_seed: {result.get('sequence_seed')}")
            if result.get("generator_seed"):
                print(f"generator_seed: {result['generator_seed']}")
            bundle = result.get("audit_bundle") or {}
            print(
                "post-reveal audit bundle: task source + ABI + bytecode + seeds + "
                f"{len(bundle.get('reveals') or [])} revealed source(s) with scores"
            )
            if result.get("audit_out"):
                print(f"audit bundle exported to: {result['audit_out']}")
            print(f"audit endpoint: {session.url}/round/{round_id}/audit")
            print(
                f"rolling weights over {result['score_window_rounds']} of the last "
                f"{result['score_window']} completed round(s)"
            )
            # result["rolling_weights"] is already cubed and normalised
            # (hotkey -> weight); map it straight to UIDs without cubing a
            # second time.
            weights_by_uid = uids_from_normalised_weights(
                result["rolling_weights"], hotkey_to_uid
            )
            try_submit_weights(
                subtensor,
                int(args.netuid),
                weights_by_uid,
                wallet,
                args.network,
                bool(getattr(args, "dry_run", False)),
            )
            completed += 1
            if rounds != 0 and completed >= rounds:
                break
            _sleep_interruptible(interval, stop)

        if not stop["flag"] and (keep_alive or (rounds == 1 and audit_hold_seconds > 0)):
            if rounds == 1 and not keep_alive and audit_hold_seconds > 0:
                print(
                    f"keeping validator server alive for {audit_hold_seconds:.1f}s "
                    "so the graded audit bundle stays reachable..."
                )
                _sleep_interruptible(audit_hold_seconds, stop)
            if keep_alive:
                print(
                    f"keep-alive: validator server {session.url} still serving "
                    "/rounds and /round/{round_id}/audit (Ctrl+C / SIGTERM to stop)"
                )
                while not stop["flag"]:
                    time.sleep(0.1)
    except KeyboardInterrupt:  # pragma: no cover - interactive path
        print("\nshutting down validator server...")
    finally:
        session.stop()
        _restore_stop_handlers(previous_handlers)
    return 0
