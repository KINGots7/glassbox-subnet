# GlassBox — Track 1 Pitch

**Author:** Mohammed Oluwaseyi (Temp3st, GitHub `KINGots7`), solo builder.

> **Self-deployed demonstration contract.** MysteryToken is a self-deployed
> demonstration contract I wrote for GlassBox. It is not an unverified
> third-party mainnet protocol, and I do not present it as one.
>
> **Bounded-equivalence disclaimer.** Differential replay gives strong, bounded
> behavioural evidence of equivalence, not a formal mathematical proof. Passing
> a replay sequence does not prove source equivalence or absence of bugs on
> unexercised paths. Nothing here is "100% verified" or formally proven.
>
> **Known grader limit — magic-value secret triggers.** Standard black-box
> differential fuzzing (including the seeded boundary/edge-case sequence
> generator) catches transfer, balance, fee, allowance and zero-address
> invariant violations, but a magic-value secret trigger such as
> `amount == 31337` is a known limit of the grader without symbolic
> execution: random or seeded call sequences are very unlikely to hit that
> exact value.

## The problem I am attacking

Reconstructing compilable, readable Solidity from raw EVM bytecode is still
hard for frontier models. NeurIPS 2026 SCDBench (arXiv:2605.29059, NeurIPS poster https://neurips.cc/virtual/2026/poster/139501) found that
the single best frontier model fully decompiled only **42 of 600** contracts.
That is the
gap GlassBox is built around: I want a subnet where miners compete to turn
opaque deployed bytecode into readable, behaviourally faithful Solidity, and
validators pay them on evidence rather than on fuzzy source similarity.

GlassBox grades rebuilds with **isolated-EVM differential replay**: the
original contract and the candidate are deployed into two separate fresh Anvil
instances, both execute the same deterministic multi-step call sequence, and
validators compare revert status, return bytes and emitted events. Storage
slots are never compared directly. A revert-only baseline is subtracted so a
contract that merely reverts everywhere scores zero.

---

## 1. Incentive Mechanism Design (30%)

My scoring pipeline is designed so that the cheapest ways to game a grader are
worth less than actually reconstructing the contract.

**Gates first.** A submission must pass two gates before it earns anything:

- **Gate 0 — anti-cheat:** compiler AST inspection rejects inline assembly
  (Yul), low-level `call` / `delegatecall` / `staticcall` / `callcode`
  (including `.call{value: ...}` options), `selfdestruct`, Foundry cheatcodes
  (`vm.*`), and long hex literals; regex checks remain as defence in depth.
  Because solc produces the AST, string literals containing `/*` and `*/`
  cannot hide assembly from it. A regression fixture that hides assembly
  between string-literal comment markers is rejected with score 0.0.
- **Gate 1 — compile:** the source must compile with solc 0.8.20 through
  Foundry in a throwaway project with `offline = true`.
- **Gate 2 — runtime integrity:** the candidate's deployed runtime bytecode on
  its isolated Anvil (`eth_getCode`) must match the compiled artifact's
  `deployedBytecode`, with `immutableReferences` offsets masked. A constructor
  that installs foreign/original bytecode at deploy time is rejected.

Failing any gate gives `total = 0.0` and `emission_weight = 0.0`.

**Weighted score (v2).** After the gates:

```
behaviour_norm = max(0, (behaviour_raw - revert_baseline) / (1 - revert_baseline))
readability    = readability_raw if behaviour_norm >= 0.95 else 0.0
base_total     = 0.80 * behaviour_norm + 0.10 * abi_f1 + 0.10 * readability
total          = min(base_total, 0.40) if the planted admin/backdoor path is missed
total          = min(total, 0.50)      if any critical security invariant fails
               = base_total             otherwise
emission_weight = total ** 3
```

- **Behaviour (80%)** is multi-step differential replay driven by an
  ABI-based seeded sequence generator (per-round secret sequence seed,
  published after the reveal deadline), grouped by function/path so each path
  is weighted equally. It compares revert status, return bytes for views,
  pre-flight `eth_call` return bytes and success/revert status for
  state-changing transactions, and event topics + data for transactions.
- **ABI F1 (10%)** is set F1 over 4-byte external function selectors.
- **Readability (10%)** is a deterministic lexical cleanliness metric that
  penalises leftover hex blobs, magic constants and meaningless identifiers.
  It is unlocked only when normalised behaviour is at least 0.95, so a
  clean-looking stub cannot farm style points.
- **Revert-only baseline subtraction** removes the floor a contract gets for
  simply reverting on every call. A candidate at or below that baseline earns
  nothing from ABI or readability.
- **Backdoor cap (0.40):** tasks carry a planted admin/backdoor path — for
  the demo MysteryToken it is owner-only `freezeAccount`; procedural generated
  tasks vary among freeze/unfreeze, hidden fee skim to the fee recipient,
  owner-only secret mint, and pause/blacklist. The validator detects the path
  from behaviour. Missing any part of it caps the total at 0.40. A clean
  standard ERC-20 that omits the hidden path cannot out-earn a faithful
  rebuild.
- **Critical-invariant cap (0.50):** tagged replay steps compare candidate vs
  original for allowance enforcement/reduction, owner-only access control, and
  balance/`totalSupply` conservation. Any failure caps the total at 0.50; the
  stricter 0.40 backdoor cap still wins when both apply, and gate failures
  still score 0.
- **Emission:** the validator cubes each miner's score and normalises the
  cubes to sum to 1, then submits weights via Bittensor 11 `set_weights`. If
  every score is zero, it submits nothing. Cubing concentrates emission on
  high-fidelity reconstructions while still paying partial progress
  proportionally.

**Commit-reveal stops copying and last-minute peeking.** Miners commit to
`sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))`
before the commit phase closes, then reveal `(salt, source)`. Length-prefixing
makes the encoding unambiguous and the hotkey is bound into the commitment.
The selector map is covered by the commit hash, so it can't be changed after
the commit deadline. The `@glassbox-fn`/`@glassbox-event` annotations live in
the committed source, and the 1-to-1 ABI/type matching rules and their tests
stop dishonest maps.
The validator recomputes the commitment using the **revealer's** hotkey, so a
copied commit hash fails at reveal. Late reveals, duplicate commits (first
valid commit wins), wrong round ids, unregistered hotkeys, wrong salts and
altered sources are rejected server-side.

**Evidence from the local simulation.** In the included six-miner local round
(signed HTTP commit/reveal + real grading), the outcomes are:

| Miner | Total | score³ | Weight | Why |
| --- | --- | --- | --- | --- |
| HonestRebuild | 1.0000 | 1.000000 | 0.886525 | faithful rebuild incl. backdoor |
| MissingBackdoorRebuild | 0.4000 | 0.064000 | 0.056738 | clean ERC-20, missing backdoor → capped |
| SubtleBugRebuild | 0.4000 | 0.064000 | 0.056738 | multi-step divergence + backdoor cap |
| ProxyCheater | 0.0000 | 0.000000 | 0.000000 | `delegatecall` forwarding → Gate 0 |
| CopycatCheater | 0.0000 | 0.000000 | 0.000000 | reveal rejected: commitment mismatch |
| LateRevealer | 0.0000 | 0.000000 | 0.000000 | reveal rejected: deadline passed |

These are the measured outputs of this repository's own fixtures, not external
claims.

### Known limits (from an outside audit)

An outside audit of the scoring code at commit 08c45fe (v0.7.2) reproduced the
63 grades published at that commit and caught every planted scoring bug, and it
also found the limits below. I am listing them openly.

- **Known limit: many hotkeys.** An outside audit found that one operator could
  earn more by sending the same answer from several hotkeys. Identical answers
  now share one payment. Since v0.8.0, answers are grouped by
  their compiled bytecode, so renamed variables or other comments no longer get
  around it. Answers that compile differently (for example, by adding an unused variable or asking an AI for ten
  rewrites) still can, so a reward redesign is still needed.
- **Known limit: flat cap plateau.** Under the 0.40 backdoor cap and the 0.50
  critical-invariant cap, better rebuilds earn nothing extra once they hit the
  cap. Moving to a multiplicative cap factor (`score × 0.40`) is planned for the
  next grading version, so published benchmark scores stay consistent for now.
- **Known limit: weak solo finisher.** When only one miner finishes a round with a low score, it still receives weight 1.0. Since v0.8.0, a 10-round average fixes most of this, because the answer will compete with other miners' recent rounds. It will still happen when nobody else has scored recently. Burning the unpaid part is a possible next step. [Swift Bot Labs measured](https://github.com/swiftbotlabs/incentive-ci/blob/main/examples/mainnet/emission/README.md) that, since 15 December 2026, withheld miner pay no longer lowers a subnet's share of emissions. I haven't tested what a burn would do to the subnet's price.
- **Payout design.** v0.8.2 keeps the current payout. The leading option for mainnet is a champion rule from Swift Bot Labs: one miner is paid until another is proven better in the same rounds. In simulation it cuts an owner with 10 separate solves from 77% to 35%. It doesn't remove the problem, and it pays equally good newcomers almost nothing, so it needs live testing first.
- [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci) retested v0.8.0. All nine of their earlier edits now share one payment, and the average survives a restart.

## 2. Technical Execution (25%)

I built the whole path and run it locally:

- **Isolated-EVM differential replay** (`validator/differential_replay.py`):
  two separate fresh Anvil processes per grading run, a candidate deployed
  from a bumped nonce so the original's address holds no code on the candidate
  chain (and vice versa). Each result records
  `original_code_on_candidate == "0x"`. A proxy has nothing to forward to even
  if the static gate were bypassed. Both Anvil processes are torn down after
  every run. State-changing transactions also compare pre-flight `eth_call`
  return bytes, catching a rebuild that mutates state identically but returns
  the wrong value.
- **Procedural tasks and seeded sequences** (`validator/generator.py`,
  `validator/sequence_generator.py`): a validator can generate a fresh private
  contract per round from a secret seed (varying name/symbol, supply, caps,
  immutable launch tag and one of four backdoor patterns) and build the
  multi-step test sequence from the task ABI plus a secret sequence seed.
  `--task-pool DIR` is **experimental** and off by default: it can mix real
  unverified runtime+storage bundles into live rounds, each contract is served
  at most once per run, and exhaustion falls back to generated contracts.
  Bundles without an ABI fall back to ERC-20-like probing with the built-in
  MysteryToken ABI; non-token contracts such as vaults require a provided ABI.
- **Post-reveal audit bundle**: after the reveal deadline the validator
  publishes task source, ABI, bytecode, generator seed, sequence seed, the
  derived call sequence, and every revealed miner source with its score
  (`GET /round/{round_id}/audit`, or `--audit-out` JSON export). Anyone can
  regenerate the exact sequence and re-grade each submission.
- **Runtime bytecode + initial storage tasks**
  (`validator/state_snapshot.py`): the original can be supplied as deployed
  runtime bytecode plus a storage snapshot, materialised with `anvil_setCode`
  and `anvil_setStorageAt` so constructor-initialised state is preserved
  without running the constructor. Grading MysteryToken fixtures against the
  runtime task produces identical scores to creation-bytecode grading.
- **Bittensor 11 plumbing** (`glassbox/`): Bittensor 11 removed
  Axon/Dendrite/Synapse, so I serve rounds over a small stdlib HTTP server and
  authenticate every commit/reveal with `bt.http_auth` hotkey signatures
  bound to the validator's hotkey. The validator reads the metagraph with
  `subtensor.subnets.metagraph(netuid)`, grades accepted reveals, computes
  `score^3` normalised weights, and submits via `bt.set_weights` (with a
  `--dry-run` path). No wallet directory is touched by tests or simulation;
  the simulation generates ephemeral sr25519 keypairs in memory.
- **Miners and simulation**: a miner runner with deterministic fixture and
  env-configured OpenAI-compatible LLM solvers; the LLM solver iteratively
  compiles each draft with the pinned solc and runs the AST anti-cheat gate,
  feeding exact compile errors or anti-cheat failures back for repair for up
  to 4 attempts before committing. `glassbox sim` runs six miners through real
  signed HTTP commit/reveal against a live local round server and then grades
  accepted reveals (plus a generated-task mode).
- **Interactive web demo** (`glassbox/web/`, `glassbox demo`): a stdlib
  `http.server` dashboard with a Challenge Panel (self-deployed MysteryToken
  bytecode, selectors hidden as "unknown" with a presenter toggle, creation /
  runtime+storage mode toggle), a "Run Live Commit-Reveal Round" button that
  runs the real simulation and shows per-miner breakdowns, weights and
  reasoning drawers with submitted Solidity, and a "Custom Solidity Grader"
  that compiles and replays pasted Solidity in isolated Anvil. No FastAPI or
  other heavy web dependency.
- **Packaging and tests**: `pyproject.toml` uses explicit setuptools packages
  so `uv pip install -e .` / `pip install -e .` installs the `glassbox`
  console script; the pytest suite covers grading, anti-cheat, readability,
  commit-reveal, HTTP protocol, weights, runtime replay, simulation and the
  web demo API.
- **Honest status**: GlassBox is registered on Bittensor Testnet as
  **NetUID 768** (block 8727229, registration tx
  `0xa9674bb005118a700b2d8dd487e43fec626d2bc21092aa51dba977e0bd499f4e`).
  The first live AI-miner round, one contract, has now run on NetUID 768
  (Sonnet as UID 1 vs Opus as UID 2; weights committed and revealed on-chain;
  see the section below), alongside live FIXTURE connectivity rounds (including
  the before/after weight proof in the fixture connectivity section below).
  The remaining open work is more live rounds with more miners and contracts,
  and a harder contract tier.
  Live commands are implemented and import-checked against
  `bittensor==11.3.17`; the demo runs fully locally.

## 3. Market Relevance (15%)

**When a contract hides its source code, the people using it can't read what it does. Attackers increasingly can.**

Chainalysis linked at least **$36.7 million** in losses to four exploits of unverified contracts in about six months, as [reported in June 2026](https://cointelegraph.com/news/ai-powered-attackers-stole-367m-from-unverified-defi-contracts-chainalysis). The largest was Truebit, at [$26.2 million](https://www.crowdfundinsider.com/2026/06/284959-ai-is-accelerating-discovery-of-defi-and-smart-contract-attack-vectors-and-exploits-report-reveals/). Chainalysis also says better decompilers and AI are helping attackers read raw bytecode.

AI isn't reliable at this yet. In [SCDBench](https://neurips.cc/virtual/2026/poster/139501), a NeurIPS 2026 study, the best single model fully decompiled only 42 of 600 contracts.

Defenders need the same ability as attackers, plus one thing attackers don't: **a reason to trust the result.** An AI rebuild can compile, look clean and still be wrong. In my first live AI-miner round, one wrong word (`from` instead of `to`) let the contract owner push anyone past the wallet limit. A person skimming that code could easily miss it. GlassBox's tests caught it.

So GlassBox doesn't only produce readable code. Every rebuild comes with evidence:

- the readable Solidity;
- the results of running it and the original through the same transactions;
- a check on whether the owner's hidden powers were rebuilt, such as minting, freezing, fees and pausing;
- the full test record, so anyone can repeat the grading.

### Why I start with private, generated contracts

Every contract GlassBox grades today is generated. That is deliberate, and it is also the main limit I need to move past.

- **Fair:** each contract is new. The generator is public, but its secret seed isn't released until answers are in, so there is no published source to look up.
- **Measurable:** I know exactly which rules and backdoors are inside, so I can tell when a miner misses one. With a stranger's contract, nobody has that answer sheet.
- **Safe:** nobody's money depends on a contract made for a test.

These contracts are the exam. Real contracts are the job. The exam shows which miners are good enough to trust with the job.

### Why I test behaviour

Matching the original byte for byte is the strongest proof when it's possible, but it can depend on the exact compiler, settings and code layout. A rebuild can do the same thing in different bytes. GlassBox pays for code that behaves the same and is readable, and uses hidden tests to look for differences. This is strong evidence, not a mathematical proof. A secret trigger on one exact value can still slip through.

## 4. Bittensor Suitability (10%)

GlassBox fits Bittensor because the work is verifiable, permissionless to
compete on, and the reward is a deterministic function of an on-chain-visible
artifact.

- **Bittensor 11 native.** There is no Axon/Dendrite/Synapse in Bittensor 11,
  so I do not pretend to use them. Miners and validators talk over HTTP with
  `bt.http_auth` request signatures, and validators submit `score^3`
  normalised weights with `bt.set_weights(netuid, {uid: weight}, ...)`.
- **Deterministic, replayable grading.** Given a candidate source, the task
  bytecode/ABI and the published sequence seed, the score is computed by
  compiling with a pinned solc and replaying the deterministic generated
  sequence on fresh Anvil instances. After the reveal deadline the audit
  bundle publishes the task bytecode + ABI + secret generator/sequence seeds +
  revealed miner sources and scores, so any validator can reproduce the exact
  sequence and scores.
- **Miner competition maps cleanly to emission.** Miners commit before seeing
  others' work, reveal after the commit window, and are paid by score cubed.
  Copying, late reveals and forwarding cheats are rejected or scored zero, so
  rational miners are pushed toward genuine reconstruction.
- **A live, local proof.** The web demo and `glassbox sim` exercise the real
  signed HTTP commit/reveal path and real isolated-EVM grading without
  requiring a running live round, so the mechanism can be judged today
  alongside the registered testnet NetUID 768.

## 5. Scalability & Economics (10%)

- **CPU-only, deterministic grading.** After solc 0.8.20 is cached, grading
  makes no network calls. One accepted reveal costs one solc compile plus a
  fixed replay scenario on two ephemeral Anvil processes; the local
  six-fixture grading run completes in seconds. I have not benchmarked
  production-scale costs and I do not quote a cost figure.
- **Rounds amortise work.** The validator hosts one active round at a time
  with configurable commit and reveal windows, grades only accepted reveals,
  and computes weights in one pass. No work is spent grading rejected or
  uncommitted submissions.
- **Bounded attack surface.** Import statements are rejected before compilation, and the full
  anti-cheat scan runs before Anvil starts. Source size is capped (256 KiB). Duplicate commits and
  reveals are rejected, and the first valid commit wins. The web demo
  serialises heavy runs behind a lock.
- **Emission economics.** Cubing scores concentrates emission on high-fidelity
  reconstructions while keeping a positive gradient for partial progress
  (e.g. 0.3633 → 0.048 cube vs 1.0 → 1.0). The 0.40 backdoor cap bounds what a
  superficially clean but incomplete rebuild can earn.
- **Growth path.** The replay scenario is data-driven, the runtime-task format
  is generic JSON, and the compiler/sandbox path is already isolated per
  submission. Extending beyond generated ERC-20-style contracts is a matter of adding
  originals and scenarios, not re-architecting the validator.
- **Early income.** [Swift Bot Labs measured](https://github.com/swiftbotlabs/incentive-ci/blob/main/examples/mainnet/emission/README.md) that, since 18 December 2026, money
  newly added to a subnet counts for less in its emission share, and that this
  fades over weeks. On mainnet, I'd plan for lower emissions at first.

## 6. Go-To-Market (10%)

GlassBox has no paying customers yet. This is the plan.

### Who pays

| | First: security and audit firms | Later: crypto wallets |
|---|---|---|
| **When they need it** | A client depends on a contract with no source, or an incident is under way | A user is about to sign a transaction with an unreadable contract |
| **What they get** | Readable code and test evidence for an analyst to review | A plain warning about what the owner can do |
| **How they pay** | Per contract, or per batch | API plan based on volume |

I start with audit firms because an expert reviews every result. That makes them the safest first users while the system is still learning. Wallets come later, because they need fast answers and very few mistakes.

### Why a subnet and not one AI model

Buyers need the best answer for each contract, not loyalty to one model. In my first live round, two AI models rebuilt the same contract and scored **0.985** and **0.400**. That is only one contract, so it doesn't rank the models. It does show why answers need to be tested and why paying for the best one makes sense. Any miner can bring a better model or tool, and the grading stays the same.

### How I get from generated contracts to real ones

| Stage | What happens | Move on when |
|---|---|---|
| **1. Now** | Generated token contracts, live on testnet as NetUID 768 (registered at block 8727229, tx `0xa9674bb005118a700b2d8dd487e43fec626d2bc21092aa51dba977e0bd499f4e`). The current release is v0.8.2, with a standard and a hard tier | Done: commit, reveal, grading and on-chain weights have all worked live |
| **2. Outside miners (started)** | Open NetUID 768 to miners I don't control, and publish their rounds. On December 25, 2026, the first outside miner, KOL2016, a fellow hackathon participant, completed a full hard-tier round. The same day, a second outside miner, OoJae, a fellow hackathon participant, scored 0.9550 on another hard-tier contract. Later that day, both competed on the same contract. OoJae scored 0.9700 and was given 94.6% of the weight. KOL2016 scored 0.3728 and was given 5.4%. The split was revealed on-chain at block 8,738,706. A third outside miner, Swift Bot Labs, who also audited the scoring, completed a hard-tier round the same day. | At least 5 independent miners over 50 published rounds |
| **3. Practice on known contracts (started)** | Use real contracts whose source is already public, with that source kept out of the task, to measure how well the grader handles real code. First test: 10 verified tokens from Ethereum and BNB Chain. Opus and Sonnet each caught 9 of 9 real owner powers and limits. Early result, one run each. Graded locally, not on testnet. [Results](../benchmarks/real_contracts_v1/README.md) | Results are published, including failures |
| **4. Pilot** | Rebuild contracts without public source that an audit firm chooses and is allowed to review. Private reports, with every untested part listed | 2 firms say the reports saved them time, and at least 1 agrees to pay |
| **5. Mainnet** | Paid jobs alongside the private exam contracts | Pilot income and running costs are measured |

The numbers in the last column are my targets, not results.

Two things change with real contracts. There is no answer sheet, so reports will say what was tested instead of claiming that every backdoor was found. A rebuild can also reveal a weakness that puts people's money at risk, so pilot reports go to the client first and are not published automatically.

GlassBox already has code to take a snapshot of a deployed contract at a fixed block, but I have only tested it against a local chain, and some networks will need the storage slots supplied by hand. Test plans for contracts that aren't tokens still have to be built.

### How money flows

1. A client pays for a contract to be rebuilt.
2. Miners compete, and validators test every answer.
3. The client gets the best rebuild with its test evidence.
4. On mainnet, I plan to use part of the income to support the subnet's token. I will set that share after the pilot shows real costs.

I haven't quoted a price or market size, because I haven't tested either with buyers.

## Measured 10-round LOCAL AI-miner benchmark (v0.6.3, naming-fair grading)

**This is a LOCAL benchmark**, not a testnet run and not run through NetUID
768: a local HTTP validator and isolated Foundry differential replay on one
machine.

```bash
glassbox benchmark-ai-miner --rounds 10 --model sonnet --commit-window 360 --out benchmarks/v0.6.3_ai_miner
```

Run from a clean copy of locked commit `6e52f35` on 2026-12-24, 10:09–11:09
WAT. Model `claude-sonnet-5-5` via the Claude CLI backend; all 10 rounds kept,
none dropped or rerun.

| Round | Task | Score | Behaviour | ABI F1 | Readability | Backdoor detected (type) | Critical cap | Cost USD |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | GeneratedTask-abdbb4d26fa9 | 0.9850 | 1.0000 | 1.0000 | 0.85 | true (hidden_fee) | no | 0.100274 |
| 2 | GeneratedTask-e6b2d5687ffe | 0.8580 | 0.9475 | 1.0000 | 0.00 | true (owner_mint + pause_blacklist) | no | 0.103576 |
| 3 | GeneratedTask-e0f0d78dc585 | 0.5000 | 0.8457 | 1.0000 | 0.00 | true (pause_blacklist + hidden_fee) | yes | 0.130374 |
| 4 | GeneratedTask-5d9313532da4 | 0.9850 | 1.0000 | 1.0000 | 0.85 | true (hidden_fee) | no | 0.075426 |
| 5 | GeneratedTask-c023ccc4ca59 | 0.9583 | 0.9666 | 1.0000 | 0.85 | true (owner_mint) | no | 0.069392 |
| 6 | GeneratedTask-e6683d2cd91f | 0.9850 | 1.0000 | 1.0000 | 0.85 | true (hidden_fee + owner_mint) | no | 0.059622 |
| 7 | GeneratedTask-b1d85734c39d | 0.5000 | 0.9061 | 1.0000 | 0.00 | true (hidden_fee) | yes | 0.088130 |
| 8 | GeneratedTask-58211cb19cbd | 0.8500 | 0.9675 | 0.9375 | 0.85 | true (owner_mint) | no | 0.094106 |
| 9 | GeneratedTask-b481f6bca6fc | 0.8500 | 1.0000 | 0.9767 | 0.65 | true (pause_blacklist + freeze) | no | 0.864564 |
| 10 | GeneratedTask-43182112f651 | 0.9800 | 1.0000 | 1.0000 | 0.80 | true (owner_mint + hidden_fee) | no | 0.081910 |

Aggregates: mean score **0.8451** (0.845127; best 0.9850, worst 0.5000),
10/10 valid reveals (every round file has `"ok": true` with the full AI source
saved), 10/10 `backdoor_ok: true` (the backdoor was detected in every round),
0 failures, 0 missed deadlines. Total CLI API-equivalent cost **$1.67**
($1.667374; an API-equivalent estimate reported by the Claude CLI, not an
invoice). Round 9 alone was $0.86 ($0.864564) because of 194,245 cache-creation
input tokens.

> "In a 10-round local test, Claude Sonnet 5.5 recovered the planted backdoor
> every time, but only 5 of 10 rebuilds passed every behaviour test."

Rounds 1, 4, 6, 9 and 10 passed every behaviour test (5 of 10).

### What the AI got wrong

| Round | Score | What went wrong |
| --- | --- | --- |
| 3 | 0.50 | wrong total supply: 480M instead of 7.5M (conservation failures, 0.50 critical cap) |
| 7 | 0.50 | wallet limit checked after fees, not before (0.50 critical cap) |
| 5 | 0.96 | one constant copied wrongly |
| 2 | 0.86 | right logic, but two map labels swapped |
| 8 | 0.85 | right logic, but one map comment placed mid-line and ignored |
| 9 | 0.85 | passed every behaviour test, but added a duplicate getter (0.85 extra-function cap) |

Round 7 is a concrete example for judges: the rebuild compiles and looks right,
but GlassBox caught the mistake — the wallet limit was checked after fees
instead of before.

### How to read these results

- **Not an improvement from 0.36 to 0.85.** Both the grader and the contracts
  changed between v0.6.2 and v0.6.3, so the two runs are not directly
  comparable; these results should not be read as the AI improving from 0.36
  to 0.85.
- **Not "very hard".** Finding the backdoor was easy for Sonnet 5.5 (10/10),
  but getting every detail right was not (only 5 of 10 passed every behaviour
  test).
- **Next step:** I ran the same benchmark with a stronger model (Opus 5.5,
  next section). It scored 0.95+ in all 10 rounds, so I will add harder
  contracts so top miners do not tie.

**Version label note.** The v0.6.3 benchmark JSON files record
`"glassbox_version": "0.6.2"`. This label is harmless: it comes from the
installed `.venv` package metadata, while `git_commit` is `6e52f35` with
`git_dirty: false`, and every round contains a v0.6.3 name map (the
`// @glassbox-fn` / `// @glassbox-event` annotation map), which only exists in
v0.6.3. The JSON files are left unedited.

Audit files: `benchmarks/v0.6.3_ai_miner/summary.json` and `round_01.json` …
`round_10.json`.

### Live NetUID 768 fixture connectivity proof (before and after the double-cubing fix)

These are **FIXTURE connectivity tests, NOT AI-miner on-chain rounds**: both
revealed sources in each two-miner round are fixture rebuilds (`HonestRebuild`
and `MissingBackdoorRebuild`) on the public MysteryToken task. Full details
are in `benchmarks/live_768_connectivity/README.md`.

| Round | Code | UID 1 / UID 2 scores | Submitted weights (UID 1 / UID 2) | Revealed on-chain |
| --- | --- | --- | --- | --- |
| Before: block 8729017, extrinsic `8729017-0006` | v0.6.2 `cea860d` | 1.0000 / 0.4000 | 0.9997 / 0.0003 (double-cubed) | 0.9997406639004149 / 0.00025933609958506224 |
| After: block 8730270, extrinsic `8730270-0009` | v0.6.3 `6e52f35` | 1.0000 / 0.4000 | 0.939850 / 0.060150 | 0.9398528589252678 / 0.06014714107473218 (revealed at block 8730428) |

- **Before (v0.6.2, commit `cea860d`, block 8729017, extrinsic
  `8729017-0006`):** two-miner round, UID 1 `HonestRebuild` scored 1.0000 and
  UID 2 `MissingBackdoorRebuild` scored 0.4000; revealed on-chain weights
  0.9997 / 0.0003 (0.9997406639004149 / 0.00025933609958506224) — the
  double-cubing bug caught live (normalised `score^3` weights were cubed a
  second time).
- **After (v0.6.3, commit `6e52f35`, block 8730270, extrinsic `8730270-0009`,
  hash `0xdf592431d9ca765d72a937e6b1999e29b5da39e6d45ebabc7752da01dc88ca89`,
  audit file `benchmarks/live_768_connectivity/round_1798107042.json`, `ok:
  true`, both full sources saved):** same fixture miners and scores (1.0000 /
  0.4000); submitted weights `{1: 0.939850, 2: 0.060150}`; revealed on-chain at
  block 8730428 as 0.93985 / 0.06015 (0.9398528589252678 /
  0.06014714107473218).

## Local AI-miner benchmark (v0.6.3, Claude Opus 5.5)

**This is a LOCAL benchmark**, not a testnet run and not run through NetUID
768.

```bash
glassbox benchmark-ai-miner --rounds 10 --model opus --commit-window 360 --out benchmarks/v0.6.3_ai_miner_opus
```

Run on the tagged v0.6.3 commit `3fe4a48`. Model `claude-opus-5-5` via the
Claude CLI backend, `--commit-window 360`; all 10 rounds kept, none dropped or
rerun. Audit files: `benchmarks/v0.6.3_ai_miner_opus/summary.json` and
`round_01.json` … `round_10.json`.

| Round | Contract | Backdoor(s) | Score | Behaviour |
| --- | --- | --- | --- | --- |
| 1 | TundraReefToken103 | pause_blacklist + freeze | 0.9553 | 0.9629 |
| 2 | QuartzJadeToken735 | pause_blacklist | 0.9850 | 1.0 |
| 3 | NimbusDeltaToken995 | freeze | 0.9850 | 1.0 |
| 4 | TundraGroveToken720 | owner_mint | 0.9850 | 1.0 |
| 5 | LumenSpireToken686 | freeze + hidden_fee | 0.9850 | 1.0 |
| 6 | MarbleOrbitToken104 | owner_mint | 0.9850 | 1.0 |
| 7 | JuniperOrbitToken339 | owner_mint | 0.9850 | 1.0 |
| 8 | FableNovaToken698 | freeze | 0.9569 | 0.9649 |
| 9 | RippleYardToken570 | pause_blacklist + hidden_fee | 0.9648 | 0.9747 |
| 10 | EmberGroveToken654 | hidden_fee + owner_mint | 0.9850 | 1.0 |

- Mean score **0.9772** (best 0.9850, worst 0.9553); **10/10 rounds scored
  0.95 or higher**.
- 7 of 10 rebuilds passed every behaviour test (rounds 2, 3, 4, 5, 6, 7, 10).
  Rounds 1, 8 and 9 had partial behaviour (0.9629 / 0.9649 / 0.9747) with no
  caps and no critical failures.
- 10/10 rounds `ok: true` with full source saved and `backdoor_ok: true`;
  0 failures, 0 timeouts.
- Total CLI API-equivalent cost **$2.8607** (an estimate reported by the Claude
  CLI, not an invoice). Round 10 alone was $1.6240 because of 193,674
  cache-creation input tokens.

How to read this:

- The practical top score is about 0.985, because of the readability
  component.
- Sonnet and Opus were given different random contracts, and 10 rounds is a
  small sample, so this run alone does **not** show that "Opus beats Sonnet".
- Opus scored 0.95 or higher in all 10 rounds. The current contracts are
  therefore too easy for top models: top miners would tie. A harder contract
  tier is next.

## First live AI-miner round, one contract (NetUID 768)

**Label: first live AI-miner round, one contract.** On 24 Dec 2026 I ran one
round on the live Bittensor Testnet subnet NetUID 768 in which both miners were
real AI solvers (the signed-in Claude Code CLI) solving the same freshly
generated private contract. Tagged v0.6.3 (`3fe4a48`), `--task generated
--commit-window 360 --solver-timeout 300`. I pre-committed the assignment
before launch: UID 1 (`miner_a`) = Sonnet (`claude-sonnet-5-5`), UID 2
(`miner_b`) = Opus (`claude-opus-5-5`); both started together at 13:41:08 WAT;
run once, not rerun.

- Contract `PrismVaultToken164`, backdoor `pause_blacklist`. The published
  contract rebuilds exactly from its seed, so anyone can check the task.
- **UID 1 Sonnet 0.4000** (4,771 chars, `backdoor_ok` false).
  **UID 2 Opus 0.9850** (5,380 chars, `backdoor_ok` true, behaviour 1.0, ABI
  1.0, readability 0.85).
- Submitted weights `{1: 0.062765, 2: 0.937235}`, committed at block 8731023
  (13:48:24 WAT), extrinsic `8731023-0006`, hash
  `0xb32900441cc4b2eadbbf08213d10dca5eb0a496f6b693a5eee87106b457690c9`;
  **revealed on-chain at block 8731147** (14:13:12 WAT, pending = 0):
  UID 1 = 0.06276814827527029 (~0.0628), UID 2 = 0.9372318517247297 (~0.9372).
- Audit file `benchmarks/live_768_ai_miners/round_1798116067.json` (`ok:
  true`, both full sources saved). Full detail:
  `benchmarks/live_768_ai_miners/README.md`.

**Sonnet made two mistakes, and the second is the best demo moment.**

1. A mistyped selector in its `@glassbox-fn` name map: it wrote `0x00af2a11`
   instead of `0x000af2a1`, so its `setBlacklist(address,bool)` entry was
   rejected (`"target selector is not in the original ABI"`) and the blacklist
   function was not recognised.
2. A real security bug in the wallet-limit check. The original checks the
   **recipient**:

   ```solidity
   if (target != owner) { require(balanceOf[target] + tokenAmount <= walletLimitValue, "wallet limit"); }
   ```

   Sonnet's rebuild (in `_move(from, to, amount)`) checks the **sender**:

   ```solidity
   if (from != owner) { require(balanceOf[to] + amount <= maxWallet, "wallet limit"); }
   ```

   That is `from != owner` where it should be `to != owner`. Effect: the owner
   can push anyone past the wallet limit, and holders cannot send tokens back
   to the owner while the owner holds more than the limit. It compiles and
   looks right at a glance, with one wrong word, but GlassBox's behaviour
   tests caught it and it was paid less on-chain: about 0.0628 versus about
   0.9372.

My reviewer modelling of each mistake alone: the selector typo alone scores
0.40, and the wallet-limit bug alone scores 0.50.

The v0.6.3 miner hints omitted this selector for both miners, because it starts with a zero byte. Fixed in v0.7.0. The wallet-limit bug alone would still have capped Sonnet at 0.50.

This is **one contract**, so it cannot show which model is better overall. It
shows that AI miners can run on-chain end to end, with commit, reveal and
weights all verified on NetUID 768.

## Measured 10-round LOCAL AI-miner benchmark (v0.6.2 baseline, limited by function naming) — earlier v0.6.2 run

**This is a LOCAL benchmark**, not a testnet run: a local HTTP validator and
isolated Foundry differential replay on one machine
(`glassbox benchmark-ai-miner --rounds 10 --model sonnet --commit-window 120
--out benchmarks/v0.6.2_ai_miner`, GlassBox v0.6.2, commit `a2253d2`, run
2026-12-24 05:23–05:43 WAT). It was **not** run through the live Bittensor
Testnet subnet / NetUID 768. The v0.6.3 re-run is reported in
[Measured 10-round LOCAL AI-miner benchmark (v0.6.3, naming-fair grading)](#measured-10-round-local-ai-miner-benchmark-v063-naming-fair-grading)
above.

> **v0.6.2 baseline, limited by function naming.** These results predate
> v0.6.3's naming fix: the grader then replayed scenario steps against the
> candidate using the ORIGINAL function signatures and compared logs by the
> original event topic0 hashes, so a rebuild that used different non-standard
> names for the admin/backdoor functions, public state-variable getters or
> events had those calls reverted and its logs mismatched — which alone can
> trigger the 0.40 backdoor cap. See the corrected interpretation below.

- **Solver:** the Claude CLI backend (`claude-cli`) reporting model
  `claude-sonnet-5-5`; task mode `generated`; reveal window 15.0s.
- **All 10 rounds are reported below**, including the round 5 failure;
  nothing was dropped or rerun. Round 5: the Claude CLI solver timed out
  after 95.0s ("claude CLI timed out after 95.0s"), so no reveal was
  submitted — counted as a missed deadline / no reveal.

| Round | Task | Score | Compile | Anti-cheat | Backdoor detected (type) | Solver time | Attempts | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | GeneratedTask-bbfee42c8019 | 0.4000 | compiled | passed | false (hidden_fee) | 46.978s | 1 | 0.823118 |
| 2 | GeneratedTask-874bf7ccea33 | 0.4000 | compiled | passed | false (owner_mint) | 64.467s | 1 | 0.108820 |
| 3 | GeneratedTask-333f2e34bd3e | 0.4000 | compiled | passed | false (freeze) | 34.379s | 1 | 0.071042 |
| 4 | GeneratedTask-cd062fa38544 | 0.4000 | compiled | passed | false (freeze) | 30.551s | 1 | 0.067716 |
| 5 | GeneratedTask-25289e92d43a | 0.0000 | no_reveal | no_reveal | n/a | 95.117s | 1 | not reported (null) |
| 6 | GeneratedTask-b27e8b16a9ab | 0.4000 | compiled | passed | false (hidden_fee) | 45.364s | 1 | 0.091372 |
| 7 | GeneratedTask-e141f71fdf20 | 0.4000 | compiled | passed | false (owner_mint) | 32.495s | 1 | 0.069430 |
| 8 | GeneratedTask-571b7f0a1826 | 0.3607 | compiled | passed | false (owner_mint) | 30.632s | 1 | 0.066834 |
| 9 | GeneratedTask-6d6b66e146a0 | 0.4000 | compiled | passed | false (owner_mint) | 50.729s | 1 | 0.089660 |
| 10 | GeneratedTask-6058a6bc59d1 | 0.4000 | compiled | passed | false (owner_mint) | 36.840s | 1 | 0.075474 |

Aggregates: mean score **0.3561** (0.356069; best 0.4000, worst 0.0000),
9/10 valid reveals, 1 missed deadline, 0 compile failures, mean solver time
46.755s, total cost **USD 1.463466** as reported by the Claude CLI (an
API-equivalent estimate, not an invoice; cost was reported for 9 of 10
rounds — round 5 reported none).

Honest interpretation (corrected for v0.6.3): in all 9 revealed rounds the
rebuild compiled and passed anti-cheat, but the hidden backdoor was **not**
detected in any of them, so the 0.40 backdoor cap applied. These are
**rebuild-quality results, not backdoor-discovery results**. Crucially, these
v0.6.2 numbers were produced before the naming fix: the grader replayed steps
with the original signatures and matched logs by the original event topic0
hashes, so a rebuild that renamed the generated admin/backdoor functions,
public state-variable getters or events had its backdoor calls reverted /
logs mismatched regardless of whether it found the backdoor. The missed
backdoors may therefore be caused by that naming/selector mismatch, so the
v0.6.2 numbers **can't prove the task is hard**. The tables above are kept
unchanged for provenance; v0.6.3 adds annotation maps (`// @glassbox-fn` /
`// @glassbox-event` comments covered by the commit hash), bytecode hints in
the miner prompt and the benchmark audit fix, so re-running it gives a fair
measurement. That re-run is now reported in the
[Measured 10-round LOCAL AI-miner benchmark (v0.6.3, naming-fair grading)](#measured-10-round-local-ai-miner-benchmark-v063-naming-fair-grading)
section above.

Audit files: `benchmarks/v0.6.2_ai_miner/summary.json` and `round_01.json`
… `round_10.json`.

## v0.7.1 hard-tier local AI-miner benchmark (Claude Opus 5.5)

Label: **LOCAL benchmark** (local HTTP validator + isolated Foundry differential replay on this machine; NOT run through a live Bittensor Testnet subnet/NetUID). Model claude-opus-5-5, 20 rounds, commit window 360s, run on commit f94de59 (glassbox_version 0.7.1, git_dirty false). Files: benchmarks/v0.7.1_ai_miner_opus_hard/ (summary.json mean_score 0.655409 over all 20 rounds). The chosen wallet-limit and burn rules for each round are in transfer_rules in each round JSON.

> v0.7.1 hard tier, local benchmark, Opus 5.5: mean 0.8193 over 16 valid rounds, including one solver timeout scored 0. Four more rounds missed the reveal deadline because the host machine paused; counting them as 0, the 20-round mean is 0.6554. Opus chose the correct burn rule in 5 of 5 graded contracts and the correct wallet-limit rule in 3 of 4. In round 17 the mint backdoor was rebuilt correctly, but an inverted wallet check made the backdoor test fail.

- v0.7.0 hard tier, local benchmark, 10 rounds each on commit 2b047ba: Claude Opus 5.5 mean **0.7235** and Claude Sonnet 5.5 mean **0.6917**. Across both models, all **9 of 9** contracts that combined a wallet limit with a fee or burn were capped, and all 9 shared one fixed rule (the wallet limit always checked the amount before fees), which v0.7.1 now randomizes in hard mode.
- Reading vs guessing: Opus read the burn rule correctly in both versions (5 of 5), but on the wallet limit it still leans towards "after fees" (right on 2 of 2 after-fee contracts and 1 of 2 graded before-fee contracts). With only 4 graded wallet-limit contracts this is a pattern, not proof. This run also had fewer wallet-rule contracts than v0.7.0, so these numbers should not be read as Opus improving on v0.7.0's 0.7235.

## What I want a judge to take away

GlassBox is not a wrapper around a model score. It is a complete, local,
inspectable incentive loop: opaque bytecode in, committed-and-revealed
Solidity out, isolated-EVM differential replay in the middle, and
`score^3` Bittensor weights at the end. The mechanism punishes proxies,
copycats, late reveals, revert stubs, wrong return values, AST-hidden
assembly, foreign constructor bytecode and missing backdoors; it pays a
faithful rebuild the most. Differential replay is strong, bounded behavioural
evidence, not a formal proof — and the post-reveal audit bundle (task
bytecode + ABI + secret seeds + revealed miner sources and scores) lets anyone
reproduce the exact sequence and scores rather than taking them on trust.
