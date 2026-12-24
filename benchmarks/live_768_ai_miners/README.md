# Live NetUID 768 — first live AI-miner round, one contract

**Label: first live AI-miner round, one contract.**

This is the first GlassBox round on the live Bittensor Testnet subnet
**NetUID 768** in which both miners were real AI solvers (the signed-in
Claude Code CLI), solving the same freshly generated private contract.
Because it is **one contract**, it shows that AI miners can run on-chain
end to end; it **cannot** show which model is better overall.

The published contract rebuilds exactly from its seed, so anyone can check the task.

## Pre-committed miner assignment (logged before launch, 13:41:02 WAT)

| UID | Miner hotkey | Hotkey name | Model |
| --- | --- | --- | --- |
| 1 | `5FnA5rLsr3izXoyffbkpGBbbq2oVGSBwEzx2Ys8oGmMEBPpk` | `miner_a` | **Sonnet** (`--claude-model sonnet`) |
| 2 | `5HgP5na2PUgm2HJgLU8axzVHKcGr9H4fp9NRWBnJYPsQVd47` | `miner_b` | **Opus** (`--claude-model opus`) |

It was decided before the round that the result would be published whatever
happened (timeout, tie, either model winning), with no rerun unless the
validator itself broke. Nothing broke and the round was run once.

## Setup

- Run: Dec 24, 2026, 13:41:04–13:48:52 WAT, from `/workspace/glassbox-v063`
  (branch `v0.6.3`, HEAD `3fe4a48`, the tagged `v0.6.3` commit),
  `glassbox.__file__` = `/workspace/glassbox-v063/glassbox/__init__.py`
  (package version 0.6.3), `/workspace/bittensor-venv/bin/python`.
- Pre-checks: no benchmark or `claude` process running; current block
  8730984 was 714 blocks past the previous weight commit (8730270), so the
  weight rate limit was clear; no pending timelocked commits.
- Validator: hotkey `default` (UID 0), no `--dry-run`.
- Both miners were started at **13:41:08 WAT**, as soon as the validator
  began serving the round (13:41:0x), so they had equal time. Each miner ran
  one `claude` solver process (`--model sonnet` / `--model opus`), both
  already running by 13:41.

Commands (equivalent to the runner script used):

```bash
python -m glassbox validator run --network test --netuid 768 \
  --wallet-name testnet_owner --hotkey default --wallet-path /workspace/bittensor-wallets \
  --host 127.0.0.1 --port 8091 --rounds 1 --task generated --commit-window 360 \
  --audit-out <audit dir>

python -m glassbox miner run --validator-url http://127.0.0.1:8091 \
  --wallet-name testnet_owner --hotkey miner_a --wallet-path /workspace/bittensor-wallets \
  --solver claude-cli --claude-model sonnet --solver-timeout 300 --rounds 1

python -m glassbox miner run --validator-url http://127.0.0.1:8091 \
  --wallet-name testnet_owner --hotkey miner_b --wallet-path /workspace/bittensor-wallets \
  --solver claude-cli --claude-model opus --solver-timeout 300 --rounds 1
```

## Round

- File: `round_1798116067.json` (round id `1798116067`), full validator log:
  `round_log.txt`
- Task: `GeneratedTask-2ba5d0834af5`, a fresh private generated contract
  (`--task generated`), contract **PrismVaultToken164**, planted backdoor:
  **`pause_blacklist`** (one backdoor).
- Audit bundle: `"ok": true`, **2** reveals with full source.

| UID | Model | Commit / reveal | Score | Source chars | backdoor_ok | Behaviour | ABI F1 | Readability | Caps applied |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Sonnet | accepted / accepted | **0.4000** | 4,771 | false | 0.800055 | 0.95 | 0.0 | backdoor cap, critical cap (21 conservation failures), extra-function cap |
| 2 | Opus | accepted / accepted | **0.9850** | 5,380 | true | 1.0 | 1.0 | 0.85 | none |

## What Sonnet got wrong (two mistakes)

Observations from the saved sources (`audit.source` = original,
`reveals[0].source` = Sonnet), for review, not a re-grade. The grader recorded
`backdoor_ok: false` and 21 conservation failures for this reveal.

**(a) Mistyped selector in the name map.** Sonnet's rebuild does contain the
pause and blacklist logic, but its
`// @glassbox-fn 0x00af2a11 setBlacklist(address,bool)` entry uses
`0x00af2a11` instead of `0x000af2a1`. The entry is recorded as invalid
(`"target selector is not in the original ABI"`), so the blacklist function
was not recognised.

**(b) A real security bug in the wallet-limit check.** The original contract
checks the **recipient**:

```solidity
if (target != owner) { require(balanceOf[target] + tokenAmount <= walletLimitValue, "wallet limit"); }
```

Sonnet's rebuild (in `_move(from, to, amount)`) checks the **sender**:

```solidity
if (from != owner) { require(balanceOf[to] + amount <= maxWallet, "wallet limit"); }
```

That is `from != owner` where it should be `to != owner`. Effect: the owner can
push anyone past the wallet limit, and holders cannot send tokens back to the
owner while the owner holds more than the limit. It compiles and looks right
at a glance, with one wrong word, but GlassBox's behaviour tests caught it and
it was paid less on-chain.

My reviewer modelling of each mistake alone: the selector typo alone scores
0.40, and the wallet-limit bug alone scores 0.50.

The v0.6.3 miner hints omitted this selector for both miners, because it starts with a zero byte. Fixed in v0.7.0. The wallet-limit bug alone would still have capped Sonnet at 0.50.

**Best demo moment:** one wrong word, invisible at a glance, caught by GlassBox
and paid about 0.0628 versus about 0.9372 on-chain.

## Weights

- `submit_weights` sent: `{1: 0.06276530446750445, 2: 0.9372346955324955}`
  (normalised score^3; printed table 0.062765 / 0.937235).
- Weights committed on-chain at block **8731023** (12:48:24 UTC =
  **13:48:24 WAT**), extrinsic id **`8731023-0006`**, block hash
  `0x239076696f1c346140762fa73093da123e9467532a3c9128a6f9ee07fe113bd0`,
  extrinsic hash
  **`0xb32900441cc4b2eadbbf08213d10dca5eb0a496f6b693a5eee87106b457690c9`**
  (`SubtensorModule.commit_timelocked_mechanism_weights`,
  `TimelockedWeightsCommitted`, success=True).
- Drand reveal round `35104866`, scheduled reveal 13:12:42 UTC =
  **14:12:42 WAT**.

## On-chain reveal status (confirmed)

Earlier check at **14:05:47 WAT on Dec 24, 2026**: **still pending**.

- Polling ran every ~56 s with `btcli query weights --netuid 768 -network test`
  and `btcli query timelocked-weight-commits --netuid 768 --network test`,
  from 13:50:00 WAT (block 8731029) to 14:04:54 WAT (block 8731104).
- Throughout, on-chain weights still showed the previous fixture round's
  values: validator 0 -> miner 1 `0.9398528589252678`,
  validator 0 -> miner 2 `0.06014714107473218`.
- Pending timelocked commits: **1** (commit block 8731023, drand reveal round
  `35104866`), expected reveal **14:12:42 WAT**.

### Reveal confirmed

Polling continued every ~40–50 s with the same two `btcli` queries, from
14:07:48 WAT (block 8731120) to 14:13:39 WAT (block 8731149):

- 14:12:49 WAT, block **8731145**: still the previous fixture values
  (`0.93985 / 0.06015`), pending = 1.
- **Reveal block 8731147** (block timestamp 13:13:12 UTC = **14:13:12 WAT**),
  found by reading the stored weights at each block: block 8731146
  (14:13:00 WAT) still had the old values, block 8731147 has the new ones.
- **14:13:39 WAT, block 8731149: reveal first observed by polling.**
  Pending timelocked commits: **0**. Final on-chain weights:
  - validator 0 -> miner 1 (UID 1, **Sonnet**): `0.06276814827527029`
  - validator 0 -> miner 2 (UID 2, **Opus**): `0.9372318517247297`
- Re-confirmed at **14:14:21 WAT**: same weights, no pending timelocked
  commits.

The revealed on-chain weights match the submitted score^3 weights
(`{1: 0.06276530446750445, 2: 0.9372346955324955}`) up to on-chain u16
quantisation.

| UID | Model | Score | Submitted weight | On-chain after reveal (block 8731147) |
| --- | --- | --- | --- | --- |
| 1 | Sonnet | 0.4000 | 0.062765 | 0.06276814827527029 |
| 2 | Opus | 0.9850 | 0.937235 | 0.9372318517247297 |

This is the **first live AI-miner round, one contract**: it shows real AI
miners running on-chain end to end, but one contract cannot show which
model is better overall.
