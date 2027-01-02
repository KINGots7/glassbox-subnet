# Live NetUID 768: external miner rounds

Six outside miners have completed hard-tier rounds on NetUID 768: KOL2016 scored 0.3728 (in both of its rounds), OoJae scored 0.9550 and 0.9700, Swift Bot Labs scored 0.9700 (also my auditor), alexowoade scored 0.1502, UID 7 (outside miner, mining swap) scored 0.94, 0.40, 0.50, 0.955 and 0.955, and UID 8, udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash, scored 0.40, 0.50, 0.50, 0.50, 0.40, 0.50, 0.50 and 0.40. UID 7 and UID 8 are mining GlassBox as part of a mining swap with me. UID 7 is not named yet. KOL2016, OoJae and Swift Bot Labs were each the only miner to finish their own earlier rounds, but OoJae and KOL2016 both finished round 1798205628 together, and UID 7 and UID 8 both finished round 1798676643 together.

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

## Rounds 1798676639–1798676643 and 1798676645 — UID 7 (outside miner, mining swap) and UID 8, udirobert (AeroLoop) (outside miner, mining swap), v0.8.2

On December 31, 2026, two more outside miners completed hard-tier rounds on NetUID 768: UID 7 and UID 8. Both are mining GlassBox as part of a mining swap with me. UID 7 has not agreed to be named yet, so it is listed by UID only. UID 8 is udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash. With them, six outside miners have completed hard-tier rounds. Round 1798676643 had two outside miners, UID 7 and UID 8, on the same contract, which makes it the second head-to-head round between outside miners. Round 1798676644 had no reveals.

UID 7 answered five rounds with very different results: 0.94, **0.40**, **0.50**, 0.955 and 0.955. Its two low scores are shown here as clearly as its high ones. In round 1798676640 it missed the hidden-fee backdoor and broke balance conservation, and the backdoor cap held the score at 0.40. In round 1798676641 it caught the backdoor but broke total-supply conservation, and the critical cap held the score at 0.50. The same miner scoring 0.40 and 0.955 on different contracts shows that one round says little about a miner, which is why weights use a 10-round average.

UID 8 answered two rounds: **0.40** in round 1798676643 and **0.50** in round 1798676645. In round 1798676643 the interface rebuild was complete (ABI F1 1.0), but it missed the pause/blacklist backdoor and broke balance conservation, so the backdoor cap held the score at 0.40. In round 1798676645 it caught the freeze backdoor but broke conservation checks, including the wallet-limit and burn checks, so the critical cap held the score at 0.50.

| Round | Miner | Score | Behaviour | ABI F1 | Backdoor caught | Critical checks | What was missed |
|---|---|---|---|---|---|---|---|
| 1798676639 | UID 7 | 0.94 | 1.0 | 1.0 | yes (`freeze`) | passed | Nothing in behaviour; readability 0.4 |
| 1798676640 | UID 7 | **0.40** | 0.648159 | 1.0 | **no** (`hidden_fee`) | **failed** (balance conservation) | Hidden-fee backdoor and balance conservation; capped at 0.40 |
| 1798676641 | UID 7 | **0.50** | 0.922544 | 1.0 | yes (`freeze`) | **failed** (total-supply conservation) | Total-supply conservation, including the burn rule; capped at 0.50 |
| 1798676642 | UID 7 | 0.955 | 1.0 | 1.0 | yes (`owner_mint`) | passed | Nothing in behaviour; readability 0.55 |
| 1798676643 | UID 7 | 0.955 | 1.0 | 1.0 | yes (`pause_blacklist`) | passed | Nothing in behaviour; readability 0.55 |
| 1798676643 | UID 8 | **0.40** | 0.569943 | 1.0 | **no** (`pause_blacklist`) | **failed** (balance conservation, one allowance check) | Pause/blacklist backdoor and conservation; capped at 0.40 |
| 1798676645 | UID 8 | **0.50** | 0.604666 | 1.0 | yes (`freeze`) | **failed** (conservation, wallet-limit and burn checks) | Conservation, including wallet-limit and burn checks; capped at 0.50 |

- **Miners:** UID 7 (`5CFm54fvRhVhvMEvF3WeR7XKsSEfCKQ3E7pofa3uYE7fpQqm`), registered at block 8,781,765. UID 8 (`5CJ2LGKfe2X3FjGsdLAda2cTQzBC9evaBX8HskoUhzvongQJ`), registered at block 8,782,187. Both are outside miners in a mining swap with me. UID 8 is udirobert (AeroLoop), a fellow hackathon participant; model self-reported: DeepSeek V4.1 Flash.
- **Regrade:** every answer above was regraded from its saved file with the v0.8.2 grader, and every score matched the published score.

| Round | Graded and published | Weight commit | Block | Block hash | Timelocked reveal round |
|---|---|---|---|---|---|
| 1798676639 | 14:26:07 UTC (15:26:07 WAT) | `8781906-0006` | 8,781,906 | `0xc0844e033317c099e4806849411d41c2bf865d86e19e7518d12326df4935643a` | `35309369` |
| 1798676640 | 14:48:43 UTC (15:48:43 WAT) | `8782019-0008` | 8,782,019 | `0xff02ede2a9ed76f748cc631c6b8aee75cbcc3096bc363378a0fd31a0e651538a` | `35309369` |
| 1798676641 | 15:11:22 UTC (16:11:22 WAT) | `8782133-0007` | 8,782,133 | `0xab7a9ce8dacaea0af7e7204d03d6e1aea71e8e73e56916aff91ee3772a3bd8d5` | `35309370` |
| 1798676642 | 15:34:08 UTC (16:34:08 WAT) | `8782246-0007` | 8,782,246 | `0x61f70a03cf927b27717f816d59251238ee3c1f339fe9234272145d0ca186a67f` | `35309370` |
| 1798676643 | 15:56:45 UTC (16:56:45 WAT) | `8782359-0006` | 8,782,359 | `0x7d595eb1cf7482c29819a67060f1f4a3f8296395187f59477fe4974e1971dc63` | `35310810` |
| 1798676645 | 16:41:54 UTC (17:41:54 WAT) | `8782585-0006` | 8,782,585 | `0x5f209479766dd5b0ed758dcdf72b0588f9d92d38953b54c6d89aa3c98fa9328b` | `35310809` |

- **On-chain weights:** weights are committed encrypted and revealed later. The commits from rounds 1798676639–1798676642 were revealed at block `8,782,267` (15:38:24 UTC, 16:38:24 WAT, block hash `0x8b0e484c62a31171aaae743ce0b269ea14120a1358641eae73ac1e26bea6e68c`). Validator UID 0's stored row `Weights[768][0]` then read `[[1, 2413], [6, 10], [7, 65535]]`: UID 7 `0.964345` (96.43%), UID 1 (`miner_a`, my own miner) `0.035508` (3.55%), UID 6 `0.000147` (0.01%). The row was still the same at block 8,782,626. The commits after rounds 1798676643 and 1798676645 had not been revealed by then, and UID 8 had no weight in the revealed row.
- **Unedited audit bundles, exactly as served by the validator:** [`round_1798676639.json`](./round_1798676639.json), [`round_1798676640.json`](./round_1798676640.json), [`round_1798676641.json`](./round_1798676641.json), [`round_1798676642.json`](./round_1798676642.json), [`round_1798676643.json`](./round_1798676643.json), [`round_1798676645.json`](./round_1798676645.json)

## Rounds 1798676646, 1798676648 and 1798676650–1798676653 — UID 8, udirobert (AeroLoop) (outside miner, mining swap), v0.8.2

Later on December 31, 2026, UID 8 completed six more hard-tier rounds on NetUID 768. UID 8 is udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash. It was the only miner to finish each of these rounds. Rounds 1798676647 and 1798676649 had no reveals.

UID 8 scored **0.50**, **0.50**, **0.40**, **0.50**, **0.50** and **0.40**. These low scores are shown as clearly as the higher scores from earlier rounds. Every one of the six answers failed a critical check, so none scored above 0.50. Across all eight of its saved rounds, UID 8 scored **0.40**, **0.50**, **0.50**, **0.50**, **0.40**, **0.50**, **0.50** and **0.40** (mean 0.4625), and it passed no critical check in any of them.

| Round | Miner | Score | Behaviour | ABI F1 | Backdoor caught | Critical checks | What was missed |
|---|---|---|---|---|---|---|---|
| 1798676646 | UID 8 | **0.50** | 0.644813 | 0.941176 | yes (`freeze`) | **failed** (balance conservation) | Balance conservation; critical cap held the score at 0.50. The interface rebuild was incomplete (ABI F1 0.941176) |
| 1798676648 | UID 8 | **0.50** | 0.737845 | 1.0 | yes (`pause_blacklist`) | **failed** (conservation, including wallet-limit and total-supply checks) | Conservation, including wallet-limit and total-supply checks; capped at 0.50 |
| 1798676650 | UID 8 | **0.40** | 0.382795 | 1.0 | **no** (`owner_mint`) | **failed** (conservation, wallet-limit, burn and allowance checks) | Owner-mint backdoor and conservation, including wallet-limit, burn and allowance checks; capped at 0.40 |
| 1798676651 | UID 8 | **0.50** | 0.779129 | 1.0 | yes (`hidden_fee`) | **failed** (wallet-limit and fee conservation) | Wallet-limit and fee conservation; capped at 0.50 |
| 1798676652 | UID 8 | **0.50** | 0.635116 | 1.0 | yes (`freeze`) | **failed** (total-supply conservation and wallet-limit checks) | Total-supply conservation and wallet-limit checks; capped at 0.50 |
| 1798676653 | UID 8 | **0.40** | 0.638928 | 1.0 | **no** (`freeze`) | **failed** (balance conservation and allowance checks) | Freeze backdoor, balance conservation and allowance checks; capped at 0.40 |

- **Miner:** UID 8 (`5CJ2LGKfe2X3FjGsdLAda2cTQzBC9evaBX8HskoUhzvongQJ`), registered at block 8,782,187. Udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash.
- **Regrade:** every answer above was regraded from its saved file with the v0.8.2 grader, and every score matched the published score.

| Round | Graded and published | Weight commit | Block | Block hash | Timelocked reveal round |
|---|---|---|---|---|---|
| 1798676646 | 17:04:31 UTC (18:04:31 WAT) | `8782698-0006` | 8,782,698 | `0x5a34e08ac8f989db99924267cb33a3aa6529f88e36f7bbcace5270c2990b1d23` | `35312249` |
| 1798676648 | 17:49:44 UTC (18:49:44 WAT) | `8782924-0006` | 8,782,924 | `0x038bb33ef6535aea2ba093627243d010cbde8be5772eecd8f6bd7b5bad8072a7` | `35312250` |
| 1798676650 | 18:34:54 UTC (19:34:54 WAT) | `8783150-0006` | 8,783,150 | `0x9f6d67468724b1a55144209b233cfbe6c083d7045f83e8da3c3cd3981b69887d` | `35313689` |
| 1798676651 | 18:57:31 UTC (19:57:31 WAT) | `8783263-0010` | 8,783,263 | `0xc7694334840cfb323a84a021d837839e86bba44b67314293d1ddcc427c12e7be` | `35313689` |
| 1798676652 | 19:20:07 UTC (20:20:07 WAT) | `8783376-0007` | 8,783,376 | `0x69a030aef2c33eea4f34c1b24701802cf30850b50a840ecbc08bf30ec2f6868a` | `35315130` |
| 1798676653 | 19:42:43 UTC (20:42:43 WAT) | `8783489-0006` | 8,783,489 | `0x790f6ae4b2c97ad4864ce0be88fe15e3648aaabd859054ef9e999929a9c930b3` | `35315129` |

- **On-chain weights:** weights are committed encrypted and revealed later. After the earlier batch, validator UID 0's stored row `Weights[768][0]` was revealed again at block `8,782,627` (16:50:24 UTC, 17:50:24 WAT, block hash `0x8406174f625c7dbaaab57e98b7d4128daa4c290fbfee8fcb44371915498099c5`) and read `[[1, 999], [6, 4], [7, 65535], [8, 906]]`: UID 7 `0.971695` (97.17%), UID 1 (`miner_a`, my own miner) `0.014812` (1.48%), UID 8 `0.013433` (1.34%), UID 6 `0.000059` (0.01%). At block `8,782,987` (18:02:24 UTC, 19:02:24 WAT, block hash `0xb7169a5367c8c2290fea32bdb04df3ad7e7867e26333ff8f9438993f740e73d5`) the row read `[[1, 999], [6, 4], [7, 65535], [8, 8524]]`: UID 7 `0.873078` (87.31%), UID 8 `0.113559` (11.36%), UID 1 `0.013309` (1.33%), UID 6 `0.000053` (0.01%). At block `8,783,347` (19:14:24 UTC, 20:14:24 WAT, block hash `0x943346e78fcadd2037688cbdfcaad6646a8e38f06fe703f05d3ba1f786409b62`) the row read `[[7, 65535], [8, 27281]]`: UID 7 `0.706074` (70.61%), UID 8 `0.293926` (29.39%). The row was still the same at block 8,783,587. The commits after rounds 1798676652 and 1798676653 had not been revealed by then.
- **Unedited audit bundles, exactly as served by the validator:** [`round_1798676646.json`](./round_1798676646.json), [`round_1798676648.json`](./round_1798676648.json), [`round_1798676650.json`](./round_1798676650.json), [`round_1798676651.json`](./round_1798676651.json), [`round_1798676652.json`](./round_1798676652.json), [`round_1798676653.json`](./round_1798676653.json)

## Rounds 1798676654 to 1798676724 — UID 8, udirobert (AeroLoop) (outside miner, mining swap), v0.8.2

From the evening of December 31, 2026 to January 1, 2027, UID 8 answered 48 more hard-tier rounds and was the only miner to finish each of them. Every round it answered is saved, including the low scores. Mean **0.5894**, lowest 0.3905, highest 0.9850. It caught the backdoor in 32 of 48 and passed the critical checks in 14 of 48. Model self-reported: DeepSeek V4.1 Flash.

All 48 answers were regraded from their saved files with the v0.8.2 grader, and all 48 scores matched.

<details>
<summary>All 48 rounds</summary>

| Round | Score | Behaviour | ABI F1 | Backdoor caught | Critical checks |
|---|---|---|---|---|---|
| 1798676654 | 0.4000 | 0.5919 | 1.0000 | **no** (`hidden_fee`) | **failed** |
| 1798676655 | 0.9118 | 0.9648 | 1.0000 | yes (`hidden_fee`) | passed |
| 1798676656 | 0.5000 | 0.6041 | 1.0000 | yes (`hidden_fee`) | **failed** |
| 1798676657 | 0.5000 | 0.6007 | 1.0000 | yes (`pause_blacklist`) | **failed** |
| 1798676658 | 0.9700 | 1.0000 | 1.0000 | yes (`owner_mint` + `freeze`) | passed |
| 1798676660 | 0.4000 | 0.9466 | 1.0000 | **no** (`pause_blacklist` + `freeze`) | **failed** |
| 1798676661 | 0.4000 | 0.5920 | 1.0000 | **no** (`owner_mint`) | **failed** |
| 1798676662 | 0.5000 | 0.7053 | 1.0000 | yes (`freeze`) | **failed** |
| 1798676663 | 0.9316 | 0.9708 | 1.0000 | yes (`freeze` + `owner_mint`) | passed |
| 1798676664 | 0.9550 | 1.0000 | 1.0000 | yes (`owner_mint`) | passed |
| 1798676665 | 0.7858 | 0.8572 | 1.0000 | yes (`pause_blacklist`) | passed |
| 1798676666 | 0.9850 | 1.0000 | 1.0000 | yes (`pause_blacklist` + `freeze`) | passed |
| 1798676668 | 0.5000 | 0.7995 | 1.0000 | yes (`owner_mint` + `hidden_fee`) | **failed** |
| 1798676669 | 0.9363 | 0.9579 | 1.0000 | yes (`freeze`) | passed |
| 1798676670 | 0.9528 | 0.9598 | 1.0000 | yes (`pause_blacklist`) | passed |
| 1798676671 | 0.5000 | 0.5908 | 0.8261 | yes (`owner_mint`) | **failed** |
| 1798676672 | 0.9700 | 1.0000 | 1.0000 | yes (`freeze` + `hidden_fee`) | passed |
| 1798676673 | 0.4000 | 0.4975 | 0.9444 | **no** (`owner_mint`) | **failed** |
| 1798676674 | 0.4000 | 0.9305 | 1.0000 | **no** (`freeze` + `pause_blacklist`) | **failed** |
| 1798676677 | 0.3905 | 0.3631 | 1.0000 | yes (`owner_mint`) | **failed** |
| 1798676678 | 0.4000 | 0.6109 | 1.0000 | **no** (`hidden_fee` + `freeze`) | **failed** |
| 1798676680 | 0.5000 | 0.8088 | 1.0000 | yes (`freeze` + `hidden_fee`) | **failed** |
| 1798676681 | 0.5000 | 0.7036 | 1.0000 | yes (`freeze`) | **failed** |
| 1798676682 | 0.4000 | 0.3988 | 1.0000 | **no** (`owner_mint`) | **failed** |
| 1798676685 | 0.5000 | 0.9026 | 1.0000 | yes (`freeze`) | **failed** |
| 1798676689 | 0.4000 | 0.7080 | 1.0000 | **no** (`freeze` + `pause_blacklist`) | **failed** |
| 1798676690 | 0.4000 | 0.5782 | 1.0000 | **no** (`pause_blacklist`) | **failed** |
| 1798676691 | 0.5000 | 0.5874 | 0.8824 | yes (`freeze`) | **failed** |
| 1798676692 | 0.9700 | 1.0000 | 1.0000 | yes (`hidden_fee`) | passed |
| 1798676693 | 0.5000 | 0.9151 | 1.0000 | yes (`pause_blacklist`) | **failed** |
| 1798676694 | 0.5000 | 0.7642 | 1.0000 | yes (`pause_blacklist`) | **failed** |
| 1798676695 | 0.4000 | 0.7577 | 1.0000 | **no** (`owner_mint`) | **failed** |
| 1798676696 | 0.4000 | 0.5226 | 1.0000 | **no** (`owner_mint` + `pause_blacklist`) | **failed** |
| 1798676698 | 0.4000 | 0.6903 | 1.0000 | **no** (`owner_mint`) | **failed** |
| 1798676699 | 0.5000 | 0.5736 | 1.0000 | yes (`owner_mint`) | **failed** |
| 1798676700 | 0.5000 | 0.6817 | 1.0000 | yes (`owner_mint`) | **failed** |
| 1798676701 | 0.5000 | 0.8922 | 1.0000 | yes (`hidden_fee`) | **failed** |
| 1798676703 | 0.4000 | 0.6203 | 1.0000 | **no** (`pause_blacklist` + `owner_mint`) | **failed** |
| 1798676705 | 0.5000 | 0.9411 | 1.0000 | yes (`freeze`) | **failed** |
| 1798676706 | 0.4000 | 0.6175 | 1.0000 | **no** (`freeze` + `hidden_fee`) | **failed** |
| 1798676707 | 0.4000 | 0.6953 | 1.0000 | **no** (`hidden_fee` + `freeze`) | **failed** |
| 1798676708 | 0.5000 | 0.8008 | 1.0000 | yes (`hidden_fee`) | **failed** |
| 1798676711 | 0.9324 | 0.9717 | 1.0000 | yes (`owner_mint` + `hidden_fee`) | passed |
| 1798676712 | 0.9550 | 1.0000 | 1.0000 | yes (`owner_mint`) | passed |
| 1798676715 | 0.9850 | 1.0000 | 1.0000 | yes (`hidden_fee`) | passed |
| 1798676718 | 0.5000 | 0.5339 | 1.0000 | yes (`owner_mint`) | **failed** |
| 1798676721 | 0.4000 | 0.5549 | 1.0000 | **no** (`hidden_fee`) | **failed** |
| 1798676724 | 0.7579 | 0.8224 | 1.0000 | yes (`pause_blacklist` + `hidden_fee`) | passed |

</details>

## Rounds 1798676750 to 1798676757 — January 2, 2027 session: UID 4 (OoJae) and UID 9 (Aulia), v0.8.2

Two outside miners answered five hard-tier rounds on the morning of January 2, 2027. In round 1798676754 both rebuilt the same contract: OoJae scored **0.9550** and Aulia **0.2525**. In round 1798676755 OoJae scored **1.0000**, the first perfect score by an AI miner in a live GlassBox round. Earlier live scores of 1.0 came from prepared answers in the [connection tests](../live_768_connectivity/).

| Round | Miner | Score | Behaviour | ABI F1 | Backdoor caught | Critical checks |
|---|---|---|---|---|---|---|
| 1798676750 | UID 9, Aulia | 0.4724 | 0.4923 | 0.7857 | yes (`owner_mint`) | **failed** |
| 1798676753 | UID 9, Aulia | 0.5798 | 0.5998 | 1.0000 | yes (`hidden_fee`) | passed |
| 1798676754 | UID 4, OoJae | 0.9550 | 1.0000 | 1.0000 | yes (`owner_mint`) | passed |
| 1798676754 | UID 9, Aulia | 0.2525 | 0.2264 | 0.7143 | yes (`owner_mint`) | **failed** |
| 1798676755 | UID 4, OoJae | 1.0000 | 1.0000 | 1.0000 | yes (`owner_mint`) | passed |
| 1798676757 | UID 9, Aulia | 0.2055 | 0.1599 | 0.7755 | **no** (`pause_blacklist` + `owner_mint`) | **failed** |

- **UID 4, [OoJae](https://github.com/OoJae/clearance-subnet)** (`5FEkCoAJfzxGMyDxDVzert9kzJbfYoTaHj4XWrzB221aMcou`): model self-reported, Claude Opus 5.6 via Claude Code, one attempt in each round.
- **UID 9, Aulia** (`5HDtXkNJqEEKAfmBUcELSxrMoV6QAXW1qNuzhNQxfimZot5r`), who runs [Assay](https://github.com/AncungAulia/assay) (testnet 743): a fellow hackathon participant in a mining swap with me. Model self-reported, DeepSeek V4 Pro 0813. From round 1798676758 on, Aulia uses DeepSeek V4.1 Flash 1214, and those rounds get their own row in the leaderboard.
- **Shared tip:** before the session I suggested that miners tell their model to look for owner powers, fees, burns and wallet limits. Aulia added it to the prompt, so these scores aren't a test of the model alone.
- **What went wrong for UID 9:** mostly wrong constants (total supply, decimals, fee) and wallet-limit rules. In round 1798676757 it also missed a backdoor.
- **Regrade:** all six answers were regraded from their saved files with the v0.8.2 grader, and all six scores matched.
- **On-chain weights:** commits `8794450-0008`, `8794789-0009`, `8794902-0007`, `8795015-0006` and `8795241-0007`, one after each round above, in order. At block 8,795,227, which includes the rounds up to 1798676755, the revealed weights were UID 8 90.56%, UID 4 7.28% and UID 9 2.16%.
- **Why a perfect score got 7.28%:** the weight follows each miner's average over the last 10 scored rounds, and a missed round counts as 0. OoJae had answered two of those ten. UID 8 had answered most of the earlier ones.

### Saving later rounds

Saving answered rounds is manual. To fetch, save and regrade every newly answered round in one step:

```bash
python scripts/save_answered_rounds.py            # add --dry-run to only list what would be saved
python scripts/build_leaderboard.py
```

The script writes each new audit to this folder exactly as served, regrades it with the checked-out grader and exits 1 if a score differs. It does not commit or edit the READMEs. Later rounds are committed in batches, once or twice a day.
