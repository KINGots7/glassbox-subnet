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


---

# v0.6.3 repeat two-miner fixture round (commit `6e52f35`) — before-and-after check

**Label: v0.6.3 fixture connectivity test, repeat of the morning two-miner
round on the fixed code.** This is **not** an AI-miner result: both revealed
sources are the same fixture rebuilds as this morning.

- Run: Dec 24, 2026, 11:10–11:18 WAT, from `/workspace/glassbox-v063`
  (branch `v0.6.3`, HEAD `6e52f35`), `glassbox.__file__` =
  `/workspace/glassbox-v063/glassbox/__init__.py` (package version 0.6.3),
  `/workspace/bittensor-venv/bin/python`.
- Same setup as the morning: live Bittensor Testnet **NetUID 768**,
  `--task creation` (public **MysteryToken**), validator hotkey `default`
  (UID 0), commit window 360 s, reveal window 60 s, no `--dry-run`.
  Miner A = `miner_a` (UID 1) `HonestRebuild`; miner B = `miner_b`
  (UID 2) `MissingBackdoorRebuild`.
- File: `round_1798107042.json` (round id `1798107042`)

| UID | Miner hotkey | Fixture rebuild | Score |
| --- | --- | --- | --- |
| 1 | `5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk` | `HonestRebuild` | 1.0000 |
| 2 | `5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47` | `MissingBackdoorRebuild` | 0.4000 |

- Both miners: commit accepted, reveal accepted.
- Printed table weights: UID 1 **0.939850**, UID 2 **0.060150**.
- `submit_weights` received (the "computed weights" line):
  `{1: 0.9398496240601504, 2: 0.060150375939849635}`. The double-cubing bug
  seen this morning (`0.999738 / 0.000262`) is **not** present.
- Weights committed on-chain at block **8730270** (11:17:48 WAT), extrinsic id
  **`8730270-0009`**, block hash
  `0xb8446af6a896ea9c266a5a22455ea5fd6c064d75742afa7a0f805b00bd36397f`,
  extrinsic hash
  **`0xdf592431d9ca765d72a937e6b1999e29b5da39e6d45ebabc7752da01dc88ca89`**
  (`TimelockedWeightsCommitted`, success=True), drand reveal round
  `35101986`, scheduled reveal **11:48:42 WAT**.
- Audit bundle: `ok: true`, **2** reveals with full source
  (UID 1: 2400 chars; UID 2: 1964 chars).

## On-chain reveal status (confirmed)

Earlier check at **11:43:45 WAT on Dec 24, 2026**, block **8730398** (before the reveal):

- On-chain weights still show this morning's values:
  validator 0 -> miner 1: `0.9997406639004149`,
  validator 0 -> miner 2: `0.00025933609958506224`.
- Pending timelocked commits: **1** (the `8730270` commit, reveal round
  `35101986`, reveals at 10:48:42 UTC = **11:48:42 WAT**).
- Polling ran every ~60–70 s from 11:19:30 WAT (block 8730277) to 11:43 WAT
  (block 8730395); no change.

### Reveal confirmed

Polling continued every ~40–45 s (`btcli query weights --netuid 768
--network test` and `btcli query timelocked-weight-commits`), from
11:45:51 WAT (block 8730409) to 11:49:45 WAT:

- 11:48:58 WAT, block **8730424**: still this morning's values, pending = 1.
- **11:49:45 WAT, block 8730428: revealed.** Pending timelocked commits:
  **0**. On-chain weights:
  - validator 0 -> miner 1 (UID 1): `0.9398528589252678`
  - validator 0 -> miner 2 (UID 2): `0.06014714107473218`
- Re-confirmed at **11:49:51 WAT**, block **8730430**: same weights,
  no pending timelocked commits.

The revealed on-chain weights match the submitted score^3 weights
(`0.939850 / 0.060150`) up to on-chain u16 quantisation. The
double-cubing bug from this morning (which left `0.99974 / 0.00026`
on-chain) is **fixed in v0.6.3**.

## Before and after

| Round | Code | Submitted weights (UID 1 / UID 2) | On-chain after reveal |
| --- | --- | --- | --- |
| Morning, `8729017-0006` | v0.6.2 `cea860d` | 0.999738 / 0.000262 (double-cubed) | 0.99974 / 0.00026 |
| Repeat, `8730270-0009` | v0.6.3 `6e52f35` | 0.939850 / 0.060150 | 0.93985 / 0.06015 (revealed, block 8730428) |
