#!/usr/bin/env python3
"""Fetch, regrade and save newly answered live rounds from the GlassBox validator.

Usage (from the repo root):
    python scripts/save_answered_rounds.py            # save new answered rounds
    python scripts/save_answered_rounds.py --dry-run  # only show what would be saved

For every graded round in GET /rounds with at least one reveal whose
round_<id>.json is not yet in benchmarks/live_768_external_miner/, the script
downloads GET /round/<id>/audit and writes the bytes exactly as served.
Then it regrades every saved answer in those files with this checkout's grader
(benchmarks/v0.8.2_regrade/regrade_published.py) and exits 1 if any score differs.
It does not commit, and it does not edit the READMEs or the leaderboard.
After it runs: python scripts/build_leaderboard.py, then update the READMEs.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "benchmarks" / "live_768_external_miner"
DEFAULT_URL = "https://glassbox-validator-production.up.railway.app"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "glassbox-save-answered-rounds"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--validator-url", default=DEFAULT_URL)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = args.validator_url.rstrip("/")

    rounds = json.loads(get(f"{base}/rounds"))["rounds"]
    answered = [r for r in rounds if r.get("graded") and r.get("reveals", 0) > 0]
    new = [r for r in answered if not (DEST / f"round_{r['round_id']}.json").exists()]
    print(f"{len(rounds)} rounds listed, {len(answered)} answered, {len(new)} not saved yet")
    saved: list[Path] = []
    for r in new:
        rid = r["round_id"]
        raw = get(f"{base}/round/{rid}/audit")
        bundle = json.loads(raw)
        if int(bundle.get("round_id")) != int(rid) or not bundle.get("reveals"):
            print(f"round {rid}: audit missing or mismatched, skipped")
            continue
        who = ", ".join(f"{x['hotkey'][:8]}… {x.get('score')}" for x in bundle["reveals"])
        path = DEST / f"round_{rid}.json"
        if args.dry_run:
            print(f"round {rid}: would save ({who})")
            continue
        path.write_bytes(raw)
        saved.append(path)
        print(f"round {rid}: saved {path.relative_to(ROOT)} ({who})")
    if not saved:
        return 0

    cmd = [sys.executable, str(ROOT / "benchmarks" / "v0.8.2_regrade" / "regrade_published.py"),
           "--repo", str(ROOT), "--data", str(ROOT), "--out", str(ROOT / "regrade_new_rounds.json")]
    for p in saved:
        cmd += ["--live-audit", str(p)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    out = json.loads((ROOT / "regrade_new_rounds.json").read_text())
    (ROOT / "regrade_new_rounds.json").unlink()
    paths = {str(p.resolve()) for p in saved}
    recs = [x for x in out["records"] if x["label"] in paths]
    bad = [x for x in recs if not x["equal"]]
    for x in recs:
        new_total = x["new"]["total"] if x["new"] else None
        print(f"regrade {Path(x['label']).name} {x['hotkey'][:8]}… published={x['published']['score']} "
              f"regraded={new_total} match={x['equal']}")
    print(f"regraded {len(recs)} answer(s) on validator {out.get('validator_version')}, mismatches: {len(bad)}")
    if bad:
        print("Scores differ: check the saved files before committing.")
        return 1
    print("Next: python scripts/build_leaderboard.py, update the READMEs, then commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
