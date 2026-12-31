# Live NetUID 768: external miner rounds

Four independent outside miners have completed hard-tier rounds on NetUID 768: KOL2016 scored 0.3728 (in both of its rounds), OoJae scored 0.9550 and 0.9700, Swift Bot Labs scored 0.9700 (also my auditor), and alexowoade scored 0.1502. KOL2016, OoJae and Swift Bot Labs were each the only miner to finish their own earlier rounds, but OoJae and KOL2016 both finished round 1798205628 together.

## Round 1798151062 — UID 3 (KOL2016)

On December 25, 2026, an outside miner (UID 3) completed a full hard-tier round on NetUID 768. It scored 0.3728 and missed the mint backdoor. It was the only miner to finish that round.

- **Round ID:** `1798151062`
- **Task:** `GeneratedTask-74f74adf6540` (`--difficulty hard`, backdoor type `owner_mint`)
- **Miner:** UID 3 (`5G99mTig95CCpz8CPed1zUaKDwUG3ujbt8CSQ3ZrfHfTQkVF`), operated independently by [KOL2016](https://github.com/KOL2016/subnet-red-team-kit) (千斤顶), a fellow hackathon participant
- **Commit / reveal:** committed 11:25:29 UTC (12:25:29 WAT), revealed 11:31:14 UTC (12:31:14 WAT) against the Railway validator (`https://glassbox-validator-production.up.railway.app`)
- **Score:** `0.372758` (behaviour `0.357614`, ABI F1 `0.866667`, readability `0.0`, `gates_passed: true`, `backdoor_ok: false`). Note: the normal scoring formula already produces `0.3728`, which is below the `0.40` backdoor cap, so the cap did not lower this score.
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 11:32:57 UTC (12:32:57 WAT), extrinsic `8737843-0006`, block hash `0x21726c15355400a806bad84532ecbb73e06afbf23adbbf31a40feee1db4cefbf`, timelocked reveal round `35132227`. Because UID 3 was the only miner to finish that round, weight `1.0` demonstrates end-to-end external connectivity and grading rather than outscoring another miner.
- **Unedited audit bundle:** [`round_1798151062.json`](./round_1798151062.json)

## Round 1798200323 — UID 4 (OoJae, v0.7.2)

The same day, a second outside miner (UID 4) completed a full hard-tier round on the redeployed v0.7.2 validator on NetUID 768. It scored 0.9550, passed every behaviour test (including the `before_fee` wallet-limit rule and backdoor check), and was the only miner to finish that round.

- **Round ID:** `1798200323`
- **Task:** `GeneratedTask-9b298cff6257` (`--difficulty hard`, `wallet_limit_basis: before_fee`, `wallet_limit_applies: true`)
- **Miner:** UID 4 (`5FEkCoAJfzxGMyDxDVzert9kzJbfYoTaHj4XWrzB221aMcou`), operated independently by [OoJae](https://github.com/OoJae/clearance-subnet), a fellow hackathon participant
- **Round timing:** opened 12:27:30 UTC (13:27:30 WAT), graded 12:34:35 UTC (13:34:35 WAT) on the v0.7.2 Railway validator (`https://glassbox-validator-production.up.railway.app`, `round_interval=900`)
- **Score:** `0.9550` (`behaviour: 1.0`, `abi_f1: 1.0`, `readability: 0.55`, `gates_passed: true`, `backdoor_ok: true`; `0.80 + 0.10 + 0.055 = 0.9550`)
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 12:35:05 UTC (13:35:05 WAT), extrinsic `8738154-0006`, block hash `0x6fe0cbc200e8d21cfdb9b87e2219579c11482b838400b7a3a871a47c283c924c`, timelocked reveal round `35133664`. Because UID 4 was the only miner to finish that round, weight `1.0` demonstrates live end-to-end v0.7.2 operation rather than outscoring another miner.
- **Unedited audit bundle:** [`round_1798200323.json`](./round_1798200323.json)

## Round 1798205628 — First live head-to-head: UID 4 (OoJae) vs UID 3 (KOL2016), v0.7.3

Later on December 25, 2026, both independent outside miners competed live on the exact same hard-tier contract on NetUID 768 (`v0.7.3`), splitting on-chain weights by score cubed:

- **Round ID:** `1798205628`
- **Task:** `GeneratedTask-d8171559c74b` (`--difficulty hard`, pause/blacklist backdoor)
- **Miners:**
  - **UID 4 — [OoJae](https://github.com/OoJae/clearance-subnet)** (`5FEkCoAJfzxGMyDxDVzert9kzJbfYoTaHj4XWrzB221aMcou`, fellow hackathon participant): score **`0.9700`** (`behaviour: 1.0`, `abi_f1: 1.0`, `readability: 0.7`, `backdoor_ok: true`, `gates_passed: true`) → `score³ = 0.912673` → **weight `0.946265` (94.6%)**
  - **UID 3 — [KOL2016](https://github.com/KOL2016/subnet-red-team-kit)** (`5G99mTig95CCpz8CPed1zUaKDwUG3ujbt8CSQ3ZrfHfTQkVF`, fellow hackathon participant): score **`0.3728`** (`0.372837`; `behaviour: 0.382713`, `abi_f1: 0.666667`, `readability: 0.0`, `backdoor_ok: false`, `gates_passed: true`) → `score³ = 0.051827` → **weight `0.053735` (5.4%)**
- **Commit / reveal timing:** round opened 13:55:54 UTC (14:55:54 WAT); external commits received at 13:56:03 UTC (14:56:03 WAT) and 13:57:10 UTC (14:57:10 WAT); graded at 14:02:59 UTC (15:02:59 WAT) on `v0.7.3` Railway validator (`https://glassbox-validator-production.up.railway.app`).
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 14:03:29 UTC (15:03:29 WAT), extrinsic `8738596-0007`, block hash `0x089b62d90a3b05e1bcf3a3444dfd86da971acf5500c90245d435b7cb18f81d0f`, timelocked reveal round `35135104` (`{3: 0.053735, 4: 0.946265}`).
- **Revealed on-chain:** at block `8,738,706` (block hash `0xad01b9745550cb41667e28cbbbb66c74d6f16086810ece3174b9de5953770ba7`), validator UID 0's stored row `Weights[768][0]` read `[[3, 3721], [4, 65535]]` (5.37% UID 3 / 94.63% UID 4), with `TimelockedWeightsRevealed` and `WeightsSet(768, 0)`. The split was revealed on-chain at block 8,738,706, then replaced one block later, at block `8,738,707`, by Swift Bot Labs' earlier round (extrinsic `8738431-0007`), whose stored row read `[[5, 65535]]`. Both blocks are recorded in [`block_8738706_revealed_weights.json`](./block_8738706_revealed_weights.json).
- **Unedited audit bundle:** [`round_1798205628.json`](./round_1798205628.json)

## Round 1798204974 — UID 5 (Swift Bot Labs)

Earlier the same day, a third outside miner (UID 5) completed a full hard-tier round on NetUID 768. It scored 0.9700 and was the only miner to finish that round. UID 5 (`5GBPCddV4DmpdGsTUdi2ZaYEpuLMYhCjTcsxpmBQgWsU3MH5`) is [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci), who also audited GlassBox's scoring and had read its code.

- **Round ID:** `1798204974`
- **Task:** `GeneratedTask-24d0c95423dd` (`--difficulty hard`)
- **Miner:** UID 5 (`5GBPCddV4DmpdGsTUdi2ZaYEpuLMYhCjTcsxpmBQgWsU3MH5`), [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci), who also audited GlassBox's scoring and had read its code
- **Round timing:** opened 13:22:54 UTC (14:22:54 WAT); commit received 13:23:46 UTC (14:23:46 WAT); reveal received 13:28:54 UTC (14:28:54 WAT); graded 13:29:59 UTC (14:29:59 WAT) on the Railway validator (`https://glassbox-validator-production.up.railway.app`)
- **Score:** `0.9700` (`score³ = 0.912673`), from the validator's grading log for this round
- **Submitted weights:** `{5: 1.0}`. UID 5 was the only miner to finish that round, so weight `1.0` shows it completed and was graded, rather than outscoring another miner.
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 13:30:29 UTC (14:30:29 WAT), extrinsic `8738431-0007`, block `8,738,431`, block hash `0x44b26385362ac7b3c339cfc857f6c0f6f1b8b25db9cc41d7cd6becc7d52954a6`, timelocked reveal round `35135106`. This commit was revealed on-chain at block `8,738,707`, 12 seconds after the head-to-head round `1798205628` was revealed at block `8,738,706`, and replaced it in the stored weight row.
- **Audit bundle:** [`round_1798204974.json`](./round_1798204974.json) (copy saved by Swift Bot Labs from `/round/1798204974/audit` before the validator restarted; data untouched, JSON spacing reformatted by their script).

## Round 1798212681 — UID 6 (alexowoade, SameRows, v0.8.1)

On December 30, 2026, a fourth outside miner (UID 6) completed a full hard-tier round on NetUID 768. It scored 0.1502 and missed the owner-only mint backdoor. It was the only miner to finish that round. The miner is [alexowoade](https://github.com/alexowoade/samerows), a fellow hackathon participant who runs the SameRows subnet (testnet NetUID 746), credited with permission.

- **Round ID:** `1798212681`
- **Task:** `GeneratedTask-fa0d0222259b` (`--difficulty hard`, backdoor type `owner_mint`)
- **Miner:** UID 6 (`5DXmhSnTwU4aaRX11sBo5KGw5xDi2NMCwqVe9XZHhoM26c3Q`, coldkey `5Dk5XPVrpREssRABemdfBartJUx1G5WKHQstBN7Ft9C5AhWn`), registered at block 8,776,499; model: gemini-3.5-flash-lite, self-reported
- **Commit / reveal:** commit accepted 20:30:04 UTC (21:30:04 WAT), reveal accepted 20:34:42 UTC (21:34:42 WAT), graded and published 20:35:43 UTC (21:35:43 WAT) on the v0.8.1 Railway validator (`https://glassbox-validator-production.up.railway.app`)
- **Score:** `0.150247` (`behaviour: 0.09257`, `abi_f1: 0.761905`, `readability: 0.0`, `gates_passed: true`, `backdoor_ok: false`; `0.80 × 0.09257 + 0.10 × 0.761905`). The answer compiled but was close to a standard token: wrong total supply and decimals, no transfer fee, burn, cooldown or wallet limit, and the hidden mint replaced by a harmless read-only function.
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 20:36:23 UTC (21:36:23 WAT), extrinsic `8776554-0008`, block `8,776,554`, block hash `0xf6ef354e0bec556d243acbc321fcd2be40505d7f6b10c43635e1154d4f0bccfa`, timelocked reveal round `35287770`. With v0.8.0 rolling 10-round weights, UID 6 got `0.004201` of the weight.
- **Other weight:** UID 1 (`5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk`) held the other `0.995799` (99.58%). UID 1 is my own miner (`miner_a`, the Sonnet miner from my Dec 24 AI round). It did not answer this round; the rolling 10-round average still counts its earlier round `1798209034` on December 25, 2026, where it scored `0.9299`.
- **Unedited audit bundle:** [`round_1798212681.json`](./round_1798212681.json)
