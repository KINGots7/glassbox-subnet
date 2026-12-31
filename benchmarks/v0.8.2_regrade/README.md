# v0.8.2 regrade of every published answer

v0.8.2 changes which contract the grader deploys when an answer file has more than one. This regrade checks whether that changes any published score.

**Answers:** 69. These are the 68 published answers in `benchmarks/**/round_*.json` plus the live validator's one current audit (`/round/1798212681/audit`, read-only). That audit holds the same answer as `live_768_external_miner/round_1798212681.json`.

**Method:** `regrade_published.py` rebuilds each task and calls `grade_source`. I ran it on v0.8.1 (`main` 2a65bc5) and v0.8.2 (this branch).

## Result
- **All 69 are identical on v0.8.1 and v0.8.2.**
- **Every published answer has a single deployable contract**, so v0.8.2 picks the same contract as before.
- **Two v0.7.0 scores differ from today's grader** by the same amount on both v0.8.1 and v0.8.2. Both reproduce exactly on `2b047ba`, the code that graded them. All 6 of the 6 v0.7.0 bundles I checked there are equal (`out_2b047ba.json`). Both differences come from the same v0.7.1 test change, commit `7f7f42f`:
  - `v0.7.0_ai_miner_opus_hard/round_02.json`: published 0.5, today 0.955. In hard mode, `7f7f42f` draws the wallet-limit rule at random from the seed. For this seed it draws "after fee", so today's generator builds a different task bytecode. The answer matches that new task but failed the original one, which checked the limit before the fee.
  - `v0.7.0_ai_miner_sonnet_hard/round_08.json`: published 0.852663, today 0.855307. The task bytecode is the same. The difference comes from the hard-only burn-rule test steps that `7f7f42f` added.
- I confirmed both on today's code. I forced the v0.7.0 rules (wallet limit checked before the fee, burn computed after the fee) and turned off the new rule test steps. Both answers then gave their published scores exactly.
- The published v0.7.0 files and scores are kept unchanged.

## Files
- `regrade_published.py`: the regrade script.
- `out_v081.json` and `out_v082.json`: one record per answer, with the published and new values.
- `out_2b047ba.json`: the six v0.7.0 bundles regraded on the code that graded them.
- `live_audit_1798212681.json`: the live audit as fetched.
