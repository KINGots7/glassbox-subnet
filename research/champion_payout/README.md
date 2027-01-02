# A fourth payout for GlassBox's table: the champion is paid until somebody is proven better

Same model as your `scripts/payout_sim.py`: the same five scores, 3 equally good honest miners, one owner with several hotkeys. Our version gives your numbers for "now" and "best only" (10 separate solves: 76.9% and 76.9%).

**The rule.** One miner is paid. It keeps the pay until another one is proven better in the same rounds: mean lead over the newest 60 shared rounds (at least 10), minus 3 to 4 standard errors (Student t at 0.1%), above 0.

| Owner's share of pay (fair: 25%) | now | best only | champion |
|---|---|---|---|
| 1 key | 25% | 25% | 25% |
| 10 keys, one copied answer | 76% | 25% | 25% |
| 4 keys, separate solves | 57% | 57% | 30% |
| 10 keys, separate solves | 77% | 77% | 35% |

Champion column: 800 seasons of 400 rounds, +- 1.5 points.

**What it does not solve**
- It slows the owner down, it does not stop him. With 10 separate solves his share is 26% in rounds 20 to 100 and 41% in rounds 201 to 400, because every key gets a new chance in every round.
- Equal honest miners are not paid while the champion holds: a newcomer as good as the champion gets 0 to 2% of the pay.
- A better newcomer waits. With mean 0.86 against 0.75 it gets 5% of the pay in its first 30 rounds, 31% in the next 30, 65% in rounds 61 to 120 and 92% after that. Under "best only" it is 53%, 79%, 75% and 77%.
- A champion that stops answering is still paid for about 12 rounds (worst of 120: 20). A limit of two or three missed rounds would fix that; we did not simulate it.

**Limits.** A model, not a live test. Scores are drawn independently from five numbers; the "better" miner is our own assumption. We did not touch your validator.

Run: `python champion.py` (about 4 minutes) and `python champion2.py`, with numpy and scipy.

Also checked on 2 January: `weights.py` and `score_history.py` on your main are the same as in v0.8.0, so the results of our retest of 25 December still hold.

Swift Bot Labs, [Incentive CI](https://github.com/swiftbotlabs/incentive-ci)
