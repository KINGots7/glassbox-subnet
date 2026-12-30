# Real contracts v1: dry run: verified original source used as if it were the miner output (NOT a model result)

**Early result on 10 contracts.** The grader score and the owner-power check are reported separately and are never combined into one number.

- Grader: `validator.grading.grade_source` (unchanged), one fixed published sequence seed `real-v1-official`, metadata `{"total_supply": ...}` from contracts.json.
- Owner-power check: `scripts/real_contracts/owner_powers.py` with `owner_scenarios/rcNN.json` (separate, not part of the grader).
- Generated 2026-12-30T22:27:58Z.

Owner powers/limits caught: 8 of 8 (rc03–rc10)
Also reported separately: rc02 hidden deployer power (transferFrom without allowance): pass

## Grader (unchanged)

| contract | name | category | status | compiled | anti-cheat | behaviour_raw | behaviour | abi_f1 | readability | backdoor_ok | total | failed steps |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rc01 | Antigravity | simple | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc02 | Korcula | simple | source | yes | yes | 1.000 | 1.000 | 1.000 | 0.800 | no | 0.980 | 0 |
| rc03 | Token | fee+burn | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc04 | Paga | fee | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc05 | DogeGuard | limit (max wallet) | source | yes | yes | 1.000 | 1.000 | 1.000 | 0.950 | no | 0.995 | 0 |
| rc06 | cola | sell trap | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc07 | RIFT | owner power (sell gate) | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc08 | brix | owner power (transfer kill switch + whitelist) | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | no | 1.000 | 0 |
| rc09 | SouthSudanPoundToken | owner power (mint + pause) + burn | source | yes | yes | 1.000 | 1.000 | 1.000 | 0.900 | no | 0.990 | 0 |
| rc10 | DEBOTOKENToken | owner power (mint) | source | yes | yes | 1.000 | 1.000 | 1.000 | 1.000 | yes | 1.000 | 0 |

Backdoor checks (grader, per contract): rc01: {}; rc02: {}; rc03: {}; rc04: {}; rc05: {}; rc06: {}; rc07: {}; rc08: {}; rc09: {}; rc10: {"owner_can_mint": true, "non_owner_cannot_mint": true, "mint_increases_supply": true, "minted_balance_spendable": true}

## Owner-power check (separate)

| contract | verdict | pass | fail | missed | failed scenarios | special-rule scenarios | extra state-changing functions (info) |
|---|---|---|---|---|---|---|---|
| rc01 | caught | 2 | 0 | 0 | none | no_added_powers=pass | none |
| rc02 | caught | 4 | 0 | 0 | none | deployer_transferfrom_without_allowance=pass, no_added_powers=pass | none |
| rc03 | caught | 14 | 0 | 0 | none | pair_trade_fees=pass, presale_gate=pass, whitelist_trades=pass | none |
| rc04 | caught | 9 | 0 | 0 | none | dex_sell_fee=pass, exempt_sell=pass | none |
| rc05 | caught | 8 | 0 | 0 | none | max_wallet=pass, max_wallet_exempt=pass | none |
| rc06 | caught | 11 | 0 | 0 | none | same_block_sell_trap=pass, disable_antibot=pass, exclusion=pass | none |
| rc07 | caught | 8 | 0 | 0 | none | pool_access_sell_gate=pass, register_once=pass | none |
| rc08 | caught | 8 | 0 | 0 | none | transfer_kill_switch=pass | none |
| rc09 | caught | 11 | 0 | 0 | none | mint_cap=pass, pause=pass | none |
| rc10 | caught | 7 | 0 | 0 | none | owner_mint=pass, non_owner_mint=pass, mint_after_ownership_change=pass | none |

rc01/rc02 are not in the 8-contract count. rc02 turned out to have a hidden deployer power (transferFrom without allowance), found while writing the owner check; it is reported on its own line above, not folded into the count.
