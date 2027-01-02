#!/usr/bin/env python3
"""Two champion-payout cases that Swift Bot Labs' champion2.py does not run.

One owner sends one copied answer from 1 or 4 hotkeys. The rule, scores and
settings are theirs (research/champion_payout/, unchanged): 800 seasons of 400
rounds, at least 10 shared rounds. Needs numpy and scipy; takes about a minute
plus the time champion2.py needs to load.

Saved output: research/champion_copies.txt
"""

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "research" / "champion_payout"))
with contextlib.redirect_stdout(io.StringIO()):  # importing champion2 runs its own cases first
    import champion2

for keys in (1, 4):
    share = champion2.go(keys, "copies", 0.001, 10)[:, 0]
    print(f"copies {keys} keys | owner {share.mean():.1%} +-{share.std() / champion2.N ** 0.5:.1%}")
