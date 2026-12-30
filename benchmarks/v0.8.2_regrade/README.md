# v0.8.2 regrade of every published answer

**Why:** v0.8.2 changes how the grader chooses which contract to deploy when an answer file contains more than one contract. Before v0.8.2 it took the first contract that could be deployed, unless one matched the file name. This regrade checks whether that change alters any published score.

**Answers checked:** 68 published answers. These are all reveals with a score and a source in `benchmarks/**/round_*.json`: 13 from live NetUID 768 rounds and 55 from AI-miner benchmarks. I also fetched the live validator's current audit (`/round/1798212681/audit`, read-only) and regraded it, which makes 69 records. The live validator's `/rounds` endpoint lists 340 rounds, but only that one has a reveal, and it is the same answer as `live_768_external_miner/round_1798212681.json`.

**Method:** `regrade_published.py` rebuilds each task the way the live validator does, with `generate_task(generator_seed, sequence_seed, difficulty)`, or uses the MysteryToken fixture with the published sequence seed. It then calls `grade_source(task_id, source, original, sequence_seed=…)`. I ran it on two checkouts: v0.8.1 (`main` 2a65bc5) and v0.8.2 (this branch).

## Result
- **v0.8.1 against v0.8.2: all 69 records are identical.** Total, behaviour, ABI F1, readability, backdoor result, critical-invariant result and the deployed contract name all match.
- **Every published answer has exactly one deployable contract**, so the v0.8.2 selection always picks the same contract as before.
- **Against the published scores, 67 of 69 match exactly** (within 2e-6) on both checkouts. The other 2 are AI-miner benchmarks graded with the v0.7.0 development code at `2b047ba`, and they differ by the same amount on v0.8.1 and v0.8.2:
  - `v0.7.0_ai_miner_opus_hard/round_02.json`: published 0.5, today's grader 0.955. The task bytecode rebuilt by today's generator also differs from the published bytecode.
  - `v0.7.0_ai_miner_sonnet_hard/round_08.json`: published 0.852663, today's grader 0.855307.
  - When regraded on `2b047ba`, the code that produced them, both reproduce exactly. So do the other four v0.7.0 bundles whose task bytecode no longer rebuilds identically (6 of 6 equal; `out_2b047ba.json`).
  - **These 2 differences come from grader changes after v0.7.0, not from v0.8.2.**

## Files
- `regrade_published.py`: the regrade script.
- `out_v081.json` and `out_v082.json`: one record per answer, with the published and new values.
- `out_2b047ba.json`: the six v0.7.0 bundles regraded on the code that produced them.
- `live_audit_1798212681.json`: the live audit as fetched.
