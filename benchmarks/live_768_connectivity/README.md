# Live NetUID 768 connectivity checks — v0.6.2 fixture test, double-cubing bug found live

**Label: v0.6.2 fixture test, double-cubing bug found live.**

These two rounds are **FIXTURE connectivity tests** run against the live
Bittensor Testnet subnet **NetUID 768** (commit-reveal / timelocked weights
enabled), on GlassBox **v0.6.2**, repo commit **`cea860d`**. They are **not**
AI-miner results: both revealed sources are fixture rebuilds used to verify
live round serving, commit/reveal, grading, audit export and on-chain weight
submission end to end.

## Round 1 — single-hotkey fixture round

- File: `round_1798090710.json`
- Round id: `1798090710`
- Miner: the validator's own hotkey, **UID 0** (fixture rebuild)
- Score: **1.0000**
- Weights committed on-chain at block **8728909**, extrinsic id
  **`8728909-0006`**, extrinsic hash
  **`0xc721f61433d28868352f172f3d4c6a50c6271a03d4d736e350d22ba94be4a4df`**
  (`TimelockedWeightsCommitted`).
- The commit was later revealed automatically; on-chain weights:
  `{0: {0: 1.0}}`.
- Audit bundle: `ok: true`, **1** reveal with full source.

## Round 2 — two-miner fixture round (double-cubing bug observed)

- File: `round_1798091997.json`
- Round id: `1798091997`
- Task: public **MysteryToken** task
- Miners and scores:

  | UID | Miner hotkey | Fixture rebuild | Score |
  | --- | --- | --- | --- |
  | 1 | `5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk` | `HonestRebuild` | 1.0000 |
  | 2 | `5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47` | `MissingBackdoorRebuild` | 0.4000 |

- Printed table weights (the correct normalised score^3 weights):

  | UID | Weight |
  | --- | --- |
  | 1 | 0.939850 |
  | 2 | 0.060150 |

- **Bug found live:** `submit_weights` actually received
  `{1: 0.999737924701467, 2: 0.0002620752985329415}`. `serve_round` had
  already stored normalised score^3 weights in `result["weights"]`, and the
  validator CLI cubed them a second time (score^9). This is the
  **double-cubing bug**.
- Weights committed on-chain at block **8729017**, extrinsic id
  **`8729017-0006`**, extrinsic hash
  **`0x95f91d3abac7cdc354114fa43a2cbece132021eacc29b04065da26647bc6b8f6`**
  (`TimelockedWeightsCommitted`), scheduled reveal **08:12:45 WAT**.
- Audit bundle: `ok: true`, **2** reveals with full source.

## On-chain verification

Current on-chain check at **09:52 WAT on Dec 24, 2026** (block **8729842**):

- The `8729017` commit has revealed.
- Pending timelocked commits: **none**.
- On-chain weights:
  - validator 0 -> miner 1: `0.9997406639004149`
  - validator 0 -> miner 2: `0.00025933609958506224`

These are the double-cubed values from the buggy v0.6.2 submission path.

## Status in v0.6.3

The double-cubing bug is **fixed in v0.6.3**: already-normalised score^3
weights are now mapped directly to UIDs without a second cubing step. A
repeat two-miner round on the fixed code should submit approximately
**0.93985 / 0.06015** for UIDs 1 / 2.
