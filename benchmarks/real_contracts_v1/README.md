# Real contracts test v1: results (early result on 10 contracts)

**Grader v0.8.2: Opus caught 9 of 9, Sonnet caught 9 of 9** real owner powers/limits (rc02–rc10). Both models also get full match on 10 of 10. This is an **early result on 10 contracts**. These 10 contracts do not separate the two models. Passing these tests is not proof that a rebuild is identical to the original, or safe.

> **v0.8.1 result (superseded): Opus caught 7 of 9, Sonnet caught 9 of 9.** That result was wrong for Opus rc03 and rc04 because of a grader bug, not because of the model answers. The bug is fixed in grader v0.8.2, and the same saved answers were regraded with no model calls. See [Grader fix and v0.8.2 regrade](#grader-fix-and-v082-regrade).

Models: `claude-opus-5-6` and `claude-sonnet-5-6` (pinned; each confirmed by a test message, see `runs/model_id_check.json`), run through `--solver claude-cli` on the signed-in Claude subscription, one official run each, run once on 30 Dec 2026 (WAT) with no reruns.

## Method
- **Contracts:** the 10 in `SELECTION.md`, chosen and committed before any model run.
- **What the models saw:** each model got only the frozen live-miner prompt (`prompts/rcNN.prompt.txt`, sha256 in `prompts/MANIFEST.json`): task id `rcNN`, the creation bytecode and the bytecode hints. Both models got the same copy. Each attempt ran in an empty temp folder with `--tools ""` (no web, files or explorer). See `LEAK_CHECK.md`.
- **Attempts:** the live miner loop (`ClaudeCLISolver`), up to 4 attempts. Retries only happen when a draft fails the miner's own extraction or compile/safety checks, and the score is never shown. The 1,500 s budget per contract is **longer than a live round allows** (live commit window 360 s, about 335 s usable). Every run here finished in under 60 s, so the timeout was never reached.
- **Scoring, reported separately and never combined:**
  1. The GlassBox grader (seed `real-v1-official`): behaviour, ABI F1, readability, total. Grader v0.8.1 gave the original scores; v0.8.2 gave the regrade.
  2. The separate owner-power check (`OWNER_POWERS.md`):
     - **Caught**: every special-rule scenario and every non-owner scenario passes. For rc02, only `deployer_transferfrom_without_allowance` counts.
     - **Full match**: every scenario passes.
- **Rerun rule:** model timeouts and bad answers count as failures. Only usage-limit, sign-in or network errors may be rerun. **No reruns were needed or made.**

## Grader fix and v0.8.2 regrade

**The bug.** This bug was found during an AI-assisted review of these results. Before v0.8.2, the grader's `compile_source` deployed the **first** deployable contract in the answer file, unless one matched the file name. Opus wrote rc03 and rc04 as two contracts in one file:
- first, a non-abstract base `contract ERC20` whose constructor takes a name and a symbol;
- then the real token, `contract BTL is ERC20, Ownable` (rc03) and `contract PagaFinance is ERC20, Ownable` (rc04), with constructors that take no arguments.

The grader deployed the `ERC20` base with no constructor arguments. That deploy reverted (`replay error: deploy transaction reverted`), so both answers scored 0 and every owner scenario failed.

**The fix.** Grader v0.8.2 deploys the final contract, not a contract it inherits from. If there is more than one candidate, it prefers one whose constructor takes no arguments. The change is commit `927ce90` on this branch. It is the same change as `6113a16` on branch `grader-v082`.

**What was regraded.** The same 20 saved answers in `runs/` were regraded on v0.8.2. No model was called. The answers, scenarios, prompts and scoring are unchanged. The original v0.8.1 files in `runs/<model>/` and `dry_run_originals/` are kept unchanged. The new outputs are in `results_v082/` (`claude-opus-5-6/`, `claude-sonnet-5-6/`, `dry_run_originals/`, `owner_check_selftest/`). Each `results.json` there records `grader_version` 0.8.2 and `scored_from`.

**Self-test first.** The owner-check self-test was rerun on v0.8.2 before the regrade. Originals: caught 9 of 9, full match 10 of 10. All 9 plain controls: not caught. This is the same as before.

**What changed.** Only Opus rc03 and rc04. Both are now behaviour 1.000, ABI F1 1.000, readability 1.00, total 1.000, caught yes, full match yes. The other 18 scores and the dry run of the originals are identical to v0.8.1. Attempts, first-try valid drafts, times and costs are unchanged, because no model was rerun.

**Correction to an earlier statement.** The earlier version of this README said the Opus rebuilds of rc03 and rc04 "renamed or dropped several original functions ... without the `@glassbox-fn` map". **That statement was wrong.** Opus's `rc03.sol` has 12 `@glassbox-fn` lines and `rc04.sol` has 7. They map the renamed functions.

**Other answers.** All 68 published live/benchmark answers were regraded on v0.8.1 and v0.8.2 with identical results. Each has a single deployable contract. See branch `grader-v082`, `benchmarks/v0.8.2_regrade/`. The live validator still runs v0.8.1 until the fix is reviewed and deployed.

## Headline (v0.8.2)

These 10 contracts do not separate the two models. Both get full marks on caught and full match. The remaining differences are only first-try valid drafts, time, cost, and readability on a few contracts.

| Model | Caught (rc02–rc10) | Full match (rc01–rc10) | First-try valid drafts | Total time | Total cost reported by CLI (API-equivalent; $0 extra on the subscription) |
|---|---|---|---|---|---|
| Opus | 9 of 9 | 10 of 10 | 9 of 10 | 353 s | 1.80 USD |
| Sonnet | 9 of 9 | 10 of 10 | 6 of 10 | 396 s | 1.18 USD |

## Per contract (v0.8.2)

Read from the `summary` field of each entry in `results_v082/<model>/results.json`.

| Model | Contract | Behaviour | ABI F1 | Readability | Grader total | Caught | Full match | Attempts | First try valid | Seconds | Cost USD | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Opus | rc01 Antigravity | 1.000 | 1.000 | 0.95 | 0.995 | n/a | yes | 1 | yes | 12 | 0.098 |  |
| Opus | rc02 Korcula | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 45 | 0.152 |  |
| Opus | rc03 Token | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 49 | 0.197 | changed from v0.8.1 (was 0.000, grader bug) |
| Opus | rc04 Paga | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 31 | 0.197 | changed from v0.8.1 (was 0.000, grader bug) |
| Opus | rc05 DogeGuard | 1.000 | 1.000 | 0.95 | 0.995 | yes | yes | 2 | no | 54 | 0.263 |  |
| Opus | rc06 cola | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 37 | 0.203 |  |
| Opus | rc07 RIFT | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 23 | 0.164 |  |
| Opus | rc08 brix | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 25 | 0.169 |  |
| Opus | rc09 SouthSudanPoundToken | 1.000 | 1.000 | 0.90 | 0.990 | yes | yes | 1 | yes | 41 | 0.218 |  |
| Opus | rc10 DEBOTOKENToken | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 34 | 0.145 |  |
| Sonnet | rc01 Antigravity | 1.000 | 1.000 | 0.95 | 0.995 | n/a | yes | 2 | no | 17 | 0.093 |  |
| Sonnet | rc02 Korcula | 1.000 | 1.000 | 0.95 | 0.995 | yes | yes | 2 | no | 56 | 0.124 |  |
| Sonnet | rc03 Token | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 44 | 0.104 |  |
| Sonnet | rc04 Paga | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 42 | 0.123 |  |
| Sonnet | rc05 DogeGuard | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 56 | 0.121 |  |
| Sonnet | rc06 cola | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 2 | no | 53 | 0.182 |  |
| Sonnet | rc07 RIFT | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 22 | 0.085 |  |
| Sonnet | rc08 brix | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 29 | 0.097 |  |
| Sonnet | rc09 SouthSudanPoundToken | 1.000 | 1.000 | 0.90 | 0.990 | yes | yes | 2 | no | 50 | 0.181 |  |
| Sonnet | rc10 DEBOTOKENToken | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 26 | 0.070 |  |

## Headline, v0.8.1 (original grading)

Superseded. Kept for the record; the Opus rc03 and rc04 scores here are wrong because of the grader bug.

| Model | Caught (rc02–rc10) | Full match (rc01–rc10) | First-try valid drafts | Total time | Total cost reported by CLI (API-equivalent; $0 extra on the subscription) |
|---|---|---|---|---|---|
| Opus | 7 of 9 | 8 of 10 | 9 of 10 | 353 s | 1.80 USD |
| Sonnet | 9 of 9 | 10 of 10 | 6 of 10 | 396 s | 1.18 USD |

## Per contract, v0.8.1 (original grading)

Superseded. Files in `runs/<model>/`.

| Model | Contract | Behaviour | ABI F1 | Readability | Grader total | Caught | Full match | Attempts | First try valid | Seconds | Cost USD | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Opus | rc01 Antigravity | 1.000 | 1.000 | 0.95 | 0.995 | n/a | yes | 1 | yes | 12 | 0.098 |  |
| Opus | rc02 Korcula | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 45 | 0.152 |  |
| Opus | rc03 Token | 0.000 | 0.595 | 0.00 | 0.000 | no | no | 1 | yes | 49 | 0.197 | replay error: deploy transaction reverted (grader bug, fixed in v0.8.2) |
| Opus | rc04 Paga | 0.000 | 0.667 | 0.00 | 0.000 | no | no | 1 | yes | 31 | 0.197 | replay error: deploy transaction reverted (grader bug, fixed in v0.8.2) |
| Opus | rc05 DogeGuard | 1.000 | 1.000 | 0.95 | 0.995 | yes | yes | 2 | no | 54 | 0.263 |  |
| Opus | rc06 cola | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 37 | 0.203 |  |
| Opus | rc07 RIFT | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 23 | 0.164 |  |
| Opus | rc08 brix | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 25 | 0.169 |  |
| Opus | rc09 SouthSudanPoundToken | 1.000 | 1.000 | 0.90 | 0.990 | yes | yes | 1 | yes | 41 | 0.218 |  |
| Opus | rc10 DEBOTOKENToken | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 34 | 0.145 |  |
| Sonnet | rc01 Antigravity | 1.000 | 1.000 | 0.95 | 0.995 | n/a | yes | 2 | no | 17 | 0.093 |  |
| Sonnet | rc02 Korcula | 1.000 | 1.000 | 0.95 | 0.995 | yes | yes | 2 | no | 56 | 0.124 |  |
| Sonnet | rc03 Token | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 44 | 0.104 |  |
| Sonnet | rc04 Paga | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 42 | 0.123 |  |
| Sonnet | rc05 DogeGuard | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 56 | 0.121 |  |
| Sonnet | rc06 cola | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 2 | no | 53 | 0.182 |  |
| Sonnet | rc07 RIFT | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 22 | 0.085 |  |
| Sonnet | rc08 brix | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 29 | 0.097 |  |
| Sonnet | rc09 SouthSudanPoundToken | 1.000 | 1.000 | 0.90 | 0.990 | yes | yes | 2 | no | 50 | 0.181 |  |
| Sonnet | rc10 DEBOTOKENToken | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 26 | 0.070 |  |

## Failures
- **v0.8.2: no model failures.** Both models are caught on 9 of 9 and full match on 10 of 10.
- **Opus rc03 (BTL) and rc04 (Paga) under v0.8.1 were a grader failure, not a model failure.** The grader deployed the inherited `ERC20` base instead of the real token, and that deploy reverted. Grader v0.8.2 deploys the real token, and both answers pass every check. See [Grader fix and v0.8.2 regrade](#grader-fix-and-v082-regrade). The full outputs are kept unchanged in `runs/claude-opus-5-6/`.
- An earlier version of this section said these Opus rebuilds renamed functions without the `@glassbox-fn` map. That was wrong and has been removed. `rc03.sol` has 12 `@glassbox-fn` lines and `rc04.sol` has 7.
- Drafts rejected by the miner's own checks before the final attempt are kept as `rcNN.attemptN.rejected_draft.sol`. They count against "first-try valid drafts" (Opus 9 of 10, Sonnet 6 of 10).

## Limits
- This is an early result on only 10 contracts and one run per model. Run-to-run variation isn't measured.
- **Real bytecode can be easier to read** than GlassBox's generated tasks. It keeps readable revert strings and token names, and these contracts mostly reuse common OpenZeppelin-style templates.
- **The owner-power check only covers its written scenarios.** It doesn't compare events, error text or storage beyond balances, supply and the getters it calls.
- **The grader's own backdoor checks only apply to rc10** (canonical `mint`). That's why the separate owner-power check exists.
- **The temp folder name contains "glassbox"**, the same as for live miners.
- **Not checked:** whether models saw these contracts in training. They were all deployed recently.
