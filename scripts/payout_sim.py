"""Simulate one owner running several hotkeys against three equally good honest miners.

Payouts compared:
  now   weight follows (10-round average score) ** 3, as in v0.8.2
  cap   as "now", but the owner is paid for one hotkey only (one coldkey)
  best  only the hotkey with the best 10-round average is paid

Owner behaviour compared:
  copies    one solve, submitted from every hotkey with cosmetic edits
  separate  a separate solve for every hotkey, so N times the model cost

Scores are drawn from UID 7's first five live scores. This is a simple model,
not a live test: every miner has the same skill and answers every round.
"""
import random

POOL = [0.94, 0.40, 0.50, 0.955, 0.955]
HONEST, ROUNDS, TRIALS = 3, 10, 20_000


def average():
    # The tiny random term only breaks ties.
    return sum(random.choice(POOL) for _ in range(ROUNDS)) / ROUNDS + random.random() * 1e-6


def owner_share(behaviour, keys, payout):
    total = 0.0
    for _ in range(TRIALS):
        honest = [average() for _ in range(HONEST)]
        if behaviour == "copies":
            base = average()
            owner = [base + random.random() * 1e-6 for _ in range(keys)]
        else:
            owner = [average() for _ in range(keys)]
        if payout == "best":
            total += max(owner) > max(honest)
            continue
        paid = [max(owner)] if payout == "cap" else owner
        mine = sum(x**3 for x in paid)
        total += mine / (mine + sum(x**3 for x in honest))
    return total / TRIALS


if __name__ == "__main__":
    random.seed(7)
    print("Owner's share of pay against 3 equal honest miners (fair share 25%)")
    for behaviour in ("copies", "separate"):
        for keys in (1, 4, 10):
            row = "  ".join(f"{p} {owner_share(behaviour, keys, p):5.1%}" for p in ("now", "cap", "best"))
            print(f"{behaviour:9}{keys:3} keys  {row}")
