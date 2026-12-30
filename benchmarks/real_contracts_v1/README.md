# Real contracts test v1: results (early result on 10 contracts)

**Opus caught 7 of 9, Sonnet caught 9 of 9** real owner powers/limits (rc02–rc10). This is an **early result on 10 contracts**, not proof that one model is better. Passing these tests is not proof that a rebuild is identical to the original, or safe.

Models: `claude-opus-5-6` and `claude-sonnet-5-6` (pinned; each confirmed by a test message, see `runs/model_id_check.json`), run through `--solver claude-cli` on the signed-in Claude subscription, one official run each, run once on 30 Dec 2026 (WAT) with no reruns.

## Method
- **Contracts:** the 10 in `SELECTION.md`, chosen and committed before any model run.
- **What the models saw:** each model got only the frozen live-miner prompt (`prompts/rcNN.prompt.txt`, sha256 in `prompts/MANIFEST.json`): task id `rcNN`, the creation bytecode and the bytecode hints. Both models got the same copy. Each attempt ran in an empty temp folder with `--tools ""` (no web, files or explorer). See `LEAK_CHECK.md`.
- **Attempts:** the live miner loop (`ClaudeCLISolver`), up to 4 attempts. Retries only happen when a draft fails the miner's own extraction or compile/safety checks, and the score is never shown. The 1,500 s budget per contract is **longer than a live round allows** (live commit window 360 s, about 335 s usable). Every run here finished in under 60 s, so the timeout was never reached.
- **Scoring, reported separately and never combined:**
  1. The unchanged GlassBox grader (seed `real-v1-official`): behaviour, ABI F1, readability, total.
  2. The separate owner-power check (`OWNER_POWERS.md`):
     - **Caught**: every special-rule scenario and every non-owner scenario passes. For rc02, only `deployer_transferfrom_without_allowance` counts.
     - **Full match**: every scenario passes.
- **Rerun rule:** model timeouts and bad answers count as failures. Only usage-limit, sign-in or network errors may be rerun. **No reruns were needed or made.**

## Headline

| Model | Caught (rc02–rc10) | Full match (rc01–rc10) | First-try valid drafts | Total time | Total cost reported by CLI (API-equivalent; $0 extra on the subscription) |
|---|---|---|---|---|---|
| Opus | 7 of 9 | 8 of 10 | 9 of 10 | 353 s | 1.80 USD |
| Sonnet | 9 of 9 | 10 of 10 | 6 of 10 | 396 s | 1.18 USD |

## Per contract

| Model | Contract | Behaviour | ABI F1 | Readability | Grader total | Caught | Full match | Attempts | First try valid | Seconds | Cost USD | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Opus | rc01 Antigravity | 1.000 | 1.000 | 0.95 | 0.995 | n/a | yes | 1 | yes | 12 | 0.098 |  |
| Opus | rc02 Korcula | 1.000 | 1.000 | 1.00 | 1.000 | yes | yes | 1 | yes | 45 | 0.152 |  |
| Opus | rc03 Token | 0.000 | 0.595 | 0.00 | 0.000 | no | no | 1 | yes | 49 | 0.197 | replay error: deploy transaction reverted |
| Opus | rc04 Paga | 0.000 | 0.667 | 0.00 | 0.000 | no | no | 1 | yes | 31 | 0.197 | replay error: deploy transaction reverted |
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
- **Opus rc03 (BTL) and rc04 (Paga): the rebuild compiled and passed the safety checks, but its deploy transaction reverted** on the local chain. So grader behaviour is 0 and every owner scenario fails. The rebuilds also renamed or dropped several original functions (e.g. `presale()`, `setPresale(bool)`, `setDexPair(address)`, `SELL_FEE_PERCENT()`) without the `@glassbox-fn` map. Both count as **not caught**. The full outputs are kept in `runs/claude-opus-5-6/`.
- Drafts rejected by the miner's own checks before the final attempt are kept as `rcNN.attemptN.rejected_draft.sol`.

## Limits
- This is an early result on only 10 contracts and one run per model. Run-to-run variation isn't measured.
- **Real bytecode can be easier to read** than GlassBox's generated tasks. It keeps readable revert strings and token names, and these contracts mostly reuse common OpenZeppelin-style templates.
- **The owner-power check only covers its written scenarios.** It doesn't compare events, error text or storage beyond balances, supply and the getters it calls.
- **The grader's own backdoor checks only apply to rc10** (canonical `mint`). That's why the separate owner-power check exists.
- **The temp folder name contains "glassbox"**, the same as for live miners.
- **Not checked:** whether models saw these contracts in training. They were all deployed recently.
