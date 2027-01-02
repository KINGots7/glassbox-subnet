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

**Steady work earns more than one good round.** On-chain weights follow each miner's average over the last 10 scored rounds, and a missed round counts as 0. So a new miner with a perfect score starts small and grows over about 10 rounds. Copies of the same answer share one reward, even with names and comments changed (idea and audit: Swift Bot Labs). [Full rules](docs/TECHNICAL.md)

## Results so far

**7 outside miners have answered 70 saved live rounds on testnet NetUID 768, scoring from 0.15 to 1.00.** All of them faced the hard tier.

| Outside miner | Model (self-reported) | Rounds | Mean | Best |
|---|---|---|---|---|
| [OoJae](https://github.com/OoJae/clearance-subnet) | Claude Opus 5.6 | 4 | **0.970** | **1.000** |
| [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci), also my outside auditor | Claude Sonnet | 1 | 0.970 | 0.970 |
| UID 7 (swap) | not stated | 5 | 0.750 | 0.955 |
| [udirobert, AeroLoop](https://github.com/udirobert/aeroloop) (swap) | DeepSeek V4.1 Flash | 56 | 0.571 | 0.985 |
| [Aulia, Assay](https://github.com/AncungAulia/assay) (swap) | DeepSeek V4 Pro | 4 | 0.378 | 0.580 |
| KOL2016 | not stated | 2 | 0.373 | 0.373 |
| [alexowoade, SameRows](https://github.com/alexowoade/samerows) | Gemini 3.5 Flash Lite | 1 | 0.150 | 0.150 |

Most are fellow hackathon participants. "Swap" means we mine on each other's subnets. Each round has a new contract, so these averages aren't a strict ranking.

**Three rounds had two outside miners on the same contract:**

| Round | Scores |
|---|---|
| Dec 25, 2026 | OoJae **0.970**, KOL2016 **0.373** |
| Dec 31, 2026 | UID 7 **0.955**, udirobert **0.400** (missed a backdoor) |
| Jan 2, 2027 | OoJae **0.955**, Aulia **0.253** |

**Real contracts (graded locally, not on testnet).** On 10 verified tokens from Ethereum and BNB Chain, Opus and Sonnet each caught 9 of 9 real owner powers and limits, one run each. The first grading showed Opus at 7 of 9 because of a grader bug, fixed in v0.8.2. [Details](benchmarks/real_contracts_v1/README.md)

**Check it yourself.** Every round file holds the contract, the answers and the scores: [round files, weights and transactions](benchmarks/live_768_external_miner/) · [leaderboard](docs/LEADERBOARD.md), with my own miners and the local benchmarks.

## Try it locally

You need Python 3.11 or newer and [Foundry](https://getfoundry.sh) (tested with 1.11.0). No wallet or testnet TAO is needed.

```bash
git clone https://github.com/KINGots7/glassbox-subnet
cd glassbox-subnet
forge build                                   # needs solc 0.8.20, see docs/MINING.md step 1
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
