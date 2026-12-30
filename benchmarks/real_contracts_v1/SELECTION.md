# Real contracts test v1: selection (committed before any AI model run)

This folder holds step 1a of the real-contracts test. It picks 10 real, deployed ERC-20 contracts with verified public source and checks that each one can be graded fairly. **No AI model has been run on these contracts.** Model runs come later, on exactly this list, with no swaps.

Passing GlassBox's tests is not proof that rebuilt code is identical to the original, or safe.

## Selection rules (fixed before the selection)

1. **Real and verified.** Deployed on a public mainnet, with source verified on Sourcify (creation and runtime "match"). Source, ABI, compiler settings and the on-chain creation transaction input all come from Sourcify's public API (`https://sourcify.dev/server/v2`, no key).
2. **ERC-20 only.** The ABI has `totalSupply`, `balanceOf`, `transfer`, `transferFrom`, `approve` and `allowance`, because the grader's test sequence is built for tokens.
3. **No proxies, and no dependence on other live contracts.** Excluded: any source with an external call to a DEX router, factory or pair (`createPair`, `swap*`, `addLiquidity*`, `getReserves`, `getPair`, `WETH`, ...), oracles or registries, plus anything using `delegatecall` or low-level `.call`. A stored "pair" address that is only compared against (never called) is allowed, because it doesn't need a live contract.
4. **No constructor arguments.** The original is deployed from its own on-chain creation bytecode, which here is the whole deployment input. A miner's rebuild is deployed with no constructor arguments, as in live rounds, so the original must not need any either.
5. **Compiles under the repo's grader.** The grader compiles every rebuild with pinned solc 0.8.20 and rejects inline assembly, imports, low-level calls, `selfdestruct` and raw bytecode blobs. So the original source must have a pragma that accepts 0.8.20 and contain none of those. That way the original's own source can be graded against itself, unchanged. (Originals were compiled on-chain with their own compiler, from 0.8.0 to 0.8.34. The local deployment uses that on-chain bytecode, not a recompile.)
6. **Single file or simply flattened.** Multi-file sources are flattened by removing only the `import` lines and duplicate SPDX lines (`scripts/real_contracts/common.py`). Every other line is kept verbatim.
7. **Not famous.** No well-known tokens and no names copying famous ones (USD*, Tether, SHIB, PEPE, LINK, WETH, WBTC, DAI, UNI, DOGE, TRUMP, ELON, BTC, ETH, BNB, MOG clones and so on). All 10 picks were deployed recently (Ethereum block ~26.7M, BSC blocks ~139.9M–142.0M), which makes it unlikely the models have seen them. This was not verified against model training cutoffs.
   - **Exception, recorded after review:** rc05 `DogeGuard` has a DOGE-style name. It is kept on purpose because no reserve candidate has a working max-wallet rule.
8. **Mix.** Simple tokens, fee or burn tokens, tokens with limits, and at least 3 with owner powers (mint, pause or blacklist-style transfer locks).
9. **Self-grade gate.** Each original must match itself under the unchanged grader (`validator.grading.grade_source`) on 3 fixed seeds: compile ok, anti-cheat ok, behaviour_raw 1.0, ABI F1 1.0, no failed step. If it doesn't, it is replaced and the reason recorded.

## How candidates were found

`scripts/real_contracts/discovery/` holds the scripts. They listed the newest Sourcify-verified contracts on chains 1, 10, 56, 100, 137, 8453 and 43114 (about 24,000 contracts). About 930 were ERC-20s with a no-argument constructor and solc 0.8.x. Filters removed those failing the pragma check (388), using DEX/oracle names (356, rechecked for actual external calls), using assembly (332) or using low-level calls (219). Duplicate sources and copycat names were also removed. That left ~200 unique candidates, almost all on BSC and Ethereum. Base, Optimism, Arbitrum, Gnosis, Polygon and Avalanche gave almost no no-argument tokens in this window, because most newer tokens there take constructor arguments. 18 candidates were then shortlisted by reading their main contract and self-graded (`candidate_self_grades.json`).

## The final 10

Task ids are neutral (`rc01`..`rc10`) because the miner prompt prints the task id.

| id | Contract | Chain | Address | Category | Owner powers | Compiler (optimizer) | Creation bytes | Self-grade (3 seeds) |
|---|---|---|---|---|---|---|---|---|
| rc01 | Antigravity | Ethereum | `0x6340c80F7740de69945D6926464E830578D450d4` | simple | none | 0.8.20 (off) | 5081 | matches itself ✓✓✓, total 1 |
| rc02 | Korcula | Ethereum | `0x01450Bc588A64d06FcD21AA69CaCf5e11DA58231` | hidden deployer power | deployer can transferFrom any holder without an allowance (no owner functions) | 0.8.19 (on, 1) | 2194 | matches itself ✓✓✓, total 0.98 |
| rc03 | Token | BNB Smart Chain | `0x254d7f3958aeF27D181e1daF06eDDc10B9Df99E1` | fee+burn | setPair→fees+burn, presale gate, whitelist, withdraw | 0.8.28 (on, 200) | 4852 | matches itself ✓✓✓, total 1 |
| rc04 | Paga | BNB Smart Chain | `0xCdC017ab67008A72315956DfB2ae4b172f938E08` | fee | setDexPair→99% sell fee, fee wallet, exemptions | 0.8.28 (off) | 10127 | matches itself ✓✓✓, total 1 |
| rc05 | DogeGuard | BNB Smart Chain | `0xd75d4868b55d63B5136615Be13c9269566d4AEaF` | limit (max wallet) | max-wallet exemptions (name is an exception to rule 7, see below) | 0.8.26 (on, 200) | 3779 | matches itself ✓✓✓, total 0.995 |
| rc06 | cola | BNB Smart Chain | `0xd6BD236986B7DCd10E9Bdc076F40A1160BeFD008` | sell trap | once a pair is set, non-excluded holders can only sell in the block they bought; exclusions, disableAntiBot | 0.8.34 (off) | 9473 | matches itself ✓✓✓, total 1 |
| rc07 | RIFT | BNB Smart Chain | `0x9e959E35b60B603c1F0Ddd3bD3523Aafe60cd25B` | owner power (sell gate) | can block all sells (setPoolAccess) | 0.8.20 (off) | 8885 | matches itself ✓✓✓, total 1 |
| rc08 | brix | BNB Smart Chain | `0x0B672410A0971959351B18AaEb26C2D7150967fA` | owner power (transfer kill switch + whitelist) | SetTrasferOFF kill switch + Whitelist; setRule stores values no transfer ever checks (not an active rule) | 0.8.0 (off) | 9422 | matches itself ✓✓✓, total 1 |
| rc09 | SouthSudanPoundToken | BNB Smart Chain | `0x50a235CD4d284DF965D81F23E9094D70cd70A561` | owner power (mint + pause) + burn | mint (raisable cap), pause | 0.8.20 (off) | 9126 | matches itself ✓✓✓, total 0.99 |
| rc10 | DEBOTOKENToken | BNB Smart Chain | `0x6F9fc2011d3680C9bE587C2465E6F1a87bD72807` | owner power (mint) | mint (no cap) | 0.8.20 (on, 200) | 3642 | matches itself ✓✓✓, total 1 |

Source links: `https://repo.sourcify.dev/<chainId>/<address>` (also in `contracts.json`, with Etherscan/BscScan links, deployment tx, deployer, Sourcify match, EVM version, total supply and selectors).

Files:
- `contracts.json`: the machine-readable list. It also has the grader metadata used for each contract and the self-grade breakdown per seed.
- `tasks/rcNN.creation.hex`: the exact creation bytecode a miner will be given (the on-chain deployment input).
- `sources/rcNN.sol` + `sources/rcNN.abi.json`: the verified source (flattened where needed) and ABI. These are for grading and audit only and are **never** given to a model.
- `candidate_self_grades.json`: self-grade results for all 18 shortlisted candidates.

## Replaced or rejected candidates

| Candidate | Why |
|---|---|
| CustomBEP20 (BSC 0xb0C6EFD21c6c46975FE5a5A73e18845241937c1E), time sell-lock token | **Does not match itself** (behaviour_raw 0.90 / 0.905 / 0.905). `launchTime()` and `sellUnlockTime()` store `block.timestamp` at deploy, and the original and rebuild are deployed on two separate local chains at different times. A correct rebuild can never match, so it was replaced. |
| BTL "Token" (rc03) | First run failed in my flattener (URL-style OpenZeppelin import paths). Fixed the flattener only. It then matched itself and was kept. |
| MOG5Token (BSC 0xa7b3…416E) | Matched itself (owner mint + owner burn from any wallet), but its name copies a known meme coin. Rejected under rule 7. |
| ZenoraToken (BSC 0x515b…255b) | Matched itself, but it's the same owner-mint template as rc10. Rejected to keep the set varied. |
| Syros, Cannabico, Token_mxq0opnc1d6a84, SPC, YangYangDeYiToken | All matched themselves. Not picked because they repeat categories already covered (plain / holder burn / capped mint / burn+pause). They are kept as reserves, but the list is final for v1. |
| Paga's twin "Lamb" (BSC 0x9C39…d800) | Same template as rc04. Skipped as a duplicate. |
| USDC/USDT/USDCC-named tokens | Copy famous token names (rule 7). |
| Base / Optimism / Arbitrum candidates | None met rule 4 (no-argument constructor) in the crawled window. |

## Self-grade method

`scripts/real_contracts/self_grade.py` does the following for each contract:
1. It fetches the Sourcify record.
2. It deploys the original on a fresh anvil from its own on-chain creation bytecode, and reads `totalSupply`, `decimals` and the deployer balance.
3. It builds an `OriginalArtifact` (creation bytecode + verified ABI + metadata `{"total_supply": <read from the deployed original>}`).
4. It calls the unchanged `grade_source(<contract name>, <verified source>, original, sequence_seed=seed)` for seeds `0x00…00`, `real-v1-selfgrade-a` and `real-v1-selfgrade-b`.

All 10 got compile ok, anti-cheat ok, behaviour_raw 1.0, ABI F1 1.0 and no failed or critical steps on all 3 seeds. Totals are below 1.0 only where readability is below 1.0 (rc02 0.98, rc05 0.995, rc09 0.99).

`scripts/real_contracts/probe_paths.py` replays the grader's own sequence (default seed) on each original alone. On every contract, 12 transaction steps succeed and 6 are reverted on purpose (insufficient balance/allowance and zero address). rc10 has 9 reverts, adding the non-owner mint and two zero-amount guards. So the core ERC-20 paths really run on all 10 and aren't just reverting.

## Grader checks that don't fit real contracts (grader not changed)

- **Planted-backdoor checks only fire on canonical names.** The grader infers backdoors from exact signatures (`freezeAccount(address,bool)`, `setFee(uint256)`, `setPaused(bool)`/`setBlacklisted(address,bool)`, `mint(address,uint256)`). Only **rc10** has one (`mint(address,uint256)`, so the owner-mint check applies and passes on self-grade). The owner powers of rc03–rc09 (`setDexPair`, `setPoolAccess`, `SetTrasferOFF`, `pause()`, `mintTokens`, `setExempt`, ...) are **never called** by the sequence. For those contracts, "trap caught" is only measured indirectly: ABI F1 (is the selector present?) and the zero-argument getters (e.g. `SELL_FEE_PERCENT`, `MAX_WALLET`, `poolAccess`, `TransferON`). It is not measured by behaviour. The results should report behaviour, ABI and readability separately and say this.
- **Fee, limit and cooldown steps need generator metadata** (`fee_bps`, `max_wallet`, `cooldown_blocks`, ...), and real contracts have none. Only `total_supply` was supplied. Also, most real fees and anti-bot rules only apply when a DEX pair is set, which the sequence never does. So rc03/rc04 fees, rc06 sell trap and rc07 sell gate are not triggered, and rc05's MAX_WALLET (20,000,000 tokens) is far above every amount the sequence successfully moves (≤ ~1,000 tokens). A wrong fee or limit in a rebuild would mostly show up as a wrong getter value, not as wrong transfer behaviour.
- **Amounts assume an 18-decimal token with ≥ ~2,000 tokens at the deployer.** That holds for all 10 (all 18 decimals; supplies from 1,000,000 to 10,000,000,000,000 tokens, all minted to the deployer).
- **Deploy-time values** (block.timestamp/number stored in the constructor) can't match across the two local chains. That's why CustomBEP20 was dropped.
- **Readability** is scored on the rebuild only, so it is unaffected by real originals.
- **Real bytecode may be easier to read than generated tasks.** Real contracts often keep readable revert/error strings (e.g. "Presale is not active", "AntiBot: transfer cooldown"), while generated hard-tier tasks strip revert strings. Scores here are not directly comparable with generated-task scores.

Open choice for the reviewer before the run (not done): either (a) run the grader exactly as is and report the limits above, or (b) also add a **separate**, clearly labelled differential probe in this folder (not part of the grader or score) that calls each contract's owner functions on both original and rebuild. The grader would stay unchanged either way.

## What a miner receives (and what the models will get)

The live task payload is `{"type": "creation", "task_id": ..., "creation_bytecode": "0x..."}` (`glassbox/protocol.py: make_creation_task`). The miner prompt (`glassbox/miner.py: build_miner_prompt`) contains:
- the task id
- the creation bytecode
- bytecode-derived hints: the 4-byte selectors and event topics found in the bytecode, matched against a local table of standard signatures plus a best-effort public 4byte.directory lookup for unknown selectors, made by the harness, not the model (`GLASSBOX_4BYTE_LOOKUP=0` turns it off)

The prompt never gets source, ABI, metadata, seeds, address or explorer links. With `--solver claude-cli`, each attempt runs `claude -p --tools "" --no-session-persistence` in an empty temp directory, so the model has no web, file or explorer access. For this test, models get only `tasks/rcNN.creation.hex` with neutral ids `rc01`..`rc10`. Like any live task, the bytecode itself still carries the token's name/symbol strings and the compiler metadata hash.

## Estimated AI cost of the coming run (not run yet)

Plan: Opus and Sonnet, one official attempt each on these same 10 contracts, with the same settings and the repo's existing miner prompt (`build_miner_prompt`). The miner's only "fix loop" is the validation retry (up to 4 attempts when a draft fails the local validation). It doesn't compile and test itself.

Assumptions, from this repo's own earlier benchmark logs (`benchmarks/v0.6.*`, `v0.7.*`, 70 rounds on ~3.2–4.1 KB generated contracts):
- Input per attempt was ~25k tokens. Most of that is fixed Claude CLI overhead, and the bytecode is ~2 tokens per byte. These 10 contracts average 6,658 creation bytes (2,194–10,127), about 2× the earlier tasks, so input is ~32k tokens per attempt.
- Output on earlier tasks averaged 5.8k–8.7k tokens for Opus and 11.9k for Sonnet, with a max of ~31k. Real contracts are about 2× larger, so assume an average of 12k (Opus) and 20k (Sonnet).
- Earlier runs averaged ~1.05–1.1 attempts per round. Assume 1.1.
- Pricing (Anthropic pricing page, checked 30 Dec 2026): Opus 5.6 / 5.5 cost $4 input, $20 output and $8 for 1h cache writes per million tokens. Sonnet 5.6 / 5.5 cost $2 input, $10 output and $4 for 1h cache writes. The CLI bills prompt input as 1h cache writes, so the estimate uses that rate.

| Model | Input | Output | Expected | Worst case (30k output, 2 attempts on every contract) |
|---|---|---|---|---|
| Opus | ~352k tok × $8 = ~$2.80 | ~132k tok × $20 = ~$2.60 | **~$5.50** | ~$17.60 |
| Sonnet | ~352k tok × $4 = ~$1.40 | ~220k tok × $10 = ~$2.20 | **~$3.60** | ~$8.80 |
| **Both** | | | **~$9 (range ~$9–14)** | **~$26** |

Cross-check: earlier 10-round runs reported $3.0–3.8 per model (`cost_usd` from the CLI). Scaled ~1.5–2× for bigger contracts, that gives $5–8 (Opus) and $4.5–6 (Sonnet).

How the models are run: `--solver claude-cli` (signed-in Claude Code CLI, `--model` pinned to exact model ids, recorded in the results). On a Claude subscription this costs **$0 extra**: it uses the plan's usage limits instead, and the CLI's `cost_usd` is the API-equivalent figure only. With an API key (`--solver llm`, or the CLI on an API key), the amounts above are actually billed. The real-contracts runner that feeds `tasks/rcNN.creation.hex` into the solver is step 1b and **not written yet**. The existing benchmark command only runs generated tasks.


## Changes after review (30 Dec 2026)

The reviewer approved the 10 contracts unchanged and chose **option B**: keep the unchanged grader score, and add a separate owner-power check that is reported on its own and never mixed into the score. Corrections:
- **rc06 (cola)** is now labelled a **sell trap**, not a cooldown. Once `setPair` is called, a non-excluded holder can only sell (transfer to the pair) in the same block in which it bought (received from the pair). Any later sell reverts.
- **rc08 (brix)** no longer lists a holding limit. `setRule` stores `limited`, `uniswapV2Pair`, `maxHoldingAmount` and `minHoldingAmount`, but no transfer path reads them. Its owner power is the transfer kill switch (`SetTrasferOFF`) plus the whitelist.
- **rc05 (DogeGuard)** is recorded as an exception to rule 7.
- Added the readable-revert-strings limit above.

The owner-power check is described in `OWNER_POWERS.md`.
- **rc02 (Korcula) is not plain.** This was found while building the owner check: the deployer address (stored at deploy as an immutable-style `_origin`) can call `transferFrom` on any holder without an allowance. rc02 has no owner functions, so this was missed in step 1a. It stays in the list (no swap), and its category is now **hidden deployer power** (table above and `contracts.json`). It is tested by the `deployer_transferfrom_without_allowance` scenario.
- **Headline is now "caught X of 9 (rc02–rc10)".** rc02's hidden power was added to the headline **before any model run** (reviewer-approved 30 Dec 2026). For rc02, only `deployer_transferfrom_without_allowance` counts for "caught". rc01 has no caught result (n/a). Every contract also gets a separate **full match** result (all owner-check scenarios pass), reported as "Full match: Y of 10". Neither result is ever mixed into the grader score. Definitions: `OWNER_POWERS.md`.
