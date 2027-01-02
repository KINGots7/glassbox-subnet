#!/usr/bin/env python3
"""Build docs/LEADERBOARD.md from committed benchmark JSON only.

Usage:
    python scripts/build_leaderboard.py           # rewrite docs/LEADERBOARD.md
    python scripts/build_leaderboard.py --check   # exit 1 if the file is out of date

Inputs (nothing else is read, no model is called, nothing is estimated):
    benchmarks/live_768_*/round_*.json
    benchmarks/v0.6.*_ai_miner*/summary.json, benchmarks/v0.7.*_ai_miner*/summary.json
    benchmarks/real_contracts_v1/results_v082/claude-*/results.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks"
OUT = ROOT / "docs" / "LEADERBOARD.md"

# Names and UIDs as already used in the benchmark READMEs.
LIVE_NAMES = {
    "5HWYjamPFjTZeMk3kLD3Z7BLQXHXV6ZcuWW4fSkXsuZDzgMe": ("UID 0, validator hotkey `default`", True),
    "5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk": ("UID 1, `miner_a`", True),
    "5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47": ("UID 2, `miner_b`", True),
    "5G99mTig95CCpz8CPed1zUaKDwUG3ujbt8CSQ3ZrfHfTQkVF": ("UID 3, KOL2016", False),
    "5FEkCoAJfzxGMyDxDVzert9kzJbfYoTaHj4XWrzB221aMcou": ("UID 4, OoJae", False),
    "5GBPCddV4DmpdGsTUdi2ZaYEpuLMYhCjTcsxpmBQgWsU3MH5": ("UID 5, Swift Bot Labs", False),
    "5DXmhSnTwU4aaRX11sBo5KGw5xDi2NMCwqVe9XZHhoM26c3Q": ("UID 6, alexowoade", False),
    "5CFm54fvRhVhvMEvF3WeR7XKsSEfCKQ3E7pofa3uYE7fpQqm": ("UID 7", False),
    "5CJ2LGKfe2X3FjGsdLAda2cTQzBC9evaBX8HskoUhzvongQJ": ("UID 8", False),
    "5HDtXkNJqEEKAfmBUcELSxrMoV6QAXW1qNuzhNQxfimZot5r": ("UID 9", False),
}
# Outside miners in a mining swap with me. UID 7 has not agreed to be named yet.
MINING_SWAP = {
    "5CFm54fvRhVhvMEvF3WeR7XKsSEfCKQ3E7pofa3uYE7fpQqm",
    "5CJ2LGKfe2X3FjGsdLAda2cTQzBC9evaBX8HskoUhzvongQJ",
}
# Full labels for mining-swap miners who agreed to be named.
SWAP_LABELS = {
    "5CJ2LGKfe2X3FjGsdLAda2cTQzBC9evaBX8HskoUhzvongQJ":
        "UID 8, udirobert (AeroLoop) (outside miner, mining swap, model self-reported: DeepSeek V4.1 Flash)",
}
# A hotkey that changed its setup gets one row per setup: (first round id, label), oldest first.
SETUPS = {
    "5HDtXkNJqEEKAfmBUcELSxrMoV6QAXW1qNuzhNQxfimZot5r": [
        (0, "UID 9, Aulia (Assay) (outside miner, mining swap, model self-reported: DeepSeek V4 Pro 0813)"),
        (1798676758, "UID 9, Aulia (Assay) (outside miner, mining swap, model self-reported: "
                     "DeepSeek V4.1 Flash 1214)"),
    ],
}
# Folder whose rounds used prepared answers (fixture rebuilds) to test the connection.
# They are listed in a note under the live table, not ranked.
CONNECTIVITY_FOLDER = "live_768_connectivity"
# What the own hotkeys ran in each ranked folder, as described in that folder's README.
OWN_ROLE = {
    ("live_768_ai_miners", "5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk"): "AI miner, Sonnet",
    ("live_768_ai_miners", "5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47"): "AI miner, Opus",
}
# Models that outside miners told us they ran. Self-reported; the validator can't verify them.
OUTSIDE_MODEL = {
    "5FEkCoAJfzxGMyDxDVzert9kzJbfYoTaHj4XWrzB221aMcou": "Claude Opus 5.6 via Claude Code",
    "5GBPCddV4DmpdGsTUdi2ZaYEpuLMYhCjTcsxpmBQgWsU3MH5": "Claude Sonnet, version not recorded",
    "5DXmhSnTwU4aaRX11sBo5KGw5xDi2NMCwqVe9XZHhoM26c3Q": "gemini-3.5-flash-lite",
}
MODEL_NAMES = {
    "claude-opus-5-5": "Opus 5.5",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-opus-5-6": "Opus",
    "claude-sonnet-5-6": "Sonnet",
}


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def load(p: Path) -> dict:
    return json.loads(p.read_text())


def fmt_mean(scores: list[float]) -> str:
    return f"{sum(scores) / len(scores):.4f}" if scores else "n/a"


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return lines


def trap_cell(bd_ok: int, crit_ok: int, faced: int) -> str:
    return f"backdoor {bd_ok}/{faced}, critical {crit_ok}/{faced}"


# ---------------------------------------------------------------- table 1
def live_rows() -> tuple[list[list[str]], int, list[str], list[str], list[str]]:
    groups: dict[tuple[str, str, int], list[dict]] = {}
    shared: list[str] = []
    connectivity: list[str] = []
    files = sorted(BENCH.glob("live_768_*/round_*.json"))
    ranked = 0
    for f in files:
        d = load(f)
        if f.parent.name == CONNECTIVITY_FOLDER:
            who = " and ".join(LIVE_NAMES.get(r["hotkey"], ("unknown",))[0] for r in d.get("reveals", []))
            connectivity.append(f"{d['round_id']} ({who})")
            continue
        ranked += 1
        if len(d.get("reveals", [])) > 1:
            who = " and ".join(LIVE_NAMES.get(r["hotkey"], ("unknown",))[0] for r in d["reveals"])
            shared.append(f"{d['round_id']} ({who})")
        for r in d.get("reveals", []):
            folder = f.parent.name
            hk = r["hotkey"]
            own = LIVE_NAMES.get(hk, ("unknown", False))[1]
            setup = max((i for i, (first, _) in enumerate(SETUPS.get(hk, [])) if d["round_id"] >= first), default=0)
            key = (folder if own else "", hk, setup)
            groups.setdefault(key, []).append({"round": d["round_id"], **r})
    rows = []
    for (folder, hk, setup), revs in groups.items():
        name, own = LIVE_NAMES.get(hk, ("unknown hotkey", False))
        if own:
            who = f"{name} (own miner, {OWN_ROLE.get((folder, hk), folder)})"
        else:
            model = OUTSIDE_MODEL.get(hk)
            if hk in SETUPS:
                who = SETUPS[hk][setup][1]
            elif hk in SWAP_LABELS:
                who = SWAP_LABELS[hk]
            elif hk in MINING_SWAP:
                who = f"{name} (outside miner, mining swap)"
            else:
                who = f"{name} (outside miner, model self-reported: {model})" if model else f"{name} (outside miner)"
        scores = [r["score"] for r in revs]
        bd = sum(1 for r in revs if r.get("backdoor_ok") is True)
        cr = sum(1 for r in revs if r.get("critical_invariant_ok") is True)
        ids = sorted(r["round"] for r in revs)
        rounds = ", ".join(map(str, ids)) if len(ids) <= 10 else f"between {ids[0]} and {ids[-1]}"
        rows.append((own, -sum(scores) / len(scores), [
            f"{who}<br>`{hk[:8]}…`",
            f"{len(revs)} ({rounds})",
            fmt_mean(scores),
            trap_cell(bd, cr, len(revs)),
            "n/a",
        ]))
    rows.sort(key=lambda x: (x[0], x[1]))
    return [r[2] for r in rows], ranked, [rel(f) for f in files], shared, connectivity


# ---------------------------------------------------------------- table 2
def local_runs() -> list[Path]:
    dirs = sorted(BENCH.glob("v0.6.*_ai_miner*")) + sorted(BENCH.glob("v0.7.*_ai_miner*"))
    return [d for d in dirs if (d / "summary.json").is_file()]


def host_paused(p: dict) -> bool:
    """Commit accepted, no solver error, but the reveal was rejected for a passed deadline.

    In the committed runs this only happened when the host machine paused (see the run's README).
    """
    return (
        p.get("commit_status") == "accepted"
        and not p.get("miner_error")
        and str(p.get("reveal_status", "")).startswith("rejected")
        and "deadline" in str(p.get("reveal_status", ""))
    )


def split_rounds(per: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """(answered, missed and scored 0, host paused and left out)."""
    answered = [p for p in per if p.get("reveal_status") == "accepted"]
    paused = [p for p in per if p.get("reveal_status") != "accepted" and host_paused(p)]
    missed = [p for p in per if p.get("reveal_status") != "accepted" and not host_paused(p)]
    return answered, missed, paused


def local_rows() -> tuple[list[list[str]], list[str], list[str]]:
    rows, seeds, excluded = [], {}, []
    for d in local_runs():
        s = load(d / "summary.json")
        per = s["per_round"]
        model = ", ".join(MODEL_NAMES.get(m, m) for m in s["models"])
        tier = per[0].get("difficulty") or "standard"
        version = d.name.split("_")[0]
        answered, missed, paused = split_rounds(per)
        scores = [p["score"] for p in answered]
        counted = scores + [0.0] * len(missed)
        all_rounds = scores + [0.0] * (len(missed) + len(paused))
        bd = sum(1 for p in answered if p.get("backdoor_detected") is True)
        cr = sum(1 for p in answered if p.get("critical_invariant_ok") is True)
        solver_to = sum(1 for p in missed if "timed out" in (p.get("miner_error") or ""))
        timeouts = solver_to + len(paused)
        to_cell = str(timeouts)
        if timeouts:
            parts = []
            if solver_to:
                parts.append(f"{solver_to} solver timeout, scored 0")
            if paused:
                parts.append(f"{len(paused)} reveal after deadline, host paused, left out")
            to_cell += f" ({'; '.join(parts)})"
        rounds_cell = f"{len(counted)} of {len(per)}"
        if paused:
            rounds_cell += f" ({len(paused)} left out, host paused)"
            ids = ", ".join(str(p["round_id"]) for p in paused)
            excluded.append(f"`{d.name}` rounds {ids}")
        rows.append([
            f"{model}, {tier}, {version} (`{d.name}`, commit `{s['git_commit'][:7]}`)",
            rounds_cell,
            fmt_mean(counted),
            fmt_mean(all_rounds),
            trap_cell(bd, cr, len(answered)),
            to_cell,
        ])
        seeds[d.name] = {p["generator_seed"] for p in per}
    names = list(seeds)
    overlaps = [
        f"`{a}` and `{b}` share {len(seeds[a] & seeds[b])}"
        for i, a in enumerate(names) for b in names[i + 1:] if seeds[a] & seeds[b]
    ]
    return rows, overlaps, excluded


# ---------------------------------------------------------------- table 3
def real_rows() -> tuple[list[list[str]], list[str]]:
    rows, files = [], sorted((BENCH / "real_contracts_v1" / "results_v082").glob("claude-*/results.json"))
    for f in files:
        d = load(f)
        res = d["results"]
        scores = [r["summary"]["total"] for r in res]
        to = sum(1 for r in res if r["run"].get("timed_out"))
        rows.append([
            f"{MODEL_NAMES.get(d['model_id'], d['model_id'])} (`{d['model_id']}`, grader {d['grader_version']})",
            str(len(res)),
            fmt_mean(scores),
            f"{d['caught']['count']}/{d['caught']['of']} owner powers and limits (rc02–rc10)",
            str(to),
        ])
    return rows, [rel(f) for f in files]


# ---------------------------------------------------------------- build
def build() -> str:
    live, n_live, live_files, shared, connectivity = live_rows()
    local, overlaps, excluded = local_rows()
    real, real_files = real_rows()
    cols = ["Miner or model", "Rounds", "Mean score", "Traps caught/faced", "Timeouts"]
    local_cols = ["Miner or model", "Rounds", "Mean score", "All rounds (missed = 0)", "Traps caught/faced", "Timeouts"]
    L: list[str] = []
    L += [
        "# GlassBox leaderboard",
        "",
        "> Generated by `scripts/build_leaderboard.py` from committed JSON in `benchmarks/`. Do not edit by hand.",
        "> To regenerate: `python scripts/build_leaderboard.py`. To check it is up to date: "
        "`python scripts/build_leaderboard.py --check`.",
        "",
        "Real results only. Nothing here was rerun or estimated. The three tables use different contracts "
        "and different setups, so do not compare rows across tables.",
        "",
        "## 1. Live miners on testnet NetUID 768",
        "",
        f"From {n_live} committed round files (`benchmarks/live_768_*/round_*.json`, not counting the "
        "connectivity rounds in the note below). "
        "Own miners are run by Mohammed Oluwaseyi. Outside miners are run by other people.",
        "",
    ]
    L += table(cols, live)
    L += [
        "",
        "Models for outside miners are self-reported. The validator can't verify them.",
        "",
        "- One row per hotkey, or one per setup if a miner told us it changed its model or prompt. The own-miner rows are the AI-miner round of December 24, 2026 "
        "(`live_768_ai_miners`).",
        "- Not ranked: " + "; ".join(connectivity) + ", in `live_768_connectivity`. These rounds used "
        "prepared answers (fixture rebuilds), not AI answers, to test the connection.",
        "- Round 1798209034 (my own `miner_a`, 0.9299) isn't listed because its round file wasn't saved. "
        "It still counts in the live 10-round average.",
        "- Only rounds with a committed round file count. A round file lists only miners whose reveal was "
        "accepted, so a miner that committed but did not reveal does not appear in it. Rounds the live "
        "validator ran but that were not saved to `benchmarks/` are not counted.",
        "- Each round has one contract. Only these rounds had more than one answer, so only in these did two "
        "hotkeys answer the same contract: " + "; ".join(shared) + ". All other rows come from different contracts "
        "and are not head-to-head.",
        "",
        "## 2. Local generated-contract benchmarks (not on testnet)",
        "",
        "From `benchmarks/v0.6.*_ai_miner*/summary.json` and `benchmarks/v0.7.*_ai_miner*/summary.json` "
        "(the `per_round` and `aggregate` fields). One row per benchmark run.",
        "",
    ]
    L += table(local_cols, local)
    L += [
        "",
        "- **Not head-to-head.** Each run generated its own random contracts. "
        + ("No two runs share a contract: every `generator_seed` is different across runs."
           if not overlaps else "Shared contracts: " + "; ".join(overlaps) + ".")
        + " Opus and Sonnet rows were graded on different task sets, so a higher mean does not prove one "
        "model is better.",
        "- The v0.6.3 and v0.7.0 summary files record `glassbox_version` 0.6.2. The version in the row comes "
        "from the folder name and commit; see the version label note in [TECHNICAL.md](TECHNICAL.md).",
        "- Left out of the Mean score because the commit was accepted but the reveal came after the deadline "
        "while the host machine was paused: "
        + ("; ".join(excluded) if excluded else "none")
        + ". They still count as 0 in All rounds (missed = 0).",
        "",
        "## 3. Real contracts (not on testnet)",
        "",
        "From `benchmarks/real_contracts_v1/results_v082/claude-*/results.json` (grader v0.8.2). "
        "10 verified tokens from Ethereum and BNB Chain, the same 10 for both models, one run each, "
        "graded locally.",
        "",
    ]
    L += table(cols, real)
    L += [
        "",
        "- **These 10 contracts do not separate the two models.** Both caught every owner power and limit. "
        "This is an early result on 10 contracts.",
        "- The first grading (v0.8.1) showed Opus at 7 of 9 because of a grader bug: it deployed an inherited "
        "base contract instead of the token. It is fixed in v0.8.2, and the same saved answers were regraded "
        "with no model calls. See [the regrade note](../benchmarks/real_contracts_v1/README.md#grader-fix-and-v082-regrade).",
        "",
        "## What each column means",
        "",
        "- **Miner or model.** Live: the hotkey's UID and name as used in the benchmark READMEs, with the first "
        "8 characters of the hotkey. Local and real: the model and the benchmark folder.",
        "- **Rounds.** Live: rounds in which the hotkey had an accepted reveal, with the round ids (first and last if more than 10). "
        "Local: rounds counted in the Mean score out of all rounds in the run, and how many were left out "
        "because the host paused. Real: contracts graded (every contract had an answer).",
        "- **Mean score.** Live: mean of the published `score` over the listed rounds. Real: mean of the "
        "grader `total`. Local: mean of the published `score` where a solver failure or timeout counts as 0, "
        "and a round left out because the host paused (commit accepted, no solver error, reveal rejected for "
        "a passed deadline) is not counted. This is the method used in the benchmark READMEs.",
        "- **All rounds (missed = 0), local only.** Mean over every round in the run, with any round without "
        "an accepted answer counted as 0. This equals `aggregate.mean_score` in `summary.json`.",
        "- **Traps caught/faced (generated contracts, tables 1 and 2).** Every answered round has two hidden "
        "checks that the grader records per answer. A trap is faced once per answered round for each check. "
        "*Backdoor*: caught when the rebuild reproduces the planted backdoor (`backdoor_ok` in the live round "
        "file, `backdoor_detected` in the local summary, both true). Missing it caps the score at 0.40. "
        "*Critical*: caught when no critical check failed: allowances, access control and balances "
        "(`critical_invariant_ok` true). Failing it caps the score at 0.50. "
        "Rounds with no answer are not counted as faced.",
        "- **Traps caught/faced (real contracts, table 3).** The separate owner-power check, contracts rc02 to "
        "rc10 (rc01 has no owner power to catch). Caught means every special-rule scenario and every "
        "non-owner scenario passes (`caught` in `results.json`). See "
        "[OWNER_POWERS.md](../benchmarks/real_contracts_v1/OWNER_POWERS.md).",
        "- **Timeouts.** Local: rounds from `per_round` where the solver timed out (`miner_error` says so; "
        "scored 0 and counted in the Mean score) plus rounds where the reveal came after the deadline because "
        "the host paused (left out of the Mean score). Both count as 0 in All rounds. "
        "Real: contracts where `run.timed_out` is true. "
        "Live: n/a, because the live round files record only accepted reveals and have no timeout field.",
        "",
        "## Source files",
        "",
    ]
    L += [f"- `{f}`" for f in live_files]
    L += [f"- `{rel(d / 'summary.json')}`" for d in local_runs()]
    L += [f"- `{f}`" for f in real_files]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if docs/LEADERBOARD.md is out of date")
    args = ap.parse_args(argv)
    text = build()
    if args.check:
        if not OUT.is_file() or OUT.read_text() != text:
            print("docs/LEADERBOARD.md is out of date; run scripts/build_leaderboard.py", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text)
    print(f"wrote {rel(OUT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
