# Live NetUID 768: external miner rounds

On December 25, 2026, two independent outside miners completed hard-tier rounds on NetUID 768, scoring 0.3728 and 0.9550 on different contracts in separate rounds. Each was the only miner to finish its round.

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
