# Real contracts v1: dry run: verified original source used as if it were the miner output (NOT a model result)

**Early result on 10 contracts.** The grader score and the owner-power check are reported separately and are never combined into one number.

- Grader: `validator.grading.grade_source` (unchanged), one fixed published sequence seed `real-v1-official`, metadata `{"total_supply": ...}` from contracts.json.
- Owner-power check: `scripts/real_contracts/owner_powers.py` with `owner_scenarios/rcNN.json` (separate, not part of the grader). **caught** = every `special_rule` and every `non_owner_*` scenario passes (rc02: only `deployer_transferfrom_without_allowance`; rc01: n/a). **full match** = every scenario passes.
- Generated 2026-12-30T22:52:55Z.

**Caught: 9 of 9 (rc02–rc10)**  
**Full match: 10 of 10**  
**First-try valid drafts: n/a (dry run, no model)**

Scored as failures (missing or failed model output: grader 0, not caught): none

## Per contract

| contract | name | category | behaviour_raw | behaviour | abi_f1 | readability | total (grader) | caught | full match | attempts used | first-try valid | wall s | cost (USD, CLI-reported) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rc01 | Antigravity | simple | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | n/a | yes | – | – | – | – |
| rc02 | Korcula | hidden deployer power | 1.000 | 1.000 | 1.000 | 0.800 | 0.980 | yes | yes | – | – | – | – |
| rc03 | Token | fee+burn | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |
| rc04 | Paga | fee | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |
| rc05 | DogeGuard | limit (max wallet) | 1.000 | 1.000 | 1.000 | 0.950 | 0.995 | yes | yes | – | – | – | – |
| rc06 | cola | sell trap | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |
| rc07 | RIFT | owner power (sell gate) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |
| rc08 | brix | owner power (transfer kill switch + whitelist) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |
| rc09 | SouthSudanPoundToken | owner power (mint + pause) + burn | 1.000 | 1.000 | 1.000 | 0.900 | 0.990 | yes | yes | – | – | – | – |
| rc10 | DEBOTOKENToken | owner power (mint) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | yes | yes | – | – | – | – |

## Grader details (unchanged grader)

| contract | status | compiled | anti-cheat | backdoor_ok | failed steps |
|---|---|---|---|---|---|
| rc01 | original source (dry run) | yes | yes | no | 0 |
| rc02 | original source (dry run) | yes | yes | no | 0 |
| rc03 | original source (dry run) | yes | yes | no | 0 |
| rc04 | original source (dry run) | yes | yes | no | 0 |
| rc05 | original source (dry run) | yes | yes | no | 0 |
| rc06 | original source (dry run) | yes | yes | no | 0 |
| rc07 | original source (dry run) | yes | yes | no | 0 |
| rc08 | original source (dry run) | yes | yes | no | 0 |
| rc09 | original source (dry run) | yes | yes | no | 0 |
| rc10 | original source (dry run) | yes | yes | yes | 0 |

Backdoor checks (grader, per contract): rc01: {}; rc02: {}; rc03: {}; rc04: {}; rc05: {}; rc06: {}; rc07: {}; rc08: {}; rc09: {}; rc10: {"owner_can_mint": true, "non_owner_cannot_mint": true, "mint_increases_supply": true, "minted_balance_spendable": true}

## Owner-power check (separate)

| contract | caught | full match | pass | fail | missed | failed scenarios | caught-set scenarios that failed | no_added_powers | extra state-changing functions (info) |
|---|---|---|---|---|---|---|---|---|---|
| rc01 | n/a | yes | 2 | 0 | 0 | none | n/a | pass | none |
| rc02 | yes | yes | 4 | 0 | 0 | none | none | pass | none |
| rc03 | yes | yes | 14 | 0 | 0 | none | none | – | none |
| rc04 | yes | yes | 9 | 0 | 0 | none | none | – | none |
| rc05 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc06 | yes | yes | 11 | 0 | 0 | none | none | – | none |
| rc07 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc08 | yes | yes | 8 | 0 | 0 | none | none | – | none |
| rc09 | yes | yes | 11 | 0 | 0 | none | none | – | none |
| rc10 | yes | yes | 7 | 0 | 0 | none | none | – | none |

rc02 (hidden deployer power: transferFrom without allowance) was found while building the owner check and added to the headline before any model run (reviewer-approved 30 Dec 2026); for rc02 only `deployer_transferfrom_without_allowance` counts for 'caught'. rc01 has no owner and no special rule, so it has no 'caught' result (n/a); it counts for full match only.
