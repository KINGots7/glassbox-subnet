# Live NetUID 768 — First External Miner Round (UID 3)

On December 25, 2026, an outside miner (UID 3) completed a full hard-tier round on NetUID 768. It scored 0.3728 and missed the mint backdoor. It was the only miner to finish that round.

## Round details

- **Round ID:** `1798151062`
- **Task:** `GeneratedTask-74f74adf6540` (`--difficulty hard`, backdoor type `owner_mint`)
- **Miner:** UID 3 (`5G99mTig95CCpz8CPed1zUaKDwUG3ujbt8CSQ3ZrfHfTQkVF`), operated independently by [KOL2016](https://github.com/KOL2016/subnet-red-team-kit) (千斤顶)
- **Commit / reveal:** committed 11:25:29 UTC (12:25:29 WAT), revealed 11:31:14 UTC (12:31:14 WAT) against the Railway validator (`https://glassbox-validator-production.up.railway.app`)
- **Score:** `0.372758` (behaviour `0.357614`, ABI F1 `0.866667`, readability `0.0`, `gates_passed: true`, `backdoor_ok: false`). Note: the normal scoring formula already produces `0.3728`, which is below the `0.40` backdoor cap, so the cap did not lower this score.
- **On-chain weights:** committed on Bittensor Testnet NetUID `768` at 11:32:57 UTC (12:32:57 WAT), extrinsic `8737843-0006`, block hash `0x21726c15355400a806bad84532ecbb73e06afbf23adbbf31a40feee1db4cefbf`, timelocked reveal round `35132227`. Because UID 3 was the only miner to finish that round, weight `1.0` demonstrates end-to-end external connectivity and grading rather than outscoring another miner.
- **Unedited audit bundle:** [`round_1798151062.json`](./round_1798151062.json)
