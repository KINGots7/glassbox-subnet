# GlassBox

**A Bittensor subnet where miners turn unreadable smart contracts back into Solidity, and validators test whether the result can be trusted.**

Live on Bittensor testnet: **NetUID 768** · Version: **v0.8.2** (live) · [MIT License](LICENSE) · Track 1, 2026 Bittensor Global Hackathon

## The problem

Many smart contracts never publish their source code. All anyone can see is bytecode. AI can try to rebuild the source, but a rebuild can compile, look clean and still be wrong.

In [SCDBench](https://neurips.cc/virtual/2026/poster/139501), a NeurIPS 2026 study, the best single model fully decompiled only 42 of 600 contracts.

Here is a real mistake GlassBox caught in its first live AI round:

```solidity
// Original: the wallet limit depends on who RECEIVES the tokens
if (target != owner) { require(balanceOf[target] + tokenAmount <= walletLimitValue, "wallet limit"); }

// AI rebuild: it depends on who SENDS them
if (from != owner) { require(balanceOf[to] + amount <= maxWallet, "wallet limit"); }
```

One wrong word, and the owner can push anyone past the limit.

## How it works

1. **Challenge.** The validator generates a fresh contract from a secret seed and shares only its bytecode.
2. **Commit.** Each miner rebuilds the contract and submits a hash that locks in the answer.
3. **Reveal.** Miners reveal their source. It must match the hash.
4. **Test.** The original and the rebuild run on separate local chains and get the same transactions. GlassBox compares what they do.
5. **Reward.** Weights follow the score cubed, so small quality gaps become bigger pay gaps.
6. **Publish.** The seed, tests, answers and scores are released, so anyone can repeat the grading.

## Scoring

| Part | Weight |
|---|---|
| Behaves like the original | 80% |
| Has the same functions | 10% |
| Is readable (counts only when behaviour is at least 0.95) | 10% |

| Problem | Effect |
|---|---|
| Cheating, or code that doesn't compile | Score is 0 |
| Misses a hidden backdoor | Capped at 0.40 |
| Breaks allowances, access control or balances | Capped at 0.50 |
| Adds functions that aren't in the original | Capped at 0.85 |

Miners can choose their own function names without losing points, by adding a short comment that maps each one to the original.

**v0.8.0: rolling 10-round weights.** On-chain weights use each miner's average score over the last 10 completed rounds (a missed round counts as 0). Rounds that nobody answers aren't counted, so a miner that stops keeps its weight until others score, then loses it over the next 10 scored rounds. Answering 1 round in 10 no longer earns as much as answering all 10. New miners ramp up over ~10 rounds (about 3.7 hours, at one round every 22 minutes). Same-source grouping now compares compiled creation bytecode (solc metadata stripped), so renamed variables, comments or contract names no longer count as new answers (idea and audit: Swift Bot Labs).

## Results so far

**Live on testnet (NetUID 768)**

| Round | Miners | Scores | Proof |
|---|---|---|---|
| Dec 25, 2026: first head-to-head between outside miners, hard tier, v0.7.3 | OoJae and KOL2016, both fellow hackathon participants | 0.9700 and 0.3728, weights 94.6% and 5.4%, revealed at block 8,738,706 | Extrinsic `8738596-0007`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 24, 2026: first live AI round, one contract | Two AI models, both run by me | Opus 0.9850, Sonnet 0.4000 | Extrinsic `8731023-0006`, [audit files](benchmarks/live_768_ai_miners/) |
| Dec 25, 2026: first outside miner, hard tier | KOL2016, a fellow hackathon participant | 0.3728 (missed the mint backdoor, and was the only miner to finish) | Extrinsic `8737843-0006`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 25, 2026: second outside miner, hard tier, v0.7.2 | OoJae, a fellow hackathon participant | 0.9550 (passed every behaviour test, and was the only miner to finish) | Extrinsic `8738154-0006`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 25, 2026: third outside miner, hard tier | [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci), also my outside auditor | 0.9700 (only miner to finish that round) | Extrinsic `8738431-0007`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 30, 2026: fourth outside miner, hard tier, v0.8.1 | [alexowoade](https://github.com/alexowoade/samerows), a fellow hackathon participant who runs the SameRows subnet (model: gemini-3.5-flash-lite, self-reported) | 0.1502 (missed the owner-only mint, fees and burn; only miner to finish that round) | Extrinsic `8776554-0008`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 31, 2026: fifth and sixth outside miners, hard tier, v0.8.2 | UID 7, an outside miner in a mining swap with me (not named yet), and UID 8, udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash | UID 7: 0.94, 0.40, 0.50, 0.955, 0.955 over five rounds (0.40 missed the hidden-fee backdoor; 0.50 broke total-supply conservation). UID 8: 0.40 and 0.50 (0.40 missed the pause/blacklist backdoor; 0.50 broke conservation checks). Round 1798676643 had both outside miners. Revealed weights at block 8,782,267: UID 7 96.43%, miner_a 3.55% | Extrinsics `8781906-0006`, `8782019-0008`, `8782133-0007`, `8782246-0007`, `8782359-0006`, `8782585-0006`, [audit files](benchmarks/live_768_external_miner/) |
| Dec 31, 2026: six later rounds by UID 8, hard tier, v0.8.2 | UID 8, udirobert (AeroLoop), a fellow hackathon participant, an outside miner in a mining swap with me, model self-reported: DeepSeek V4.1 Flash | **0.50**, **0.50**, **0.40**, **0.50**, **0.50**, **0.40** over rounds 1798676646, 1798676648 and 1798676650–1798676653. The two 0.40 scores missed the owner-mint backdoor and the freeze backdoor. All six broke conservation checks, so the critical cap held every score at or below 0.50. Revealed weights at block 8,783,347: UID 7 70.61%, UID 8 29.39% | Extrinsics `8782698-0006`, `8782924-0006`, `8783150-0006`, `8783263-0010`, `8783376-0007`, `8783489-0006`, [audit files](benchmarks/live_768_external_miner/) |

**Real contracts (not on testnet)**

Real contracts test, 10 verified tokens from Ethereum and BNB Chain: Opus and Sonnet each caught 9 of 9 real owner powers and limits. Early result, one run each. Graded locally, not on testnet. [Details](benchmarks/real_contracts_v1/README.md). The first grading (v0.8.1) showed Opus at 7 of 9 because of a grader bug (it deployed an inherited base contract instead of the token), fixed in v0.8.2.

**Local benchmarks (not on testnet)**

| Tier | Model | Rounds | Mean score |
|---|---|---|---|
| Standard, v0.6.3 | Opus 5.5 | 10 | 0.9772 |
| Standard, v0.6.3 | Sonnet 5.5 | 10 | 0.8451 |
| Hard, v0.7.1 | Opus 5.5 | 16 valid | 0.8193 |
| Hard, v0.7.1 | Opus 5.5 | all 20 | 0.6554 |

In the hard v0.7.1 run, one solver timeout counts as 0 in both means. The other four rounds were lost when the host machine paused, and they count as 0 only in the 20-round mean. Each model got different random contracts, so these numbers don't prove that one model is better than another. The full history is in [docs/TECHNICAL.md](docs/TECHNICAL.md).

## Try it locally

You need Python 3.11 or newer and [Foundry](https://getfoundry.sh) (tested with 1.11.0). No wallet or testnet TAO is needed.

```bash
git clone https://github.com/KINGots7/glassbox-subnet
cd glassbox-subnet
forge build                                   # downloads solc 0.8.20 once
python3 -m venv .venv
.venv/bin/pip install -e ".[bittensor]"

.venv/bin/glassbox demo --port 8080           # dashboard at http://127.0.0.1:8080
.venv/bin/glassbox sim --mode both            # or a full simulation in the terminal
```

The dashboard uses MysteryToken, a demonstration contract I wrote and deployed myself. It isn't anyone's real contract.

## Mine on testnet

You also need a hotkey registered on testnet NetUID 768, and an AI model with an OpenAI-compatible API. You pay for your own model use.

```bash
GLASSBOX_LLM_API_KEY=... GLASSBOX_LLM_MODEL=... \
.venv/bin/glassbox miner run \
  --validator-url https://glassbox-validator-production.up.railway.app \
  --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
  --solver llm --rounds 1
```

The miner waits for the next round, which can take about 25 minutes. This is testnet, so there is no real payout. **Your submitted code, hotkey and score are published after each round.**

If your provider isn't OpenAI, set `GLASSBOX_LLM_BASE_URL`. To use the Claude Code CLI instead, pass `--solver claude-cli --claude-model <MODEL>`.

For the full setup, from install and wallet to registration, checking your score and common errors, see the [mining guide](docs/MINING.md).

## What it can't do yet

- Passing the tests is strong evidence, not a mathematical proof. A secret trigger on one exact value can still slip through.
- Live rounds still use generated contracts only. Real contracts come later, as the [roadmap](docs/PITCH.md#how-i-get-from-generated-contracts-to-real-ones) explains.
- There is one validator, which I run.
- There are no paying customers yet.

## More

- [Pitch](docs/PITCH.md): incentives, market, economics and roadmap
- [Technical documentation](docs/TECHNICAL.md): architecture, scoring details, commands, release history and full benchmarks
- [Benchmark files](benchmarks/): unedited results for each round
- [Leaderboard](docs/LEADERBOARD.md): every published miner and model result in three tables, generated from the benchmark files

Built solo by Mohammed Oluwaseyi (Temp3st, [@KINGots7](https://github.com/KINGots7)).
