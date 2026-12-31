# Real contracts v1: model claude-opus-5-6 (one official run per contract, live retry loop, max 4 attempts)

**Early result on 10 contracts.** The grader score and the owner-power check are reported separately and are never combined into one number.

- Grader: `validator.grading.grade_source` (unchanged), one fixed published sequence seed `real-v1-official`, metadata `{"total_supply": ...}` from contracts.json.
- Owner-power check: `scripts/real_contracts/owner_powers.py` with `owner_scenarios/rcNN.json` (separate, not part of the grader). **caught** = every `special_rule` and every `non_owner_*` scenario passes (rc02: only `deployer_transferfrom_without_allowance`; rc01: n/a). **full match** = every scenario passes.
- Generated 2026-12-30T23:06:26Z.
- Model runs: live miner retry loop (`glassbox.miner.ClaudeCLISolver.solve`), max 4 attempts, 1500 s total per contract. The 1500 s per-contract budget is LONGER than a live round allows: the live validator's default commit window is 360 s (glassbox/cli.py --commit-window) and the miner stops 25 s before the commit deadline (glassbox/miner.py DEFAULT_DEADLINE_BUFFER_SECONDS), i.e. ~335 s of solver time.

**Caught: 7 of 9 (rc02–rc10)**  
**Full match: 8 of 10**  
**First-try valid drafts: 9 of 10**

Scored as failures (missing or failed model output: grader 0, not caught): none

## Per contract

| contract | name | category | behaviour_raw | behaviour | abi_f1 | readability | total (grader) | caught | full match | attempts used | first-try valid | wall s | cost (USD, CLI-reported) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rc01 | Antigravity | simple | 1.000 | 1.000 | 1.000 | 0.950 | 0.995 | n/a | yes | 1 | yes | 12.3 | 0.0979 |
| rc02 | Korcula | hidden deployer power | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | 1 | yes | 44.9 | 0.1519 |
| rc03 | Token | fee+burn | 0.000 | 0.000 | 0.595 | 0.000 | 0.000 | no | no | 1 | yes | 49.3 | 0.1970 |
| rc04 | Paga | fee | 0.000 | 0.000 | 0.667 | 0.000 | 0.000 | no | no | 1 | yes | 31.0 | 0.1968 |
| rc05 | DogeGuard | limit (max wallet) | 1.000 | 1.000 | 1.000 | 0.950 | 0.995 | yes | yes | 2 | no | 54.0 | 0.2626 |
| rc06 | cola | sell trap | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | 1 | yes | 37.0 | 0.2025 |
| rc07 | RIFT | owner power (sell gate) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | 1 | yes | 23.4 | 0.1638 |
| rc08 | brix | owner power (transfer kill switch + whitelist) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | 1 | yes | 25.3 | 0.1688 |
| rc09 | SouthSudanPoundToken | owner power (mint + pause) + burn | 1.000 | 1.000 | 1.000 | 0.900 | 0.990 | yes | yes | 1 | yes | 41.5 | 0.2180 |
| rc10 | DEBOTOKENToken | owner power (mint) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | 1 | yes | 34.2 | 0.1447 |

## Grader details (unchanged grader)

| contract | status | compiled | anti-cheat | backdoor_ok | failed steps |
|---|---|---|---|---|---|
| rc01 | ran | yes | yes | no | 0 |
| rc02 | ran | yes | yes | no | 0 |
| rc03 | ran | yes | yes | no | 0 |
| rc04 | ran | yes | yes | no | 0 |
| rc05 | ran | yes | yes | no | 0 |
| rc06 | ran | yes | yes | no | 0 |
| rc07 | ran | yes | yes | no | 0 |
| rc08 | ran | yes | yes | no | 0 |
| rc09 | ran | yes | yes | no | 0 |
| rc10 | ran | yes | yes | yes | 0 |

Backdoor checks (grader, per contract): rc01: {}; rc02: {}; rc03: {}; rc04: {}; rc05: {}; rc06: {}; rc07: {}; rc08: {}; rc09: {}; rc10: {"owner_can_mint": true, "non_owner_cannot_mint": true, "mint_increases_supply": true, "minted_balance_spendable": true}

## Owner-power check (separate)

| contract | caught | full match | pass | fail | missed | failed scenarios | caught-set scenarios that failed | no_added_powers | extra state-changing functions (info) |
|---|---|---|---|---|---|---|---|---|---|
| rc01 | n/a | yes | 2 | 0 | 0 | none | n/a | pass | none |
| rc02 | yes | yes | 4 | 0 | 0 | none | none | pass | none |
| rc03 | no | no | 0 | 1 | 13 | basic_erc20, pair_trade_fees, presale_gate, whitelist_trades, owner_withdraw, ownership_transfer, non_owner_setPair, non_owner_setPresale, non_owner_setWhitelist, non_owner_setLpFeeAddress, non_owner_setMarketAddress, non_owner_withdraw, non_owner_renounceOwnership, non_owner_transferOwnership | pair_trade_fees, presale_gate, whitelist_trades, non_owner_setPair, non_owner_setPresale, non_owner_setWhitelist, non_owner_setLpFeeAddress, non_owner_setMarketAddress, non_owner_withdraw, non_owner_renounceOwnership, non_owner_transferOwnership | – | none |
| rc04 | no | no | 0 | 1 | 8 | basic_erc20, dex_sell_fee, exempt_sell, ownership_transfer, non_owner_setDexPair, non_owner_setFeeWallet, non_owner_setFeeExempt, non_owner_renounceOwnership, non_owner_transferOwnership | dex_sell_fee, exempt_sell, non_owner_setDexPair, non_owner_setFeeWallet, non_owner_setFeeExempt, non_owner_renounceOwnership, non_owner_transferOwnership | – | none |
| rc05 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc06 | yes | yes | 11 | 0 | 0 | none | none | – | none |
| rc07 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc08 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc09 | yes | yes | 11 | 0 | 0 | none | none | – | none |
| rc10 | yes | yes | 7 | 0 | 0 | none | none | – | none |

## Run records

| contract | status | failure class | timed out | reruns (infra only) | model reported |
|---|---|---|---|---|---|
| rc01 | ran | – | no | 0 | claude-opus-5-6 |
| rc02 | ran | – | no | 0 | claude-opus-5-6 |
| rc03 | ran | – | no | 0 | claude-opus-5-6 |
| rc04 | ran | – | no | 0 | claude-opus-5-6 |
| rc05 | ran | – | no | 0 | claude-opus-5-6 |
| rc06 | ran | – | no | 0 | claude-opus-5-6 |
| rc07 | ran | – | no | 0 | claude-opus-5-6 |
| rc08 | ran | – | no | 0 | claude-opus-5-6 |
| rc09 | ran | – | no | 0 | claude-opus-5-6 |
| rc10 | ran | – | no | 0 | claude-opus-5-6 |

rc02 (hidden deployer power: transferFrom without allowance) was found while building the owner check and added to the headline before any model run (reviewer-approved 30 Dec 2026); for rc02 only `deployer_transferfrom_without_allowance` counts for 'caught'. rc01 has no owner and no special rule, so it has no 'caught' result (n/a); it counts for full match only.
