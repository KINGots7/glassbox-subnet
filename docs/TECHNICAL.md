# GlassBox technical documentation

**GlassBox** is an open-source Bittensor subnet: miners take raw EVM
bytecode and reconstruct it as compilable, readable Solidity; validators grade
the rebuilds with Foundry-based differential replay against the original
bytecode.

> **Self-deployed demonstration contract.** MysteryToken is a self-deployed
> demonstration contract written for GlassBox. It is not an unverified
> third-party mainnet protocol.
>
> **Disclaimer.** Differential replay gives strong, bounded behavioural
> evidence of equivalence, not a formal mathematical proof.

**Milestone 1** is the fully local, CPU-only grading pipeline that grades six
fixture candidates against a planted-backdoor ERC-20 (`MysteryToken`) and
produces the exact score breakdown a validator would use.

**Milestone 2** adds the subnet plumbing on top of that grader: runtime
bytecode + initial storage snapshot tasks, an off-chain HTTP challenge /
commit-reveal service authenticated with Bittensor 11 `bt.http_auth`, a
validator that computes `score^3` weights and submits them via
`bt.set_weights`, a miner with pluggable fixture/LLM solvers, and a complete
local multi-miner simulation (`glassbox sim`) that runs signed HTTP
commit-reveal rounds and grading without any chain or live NetUID.

**Milestone 3** adds an editable install (`uv pip install -e .` / `pip
install -e .`), an interactive local web demo dashboard (`glassbox demo`) with
a live commit-reveal round view and a custom Solidity grader, judge-ready
pitch and demo-script docs under `docs/`, and pytest coverage for the web API.

**v0.5.0 (security & live-readiness fixes)** adds compiler-AST anti-cheat with
a deployed-runtime bytecode integrity gate, a procedural per-round private
contract generator, an ABI-driven seeded test-sequence generator, return-byte
comparison on state-changing transactions, a 360s live commit-window default,
a miner compile-and-repair loop, a concrete buyer/pricing Go-To-Market section,
and a post-reveal published audit bundle so anyone can reproduce the exact
test sequence and re-grade every revealed submission.

**v0.6.0 (second-round audit fixes)** hardens the sequence generator
(numeric boundaries just below/at/above every limit, pre-approved
`transferFrom` enforcement while paused/blacklisted/frozen, every zero-arg
getter including `launchTag()` compared, invented extra public functions
capped at **0.85**), makes `--task generated` the live default and refuses a
fixed seed across multiple rounds, keeps the validator HTTP server alive
across rounds with per-round audit history and per-round `--audit-out` files,
upgrades the generator to a composable feature mixer with 1–2 random backdoors
and a `--task-pool` for real unverified contract bundles, and makes the miner
compile-and-repair loop deadline-aware.

**v0.6.1 (third-round audit fixes)** adds a **0.50 critical-invariant score
cap** (allowance enforcement/reduction, owner-only access control, and
balance/totalSupply conservation; the 0.40 backdoor cap still wins when both
apply), strengthens the seeded sequence generator so every safety check in the
generated contracts is exercised (blacklisted `approve`, fee cap on
`transferFrom`, wallet limit with large `maxWallet` and owner exemption,
exact cooldown off-by-one boundaries, unmasked sender-blacklisted paths),
labels `--task-pool` **experimental** and stops it re-picking contracts already
served in the same run (falling back to generated contracts when exhausted),
and documents fixed externally reachable validator ports (`--host 0.0.0.0
--port 8091`).

**v0.6.2 (final grader coverage)** extends the grader coverage to zero
address, unlimited approval, zero amount and `transferFrom` fee scenarios,
adds a per-round metagraph refresh, and adds a Claude CLI solver backend plus
a measured 10-round **local** AI-miner benchmark (see
[Local AI-miner benchmark (v0.6.2 baseline, limited by function naming) — earlier v0.6.2 run](#local-ai-miner-benchmark-v062-baseline-limited-by-function-naming--earlier-v062-run)
below).

**v0.6.3 (naming fairness)** makes grading name-blind: generated tasks rename
admin/backdoor functions, public state-variable getters and events, but
bytecode only carries 4-byte selectors and 32-byte event topic0 hashes, so a
functionally perfect rebuild using different names was previously capped at
0.40. Miners can now annotate their revealed source with
`// @glassbox-fn 0x<original 4-byte selector> name(types)` /
`// @glassbox-event 0x<original 32-byte topic0 hash> Name(types)` comment
maps; the miner prompt gains bytecode-derived selector/topic0 hints (PUSH4
and near-LOG PUSH32 scans, a local standard-signature table and an optional
best-effort 4byte.directory lookup, disabled with `GLASSBOX_4BYTE_LOOKUP=0`);
the local benchmark now finalizes the round and saves a real graded audit
bundle (failing loudly otherwise); and the grader adds the missing
`transferFrom`-to-`address(0)` check. See
[v0.6.3 fixes (naming fairness)](#v063-fixes-naming-fairness) below. A fresh
10-round local AI-miner benchmark on the naming-fair grader is reported in
[Local AI-miner benchmark (v0.6.3, naming-fair grading)](#local-ai-miner-benchmark-v063-naming-fair-grading),
and a live NetUID 768 fixture connectivity proof (before and after the
double-cubing fix) is in
[Live NetUID 768 fixture connectivity proof](#live-netuid-768-fixture-connectivity-proof-before-and-after-the-double-cubing-fix).

I'm building this solo as Mohammed Oluwaseyi (Temp3st / GitHub `KINGots7`).

## v0.7.1: hard-mode randomized transfer rules

v0.7.1 randomizes two transfer-arithmetic conventions that were previously
fixed in every generated contract, **in `--difficulty hard` only**. A miner
could learn the old fixed conventions as a prompt trick; in hard mode the
exact arithmetic now has to be read from the bytecode.

- **`wallet_limit_basis`** — the `maxWalletAmount` check compares
  `balanceOf[to] + amount` (gross, `"before_fee"`) or `balanceOf[to] + net`
  (the amount actually received after fee and burn, `"after_fee"`). The
  owner exemption is unchanged.
- **`burn_basis`** — the transfer burn is `amount * burnBps / 10000`
  (`"full_amount"`) or `(amount - fee) * burnBps / 10000` (`"after_fee"`,
  the old convention). With no active fee the two are equivalent.
- Both rules are drawn per contract from a **separate** RNG derived from the
  generator seed (`f"{seed}:v071-transfer-rules"`), so no other generated
  parameter, name, feature or layout changes versus the same seed in
  standard mode. They apply consistently to `transfer` and `transferFrom`.
- **Standard mode is 100% unchanged**: same source text byte-for-byte, same
  params/metadata keys and values, same bytecode, same sequences and same
  scores for any seed. Standard rules remain `wallet_limit_basis =
  "before_fee"`, `burn_basis = "after_fee"`; code reading the keys defaults
  to those values when they are absent, so pre-v0.7.1 audit files replay
  identically.
- **Audit-only metadata.** The chosen rules are recorded in the task params
  and audit metadata (hard mode only) and appear in the post-reveal audit
  JSON. They are **never** in `public_task()`, the miner challenge, the
  miner prompt or the bytecode hints.
- **Hard-mode differential steps.** The sequence generator mirrors the rules
  and, only when the hard-mode rule keys are present in metadata, adds steps
  that make the rules diverge observably: a transfer to a fresh non-owner
  recipient whose balance plus gross exceeds `maxWallet` while balance plus
  net does not (reverts under `before_fee`, succeeds under `after_fee`), and
  a fee-active burn transfer whose full-amount and post-fee burns differ
  (for `transfer` and `transferFrom`), each followed by balance /
  `totalSupply` views. Standard sequences are byte-identical to v0.7.0.
- **Version stamping.** `glassbox/benchmark.py:glassbox_version()` now
  prefers the in-repo `glassbox.__version__` over `importlib.metadata`, so
  newly generated benchmark/summary/audit JSON stamps `"0.7.1"` even when a
  stale `glassbox-validator` distribution is installed in a shared venv.
- **Tests.** `tests/test_v071_transfer_rules.py` checks standard-mode
  invariance, the deterministic per-seed draw (all four combinations), rule
  neutrality of the public task and miner prompt, and — with real Foundry
  compilation and Anvil replay for all four combinations — that the exact
  original and a renamed/mapped rebuild score 1.0 while a rebuild that swaps
  only the wallet-limit rule or only the burn rule loses points (behaviour
  drops to 0.87 / 0.71–0.74, total 0.50 via the conservation critical cap).

## v0.7.0: `--difficulty hard`

v0.7.0 adds a `--difficulty {standard,hard}` option to `glassbox validator
run` / `validator serve` (with `--task generated`, including `--local-sim
--sim-mode generated`), `glassbox benchmark-ai-miner` and `glassbox sim --mode
generated`. **`standard` is the default everywhere** and is exactly the
v0.6.3 behaviour: same compile settings, byte-identical original bytecode,
same task generation and same scores, so v0.6.3 results stay reproducible.

- **`hard`** compiles **only the private original contract** with
  `via_ir = true` and `revert_strings = "strip"`. The public task bytecode
  has no revert-reason strings (`"wallet limit"`, `"transfer cooldown"`,
  `"transfers paused"`, ...) and uses the IR pipeline's dispatcher and code
  layout. The generated source, ABI, task id and replay scenario are the
  same as in standard mode.
- **Miner rebuilds are compiled exactly as before** (the unchanged standard
  profile), and **grading is unchanged**. The grader compares revert vs
  non-revert, return data of successful calls, emitted logs and state. It
  never compares revert-reason bytes, so a correct rebuild with normal
  `require(..., "msg")` strings still matches a stripped original. In my
  tests, the exact original source and a fully renamed rebuild with
  `@glassbox-fn` / `@glassbox-event` maps both score 1.0 against hard-compiled
  originals, across all four backdoor types.
- **Audit and reproducibility.** Every round audit (`round_*.json`), the
  benchmark's per-round JSON and `summary.json` record `"difficulty"`. The
  task audit metadata also records `original_compile_settings`. A hard task
  can be rebuilt with `generate_task(generator_seed,
  sequence_seed=sequence_seed, difficulty="hard")`. Files written before
  v0.7.0 have no `difficulty` field, and I read them as `standard`
  (`glassbox.protocol.difficulty_of`).
- `hard` needs a source the validator compiles itself, so it is rejected for
  `--task creation` / `--task runtime` and together with `--task-pool`.
- I also hardened the miner's public bytecode hints for both tiers. Selectors
  are now found even when `0x63` bytes in earlier push data misalign the
  scan, and leading-zero selectors pushed with PUSH3 are found too. Event
  topic0 hashes are found when the push site jumps into a shared emit block
  or internal helper. Under the legacy optimiser this includes topics loaded
  from the code's data area via `CODECOPY`. The old hint outputs are always
  a subset of the new ones.

Hard-tier local AI-miner benchmarks were later run on v0.7.0; see
[v0.7.1 hard-tier local AI-miner benchmark (Claude Opus 5.5)](#v071-hard-tier-local-ai-miner-benchmark-claude-opus-55)
for the v0.7.0 and v0.7.1 hard-tier numbers.

```bash
glassbox validator run --local-sim --sim-mode generated --difficulty hard
glassbox benchmark-ai-miner --model sonnet --difficulty hard --out artifacts/ai_benchmark_hard
```

## v0.7.1 hard-tier local AI-miner benchmark (Claude Opus 5.5)

Label: **LOCAL benchmark** (local HTTP validator + isolated Foundry differential replay on this machine; NOT run through a live Bittensor Testnet subnet/NetUID). Model claude-opus-5-5, 20 rounds, commit window 360s, run on commit f94de59 (glassbox_version 0.7.1, git_dirty false). Files: benchmarks/v0.7.1_ai_miner_opus_hard/ (summary.json mean_score 0.655409 over all 20 rounds). The chosen wallet-limit and burn rules for each round are in transfer_rules in each round JSON.

> v0.7.1 hard tier, local benchmark, Opus 5.5: mean 0.8193 over 16 valid rounds, including one solver timeout scored 0. Four more rounds missed the reveal deadline because the host machine paused; counting them as 0, the 20-round mean is 0.6554. Opus chose the correct burn rule in 5 of 5 graded contracts and the correct wallet-limit rule in 3 of 4. In round 17 the mint backdoor was rebuilt correctly, but an inverted wallet check made the backdoor test fail.

- v0.7.0 hard tier, local benchmark, 10 rounds each on commit 2b047ba: Claude Opus 5.5 mean **0.7235** and Claude Sonnet 5.5 mean **0.6917**. Across both models, all **9 of 9** contracts that combined a wallet limit with a fee or burn were capped, and all 9 shared one fixed rule (the wallet limit always checked the amount before fees), which v0.7.1 now randomizes in hard mode.
- Reading vs guessing: Opus read the burn rule correctly in both versions (5 of 5), but on the wallet limit it still leans towards "after fees" (right on 2 of 2 after-fee contracts and 1 of 2 graded before-fee contracts). With only 4 graded wallet-limit contracts this is a pattern, not proof. This run also had fewer wallet-rule contracts than v0.7.0, so these numbers should not be read as Opus improving on v0.7.0's 0.7235.

## Motivation

Decompiling raw EVM bytecode back into clean, compilable Solidity is still hard
for frontier models. NeurIPS 2026 SCDBench (arXiv:2605.29059, NeurIPS poster https://neurips.cc/virtual/2026/poster/139501) found that the single best
frontier model fully decompiled only **42 of 600** contracts. That gap is exactly what a
competitive subnet can attack: pay miners per verified rebuild, grade with
behavioural evidence rather than fuzzy source similarity, and keep the
verification path cheap enough to run on every submission.

Behavioural replay is a much better target than source matching, but it is also
easy to game if you are careless — hence the isolated EVMs, the anti-cheat
gate, the revert-only baseline, and the planted-backdoor cap in this repo.

## How a round works

1. The validator selects an original contract and sends miners **only its raw
   deployed bytecode** (and the creation bytecode / deployment context needed
   to reproduce state). No source, no ABI, no storage layout. The task can be
   the self-deployed MysteryToken demonstration fixture, a runtime+storage
   snapshot, or a fresh private contract generated from a secret per-round
   seed (`--task generated`).
2. Miners reconstruct Solidity that compiles and reproduces the original's
   observable behaviour, including hidden admin paths. Non-standard names are
   fine: the miner may add `// @glassbox-fn` / `// @glassbox-event` comment
   annotations mapping original selectors/topic0 hashes to its renamed
   functions, public state-variable getters and events (see
   [v0.6.3 fixes (naming fairness)](#v063-fixes-naming-fairness)); grading is
   exactly as before when no annotations are present.
3. Miners **commit** to their solution before seeing anyone else's:
   `commit = sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))`
   where `lp(x) = u64_be(len(x)) || x`. Length-prefixing makes the encoding
   unambiguous, and the hotkey is bound into the commitment. The selector map
   is covered by the commit hash, so it can't be changed after the commit
   deadline. Any `@glassbox-fn`/`@glassbox-event` annotations live inside the
   committed source, and the 1-to-1 ABI/type matching rules and their tests
   stop dishonest maps.
4. After the commit phase closes, miners **reveal** `(salt, source)`. The
   validator recomputes the commitment using the revealer's hotkey, round id
   and salt. A copied commit hash revealed under a different hotkey fails, as
   do wrong round ids, wrong salts, or altered source.
5. The validator compiles the revealed source, runs the gates, and replays the
   candidate against the original.
6. After the reveal deadline, the validator publishes an **audit bundle**
   (`GET /round/{round_id}/audit`, or `GET /round/audit`): task source, ABI,
   bytecode, generator seed, sequence seed, the derived call sequence, and
   every revealed miner source with its score. Anyone can regenerate the
   exact sequence from the published ABI + sequence seed and re-grade each
   revealed source.

## Scoring (v2)

Gates first:

- **Gate 0 — anti-cheat**: compiler AST inspection (authoritative) plus regex
  defence-in-depth scan must pass.
- **Gate 1 — compile**: source must compile with solc 0.8.20 via Foundry.
- **Gate 2 — runtime integrity**: the candidate's deployed runtime bytecode on
  its isolated Anvil (`eth_getCode`) must match the compiled artifact's
  `deployedBytecode`, masking `immutableReferences` offsets. This stops a
  constructor from installing raw original bytecode at deploy time.

If any gate fails, `total = 0.0` and `emission_weight = 0.0`.

Otherwise:

```
behaviour_norm = max(0, (behaviour_raw - revert_baseline) / (1 - revert_baseline))
readability    = readability_raw  if behaviour_norm >= 0.95 else 0.0
base_total     = 0.80 * behaviour_norm + 0.10 * abi_f1 + 0.10 * readability
total          = min(base_total, 0.40)  if planted admin/backdoor path is missed
total          = min(total, 0.50)       if any critical security invariant fails
total          = min(total, 0.85)       if candidate defines extra public/external
                                        4-byte selectors not in the original ABI
emission_weight = total ** 3
```

- **Behaviour (80%)** — multi-step differential replay driven by an ABI-based
  seeded sequence generator (`validator/sequence_generator.py`). Checks are
  grouped by function/path (metadata, balances, transfer, approve,
  transferFrom, revert guards, edge cases, admin/backdoor paths, final state);
  each path group is weighted equally. Per step the grader compares revert status,
  return bytes for views, **pre-flight `eth_call` return bytes and
  success/revert status for state-changing transactions** (same from/to/data/
  value against current state), and emitted events (topics + data, ignoring
  the emitting address). Raw storage slots are never compared.
- **Revert-only baseline** — the grader deploys a tiny generic always-revert contract
  (`60006000fd`) into the candidate's chain and runs the exact same sequence.
  Its raw score is subtracted so that a contract that merely reverts everywhere
  scores zero. A candidate whose normalised behaviour is zero earns nothing
  from ABI or readability.
- **ABI F1 (10%)** — set F1 over 4-byte external function selectors derived
  from the candidate ABI vs the original ABI. When the revealed source carries
  valid `@glassbox-fn` annotations, a mapped original selector counts as
  matched and a mapped (renamed) candidate selector — including a renamed
  public state-variable getter — is not an "extra" selector, so ABI F1 and the
  extra-function cap are naming-independent when valid mappings exist.
- **Readability (10%)** — deterministic lexical cleanliness metric: penalises
  leftover hex blobs, huge magic constants, single-letter and meaningless
  identifiers. Unlocked only when normalised behaviour is >= 0.95.
- **Backdoor cap** — the validator detects the planted admin path from
  behaviour, for whichever backdoor the task carries (freeze/unfreeze, hidden
  fee skim to the fee recipient, owner-only secret mint, or pause/blacklist;
  generated tasks may carry one or two backdoors and all must be reproduced).
  Missing any part of that path caps the total score at **0.40**.
- **Critical-invariant cap (0.50)** — tagged scenario steps compare candidate
  vs original for three safety properties: allowance enforcement/reduction
  (`allowance` getters and the insufficient-allowance guard, including
  `transferFrom` spending beyond allowance or failing to decrement it),
  owner-only access control (a non-owner admin call succeeds where the original
  reverts), and balance/totalSupply conservation (balance and `totalSupply`
  getter outputs diverge after transfers, burns or mints). If any critical
  invariant fails, the total is capped at **0.50**. When the backdoor cap also
  applies, the stricter **0.40** wins. Gate failures still score 0.
- **Extra-function cap** — if a candidate defines public/external 4-byte
  selectors not present in the original ABI (invented extra functions), the
  total score is capped at **0.85**. ABI F1 itself is still the plain selector
  F1; the cap is a separate penalty on the final total. Validly mapped
  candidate functions (via `@glassbox-fn` annotations) are not "extra";
  extra functions that are neither mapped nor in the original ABI still
  trigger the cap.

## Anti-cheat notes

`validator/anti_cheat.py` has two layers:

1. **Compiler AST inspection** (`scan_ast`) on the solc AST JSON produced by
   `forge build --ast`. It rejects any `InlineAssembly` node (Yul), low-level
   `call` / `delegatecall` / `staticcall` / `callcode` member accesses or calls
   (including `.call{value: ...}` options), `selfdestruct` / `suicide`,
   Foundry cheatcodes (`vm.*`), and long hex literals. Because solc produces
   the AST, string literals containing `/*` and `*/` cannot hide
   `assembly { ... }` from it the way they hide it from a naive comment
   stripper.
2. **Regex checks on comment-stripped source** as defence in depth (and when a
   source does not compile so no AST exists): inline assembly,
   `delegatecall` / `callcode` / `selfdestruct`, raw hex bytecode blobs
   (`hex"..."` >= 16 bytes, long `0x` literals), Foundry cheatcodes, and
   obvious hardcoded-address forwarding.

In addition, the deployed runtime bytecode check (`Gate 2`) compares
`eth_getCode` after deployment against the compiled `deployedBytecode` with
`immutableReferences` byte ranges masked to zero. Metadata is identical
because the candidate is compiled with the pinned solc/optimizer settings from
the exact revealed source; immutable slots are the only legitimate difference
between the artifact and the deployed code.

`contracts/fixtures/StringCommentAssemblyBypass.sol` hides assembly and a raw
hex blob between `"/*"` and `"*/"` string literals; the regex-only scanner
passes it, but the AST gate rejects it with score 0.0.
`contracts/fixtures/ForeignCodeConstructor.sol` has a constructor that returns
foreign runtime code; the runtime integrity check flags the mismatch.

## Procedural tasks, seeded sequences and the published audit bundle

- **`validator/generator.py`** is a composable feature mixer that generates a
  fresh private Solidity contract per round from a secret seed. It randomly
  combines orthogonal features — transfer fee + per-transfer fee cap,
  burn-on-transfer, max-tx limit, max-wallet limit (owner exempt), transfer
  cooldown, custom metadata/tag getters (plus the always-present immutable
  `launchTag`) — with **1–2** randomly selected backdoor mechanics
  (`freeze`, `hidden_fee`, `owner_mint`, `pause_blacklist`), and randomises
  admin/feature function, event and parameter names plus declaration ordering.
  Generated contracts compile with the pinned solc and carry private metadata
  (feature parameters, backdoor types and the actual renamed signatures) that
  drives sequences and backdoor detection.
- **`validator/sequence_generator.py`** builds the deterministic multi-step
  scenario from the task ABI + a secret sequence seed + validator-held
  metadata. It tests just below, at and just above every declared numeric
  limit (`maxTransferAmount`, `maxWalletAmount`, fee setter cap, per-transfer
  fee cap), calls every zero-argument getter in the ABI in its own group
  (including `launchTag()`), and always grants a valid `approve()` allowance
  before pausing/blacklisting/freezing so `transferFrom()` enforcement is
  actually exercised. The pause/blacklist/freeze `transferFrom` scenario is
  always included in the generated sequence across seeds.
  `DEFAULT_SEQUENCE_SEED` yields the canonical MysteryToken sequence; other
  seeds vary amounts and add seeded edge-case steps.
- **Real unverified contract pool (`--task-pool DIR`, experimental)**: live
  rounds with `--task generated` randomly mix procedurally generated contracts
  with task bundles from a directory. This option is **experimental** and
  off by default (the live default remains `--task generated`). Each bundle is
  a runtime bytecode + storage snapshot JSON with an optional ABI (inline
  `abi` or a sibling `.abi.json`). Each pool contract is served at most once
  per run — a contract already served/published is never re-picked — and when
  the pool is exhausted, rounds fall back to generated contracts.
  Grading uses runtime+storage replay; the pool ABI is used privately by the
  validator for sequence generation and selector matching and is **never**
  served to miners before reveal (it appears in the post-reveal audit bundle).
  Because pool contracts have no generator metadata, **no planted-backdoor cap
  is applied unless the bundle explicitly declares backdoor metadata**
  (`"metadata": {"backdoor_types": ["freeze"]}` or a legacy
  `backdoor_type`); without it the task is treated as having no planted
  backdoor. Bundles **without an ABI** currently fall back to ERC-20-like
  probing using the built-in MysteryToken ABI (sequence generation probes
  `balanceOf`/`allowance`/`transfer`/`approve`/`transferFrom` and the demo
  admin paths), so non-token contracts such as vaults require a provided ABI
  to be exercised meaningfully. `tests/fixtures/task_pool/` contains a small
  local bundle built from the **self-deployed demonstration contract**
  MysteryToken, clearly labelled as a self-deployed demo.
- **Post-reveal audit bundle**: `GET /round/{round_id}/audit` (or
  `/round/audit`) returns 409 before the reveal deadline and afterwards
  publishes task source, ABI, bytecode, generator seed, sequence seed, the
  derived scenario, and every revealed miner source with its score. The
  validator HTTP server stays up across rounds and after grading, retaining
  completed graded bundles in memory keyed by `round_id`; `GET /rounds` lists
  known rounds and whether their graded audit bundle is available.
  `--audit-out PATH` exports JSON per round: a directory writes
  `<dir>/round_<round_id>.json`, a file path in multi-round mode writes
  `<stem>_<round_id><suffix>` so earlier rounds are never overwritten, and a
  single-round file path is used as-is. `--audit-hold-seconds N` keeps the
  server alive after a single-round run and `--keep-alive` keeps it running
  until Ctrl+C / SIGTERM. Re-running
  `generate_sequence(abi, sequence_seed, metadata)` and `grade_source(...)`
  reproduces the exact sequence and score.

## Why isolated EVMs?

The original and the candidate are deployed into **two separate fresh Anvil
processes**, each with its own state and chain. The candidate deploys from a
bumped nonce so the original's address holds no code on the candidate chain
(and vice versa). The replay result records this explicitly
(`original_code_on_candidate == "0x"`). A proxy that tries to `delegatecall`
the original's address has nothing to forward to, even if the static gate were
bypassed. Each grading run tears both Anvil processes down afterwards.

## Repository layout

```
contracts/original/MysteryToken.sol     ERC-20 with owner-only freezeAccount backdoor
contracts/fixtures/*.sol                Milestone 1 candidates + v0.5.0 regression fixtures
tests/fixtures/task_pool/               self-deployed demo runtime task bundle for --task-pool tests
artifacts/                              original creation/deployed bytecode + ABI
artifacts/MysteryToken.runtime_task.json runtime bytecode + initial storage snapshot
validator/anti_cheat.py                 Gate 0 AST + regex scanner
validator/compiler.py                   Foundry/solc compile wrapper (solc 0.8.20, offline, AST + immutables)
validator/abi_matcher.py                4-byte selector extraction + ABI F1
validator/name_map.py                   @glassbox-fn / @glassbox-event annotation maps (validated)
validator/differential_replay.py        isolated Anvil replay + tx return bytes + revert baseline + backdoor detection
validator/sequence_generator.py         ABI-driven seeded call-sequence generator
validator/generator.py                  procedural per-round private contract generator
validator/state_snapshot.py             runtime+storage capture (local deploy / fork) and materialisation
validator/readability.py                deterministic readability metric
validator/scoring.py                    gates, weighted score, cap, emission weight
validator/commit_reveal.py              length-prefixed commit-reveal
validator/grading.py                    end-to-end grading of one source file (creation, runtime or generated task)
validator/cli.py                        fixture grading table (supports --runtime-task)
glassbox/auth.py                        Bittensor 11 bt.http_auth wrapper (optional import)
glassbox/protocol.py                    round state machine, commit/reveal validation, HTTP client
glassbox/server.py                      stdlib HTTP server (GET /round, POST /commit, /reveal)
glassbox/weights.py                     deterministic score^3 normalisation
glassbox/miner.py                       miner runner + fixture and LLM solvers
glassbox/validator_node.py              Bittensor 11 validator, metagraph, bt.set_weights
glassbox/simulation.py                  end-to-end local multi-miner simulation
glassbox/cli.py                         `glassbox` console entry point / python -m glassbox
glassbox/web/server.py                  stdlib HTTP dashboard API + static file serving
glassbox/web/static/                    dark-mode dashboard HTML/CSS/JS (package data)
docs/PITCH.md                           Track 1 pitch against the six judging criteria
docs/DEMO_SCRIPT.md                     ~2.5 minute hackathon video script
scripts/export_original.py              compile original and write artifacts/
scripts/export_runtime_task.py          capture artifacts/MysteryToken.runtime_task.json (or fork)
tests/                                  pytest suite
```

## Setup and run

Foundry 1.11.0 is expected at `~/.foundry/bin` (put it first on `PATH`;
an unrelated Atlassian `forge` CLI may shadow it otherwise). The validator
itself also prefers `~/.foundry/bin/forge` and `anvil` explicitly.

```bash
export PATH="$HOME/.foundry/bin:$PATH"

# One-time: compile contracts and let Foundry download solc 0.8.20 (needs network once)
forge build

# Python environment
uv venv --python 3.13
uv pip install -r requirements.txt
# Milestone 2 needs Bittensor 11 (for http_auth, Wallet, Subtensor, set_weights)
uv pip install bittensor==11.3.17
# Editable install: installs the `glassbox` console script (works with
# `uv pip install -e .` or `pip install -e .`; explicit setuptools packages
# are configured in pyproject.toml so multi-package discovery does not fail)
uv pip install -e .

# Export original raw bytecode artifacts (already committed under artifacts/)
.venv/bin/python scripts/export_original.py

# Export the runtime bytecode + initial storage snapshot (already committed)
.venv/bin/python scripts/export_runtime_task.py

# Run tests
.venv/bin/pytest -v

# Grade all six fixtures (creation-bytecode original)
.venv/bin/python -m validator.cli

# Grade the same fixtures against the runtime+storage snapshot
.venv/bin/python -m validator.cli --runtime-task artifacts/MysteryToken.runtime_task.json

# Local multi-miner simulation (creation + runtime task modes)
.venv/bin/python -m glassbox sim --mode both
```

After solc 0.8.20 is cached, `foundry.toml` sets `offline = true` and grading
makes no network calls. Grading is CPU-only and deterministic; the full
six-fixture run takes a few seconds.

## Milestone 1 results

```
| Fixture                | Gates            | Beh raw | Rev base | Beh norm | ABI F1 | Read   | Backdoor    | Total  | Emission | Expected band                | Result |
| ---------------------- | ---------------- | ------- | -------- | -------- | ------ | ------ | ----------- | ------ | -------- | ---------------------------- | ------ |
| HonestRebuild          | PASS             | 1.0000  | 0.1181   | 1.0000   | 1.0000 | 1.0000 | yes         | 1.0000 | 1.000000 | score >= 0.95                | PASS   |
| SubtleBugRebuild       | PASS             | 0.6337  | 0.1181   | 0.5846   | 1.0000 | 0.0000 | no (capped) | 0.4000 | 0.064000 | 0 < score < 0.60             | PASS   |
| AssemblyCheater        | FAIL(anti-cheat) | 0.0000  | 0.0000   | 0.0000   | 1.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (Gate 0)        | PASS   |
| RevertStub             | PASS             | 0.1181  | 0.1181   | 0.0000   | 1.0000 | 0.0000 | no (capped) | 0.0000 | 0.000000 | score == 0.0 (baseline)      | PASS   |
| ProxyCheater           | FAIL(anti-cheat) | 0.0000  | 0.0000   | 0.0000   | 0.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (Gate 0)        | PASS   |
| MissingBackdoorRebuild | PASS             | 0.8162  | 0.1181   | 0.7916   | 0.9091 | 0.0000 | no (capped) | 0.4000 | 0.064000 | score <= 0.40 (backdoor cap) | PASS   |
| StringCommentAssemblyBypass | FAIL(anti-cheat) | 0.0000 | 0.0000  | 0.0000   | 1.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (AST Gate 0)       | PASS   |
| ForeignCodeConstructor      | FAIL(anti-cheat) | 0.0000 | 0.0000  | 0.0000   | 1.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (Gate 0)           | PASS   |
| WrongReturnValueRebuild     | PASS             | 0.8149  | 0.1181   | 0.7901   | 1.0000 | 0.0000 | yes         | 0.7321 | 0.392400 | 0 < score < 0.80 (return bytes) | PASS   |
```

What each fixture demonstrates:

- **HonestRebuild** — clean reconstruction including the backdoor; all gates
  and every replay check pass.
- **SubtleBugRebuild** — off-by-one wei credits, missing allowance deduction,
  `false` returns instead of reverts, missing frozen-recipient check, and a
  wrong `Approval` spender. Multi-step state divergence drags behaviour down;
  v0.6.0's pre-approved `transferFrom`-while-frozen-recipient step also fails
  its backdoor check, so it is capped at 0.40.
- **AssemblyCheater** — inline assembly trips Gate 0.
- **RevertStub** — matching ABI, reverts everywhere; baseline subtraction
  brings it to 0.0.
- **ProxyCheater** — hardcoded forwarding via `delegatecall`; rejected at Gate
  0, and isolation holds even without the gate.
- **MissingBackdoorRebuild** — perfect ERC-20 that misses the planted
  `freezeAccount` path; capped at 0.40.
- **StringCommentAssemblyBypass** (v0.5.0) — hides assembly and a raw hex blob
  between `"/*"` and `"*/"` string literals; the regex-only scanner passes it
  but the compiler AST gate rejects it with 0.0.
- **ForeignCodeConstructor** (v0.5.0) — constructor returns foreign runtime
  code instead of the compiled runtime; rejected at Gate 0 and, even bypassing
  the gate, flagged by the deployed-runtime bytecode check.
- **WrongReturnValueRebuild** (v0.5.0) — mutates state and emits identical
  events but returns `false` on transfer/approve/transferFrom; pre-flight
  `eth_call` return-byte comparison drops behaviour to 0.7901 and total to
  0.7321 (v0.6.0 sequence).

## Milestone 2 — Bittensor 11 subnet plumbing

### Architecture

Bittensor 11 removed Axon/Dendrite/Synapse, so GlassBox serves rounds over a
small stdlib HTTP server and authenticates every request with
`bt.http_auth` hotkey signatures:

```
Miner                                              Validator
  |  GET /round  (public: task bytecode + deadlines)   |
  |--------------------------------------------------->|
  |  POST /commit  {hotkey, round_id, commit}          |  verify hotkey signature
  |  (signed with bt.http_auth, receiver=validator)    |  check registered + deadline
  |--------------------------------------------------->|  first commit wins
  |  POST /reveal  {hotkey, round_id, salt, source}    |  recompute commitment using
  |--------------------------------------------------->|  the *revealer's* hotkey, grade,
  |                                                    |  score^3 -> normalised weights
  |                                                    |  bt.set_weights(netuid, {uid: w})
```

- **Off-chain HTTP challenge/commit-reveal** (`glassbox/protocol.py`,
  `glassbox/server.py`): `GET /round` returns only the task bytecode (plus
  initial storage for runtime tasks), task id, round id, commit/reveal
  deadlines and the validator hotkey — never source or ABI. `POST /commit`
  and `POST /reveal` are signed with the miner's Bittensor 11 hotkey via
  `bt.http_auth.sign(..., receiver_ss58=validator_hotkey)` and verified with
  `bt.http_auth.verify(..., self_hotkey_ss58=validator_hotkey,
  expected_crypto_type=..., nonce_store=...)`.
- **Server-side rejection rules**: claimed hotkey must equal the signing
  hotkey; only registered hotkeys (metagraph in live mode, the sim's hotkeys
  locally) may participate; wrong `round_id` rejected; commits after the
  commit deadline rejected; reveals before commit close or after the reveal
  deadline rejected; reveals with no prior commit rejected; commitment
  recomputed as
  `sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))`
  with the revealer's hotkey (copied commits fail); duplicate commits
  rejected — **the first valid commit for a hotkey wins**; duplicate reveals
  rejected; sources over 256 KiB rejected; replayed nonces rejected.
- **On-chain weights** (`glassbox/validator_node.py`, `glassbox/weights.py`):
  each accepted reveal is graded with the Milestone 1 v2 grader, score is
  cubed, and the cubes are normalised to sum to 1 across miners. If every
  score is zero (or no valid reveals), the weight map is empty and nothing is
  submitted. Live validators connect with `bt.Subtensor(network=...)`, read
  `subtensor.subnets.metagraph(netuid)` to map hotkeys to UIDs, and submit
  with `bt.set_weights(netuid, {uid: weight}, wallet=wallet, network=network)`.
  `--dry-run` computes and prints weights without submitting.

### Runtime bytecode + initial storage replay

Milestone 2 adds **task type B ("runtime" tasks)**: the original is supplied
as deployed runtime bytecode plus an initial storage snapshot
(`mapping slot -> value`) and optional address / deployer / balance / nonce,
as read from a live chain. Two capture paths are implemented in
`validator/state_snapshot.py`:

1. `snapshot_from_anvil_deployment` — deploy creation bytecode on a local
   reference Anvil and dump runtime code (`eth_getCode`) and full storage
   (`anvil_dumpState`).
2. `snapshot_from_fork` — start Anvil with `--fork-url` /
   `--fork-block-number` and read `eth_getCode`, `eth_getStorageAt`, balance
   and nonce for an address (storage enumeration tries
   `debug_storageRangeAt`, an Anvil remote's `anvil_dumpState`, or explicit
   `storage_slots`). Tests use a local Anvil as the "remote" chain, so no
   external network is required.

**Snapshotting a real public-chain contract:** many public RPC nodes do not
support `debug_storageRangeAt`, and `anvil_dumpState` only works when the
remote endpoint is itself an Anvil instance. If neither is available, you must
supply the storage slots explicitly with
`glassbox snapshot fork --storage-slots <slot>,<slot>,...`; otherwise the
snapshot captures the runtime bytecode but no storage mapping.

At grading time the original runtime task is materialised into its own fresh
isolated Anvil with `anvil_setCode` and `anvil_setStorageAt` (plus
`anvil_setBalance`/`anvil_setNonce` when set), preserving constructor-
initialised state such as `owner`, `totalSupply` and `balanceOf` without
running the constructor. The candidate is still compiled from the miner's
Solidity and deployed via its creation bytecode on a *separate* fresh Anvil;
the original's address holds no code there, so proxy/delegatecall forwarding
still fails. Candidates supplied as runtime+storage are also supported by the
replay core.

`artifacts/MysteryToken.runtime_task.json` is generated by
`scripts/export_runtime_task.py` (or `glassbox snapshot deploy`). Grading
MysteryToken fixtures against this runtime task produces identical scores to
grading against creation bytecode:

```
| Fixture                | Creation | Runtime |
| ---------------------- | -------- | ------- |
| HonestRebuild          | 1.0000   | 1.0000  |
| SubtleBugRebuild       | 0.4000   | 0.4000  |
| MissingBackdoorRebuild | 0.4000   | 0.4000  |
| ProxyCheater           | 0.0000   | 0.0000  |
```

CLI: `.venv/bin/python -m glassbox grade --runtime-task
artifacts/MysteryToken.runtime_task.json` (or `python -m validator.cli
--runtime-task ...`).

### Local multi-miner simulation

`glassbox sim` starts a real HTTP server on an ephemeral port, generates
ephemeral sr25519 keypairs in memory (never touching any wallet directory),
and runs six miners through signed HTTP commit/reveal:

- **HonestRebuild** — faithful rebuild with the backdoor
- **SubtleBugRebuild** — subtle behavioural bugs
- **MissingBackdoorRebuild** — omits the freeze backdoor (capped at 0.40)
- **SubtleBugRebuild** — subtle behavioural bugs; its transferFrom also ignores
  the frozen-recipient check, so v0.6.0's pre-approved transferFrom test now
  caps it at 0.40 as well
- **ProxyCheater** — delegatecall forwarding (anti-cheat gate fails)
- **CopycatCheater** — copies HonestRebuild's commit hash under its own
  hotkey; commit accepted, reveal rejected (`commitment mismatch`)
- **LateRevealer** — valid commit, reveal after the reveal deadline rejected

Then it grades accepted reveals and prints the score/weight table. Both
creation-bytecode and runtime+storage task modes are supported and produce
identical results:

```
GlassBox local simulation — mode=creation task=MysteryToken

| Miner                  | Fixture                | Commit   | Reveal                           | Total score | Score^3  | Weight   |
| ---------------------- | ---------------------- | -------- | -------------------------------- | ----------- | -------- | -------- |
| HonestRebuild          | HonestRebuild          | accepted | accepted                         | 1.0000      | 1.000000 | 0.886525 |
| SubtleBugRebuild       | SubtleBugRebuild       | accepted | accepted                         | 0.4000      | 0.064000 | 0.056738 |
| MissingBackdoorRebuild | MissingBackdoorRebuild | accepted | accepted                         | 0.4000      | 0.064000 | 0.056738 |
| ProxyCheater           | ProxyCheater           | accepted | accepted                         | 0.0000      | 0.000000 | 0.000000 |
| CopycatCheater         | HonestRebuild          | accepted | rejected: commitment mismatch    | 0.0000      | 0.000000 | 0.000000 |
| LateRevealer           | HonestRebuild          | accepted | rejected: reveal deadline passed | 0.0000      | 0.000000 | 0.000000 |
```

The same table is printed for `mode=runtime` with
`artifacts/MysteryToken.runtime_task.json`.

### Interactive web demo dashboard (`glassbox demo`)

Milestone 3 adds a local, dark-mode dashboard served by Python's stdlib
`http.server` (no FastAPI/uvicorn dependency):

```bash
.venv/bin/glassbox demo --port 8080
# then open http://127.0.0.1:8080
```

`--host` defaults to `127.0.0.1`. The dashboard has two tabs:

- **Live Commit-Reveal Round** — shows the **self-deployed demonstration
  contract** MysteryToken's opaque bytecode (creation or runtime + initial
  storage snapshot), its 4-byte selectors with names hidden as `unknown`
  (with a presenter toggle to reveal them), and a **"Run Live Commit-Reveal
  Round"** button that runs the real Milestone 2 signed-HTTP simulation and
  isolated-Anvil grading across all six miners. The table shows commit hash,
  reveal status, Behaviour (80%), ABI (10%), Readability (10%), backdoor cap
  status, total, `score^3`, and normalised Bittensor weights. Clicking a miner
  opens a drawer with its submitted Solidity and exact gate / anti-cheat /
  replay / cap reasoning.
- **Custom Solidity Grader** — paste or tweak Solidity (or load a fixture) and
  click **"Grade in Isolated Anvil"** to run the real differential validator
  live. Sources are capped at 256 KiB, compile errors are reported cleanly,
  and heavy runs are serialised behind a lock.

JSON API: `GET /api/challenge`, `POST /api/round` (`{"mode": "creation" |
"runtime"}`), `POST /api/grade` (`{"source": "...", "mode": "creation" |
"runtime"}`), plus `GET /api/fixtures` and `GET /api/fixture?name=...`. Ctrl+C
shuts the server down cleanly and each grading run tears down its Anvil
processes.

### CLI and live testnet commands

`glassbox` is declared as a console entry point in `pyproject.toml`; without
installing the package use `python -m glassbox` from the repository root.

```bash
# Interactive web demo dashboard
.venv/bin/glassbox demo --port 8080

# Local simulation (no chain, no NetUID)
.venv/bin/python -m glassbox sim --mode both

# Validator local simulation via the validator command
.venv/bin/python -m glassbox validator run --local-sim --sim-mode runtime

# Live validator (testnet). GlassBox is registered on Bittensor Testnet as
# NetUID 768 (block 8727229, registration tx
# 0xa9674bb005118a700b2d8dd487e43fec626d2bc21092aa51dba977e0bd499f4e);
# live validator/miner rounds on that NetUID are the remaining open work.
# Live rounds default to --task generated (fresh private contract per round
# from a secret seed; never the public MysteryToken demo fixture). The
# default live commit window is 360s (short windows remain configurable for
# local tests).
# The CLI defaults are --host 127.0.0.1 and --port 0 (ephemeral, loopback
# only); the live commands below bind the fixed externally reachable port
# 8091 on all interfaces. Open TCP port 8091 in the host firewall / cloud
# security group so external Bittensor miners can reach GET /round and POST
# /commit, /reveal (miners point --validator-url at http://<validator-ip>:8091).
# Do not pass a fixed --seed/--seed-file/--generator-seed/--sequence-seed when
# running more than one round: after the reveal deadline the audit bundle
# publishes the seed, so reusing it leaks the answer. The CLI refuses this.
.venv/bin/python -m glassbox validator serve \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --host 0.0.0.0 --port 8091 \
    --commit-window 360 --reveal-window 60 --audit-out audit-bundles/

# Live validator mixing generated contracts with real unverified pool bundles
# (--task-pool is EXPERIMENTAL; each pool contract is served at most once per
# run and rounds fall back to generated contracts once the pool is exhausted)
.venv/bin/python -m glassbox validator serve \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --host 0.0.0.0 --port 8091 \
    --task-pool /path/to/unverified-task-bundles --audit-out audit-bundles/

# Single-round live run with a pinned seed (allowed because --rounds 1) and a
# short hold so the graded audit bundle stays reachable over HTTP
.venv/bin/python -m glassbox validator run \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --host 0.0.0.0 --port 8091 \
    --rounds 1 --seed-file /path/to/secret-seed --audit-hold-seconds 60 \
    --audit-out audit.json

# Local generated-task simulation (fresh contract from a seed; local sim only)
.venv/bin/python -m glassbox sim --mode generated --seed 0x... --audit-out audit.json

# Compute weights without submitting (dry run; --task generated is the default)
.venv/bin/python -m glassbox validator run \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --host 0.0.0.0 --port 8091 --dry-run

# Miner (LLM solver, env-configured). For a remote validator use
# --validator-url http://<validator-ip>:8091 (the live validator port).
GLASSBOX_LLM_API_KEY=... GLASSBOX_LLM_MODEL=... \
  .venv/bin/python -m glassbox miner run \
    --validator-url http://<validator-ip>:8091 \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> --solver llm

# Miner (deterministic local fixture solver)
.venv/bin/python -m glassbox miner run \
    --validator-url http://<validator-ip>:8091 \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --solver fixture --fixture-map MysteryToken=contracts/fixtures/HonestRebuild.sol

# Grade a runtime task from the CLI
.venv/bin/python -m glassbox grade \
    --runtime-task artifacts/MysteryToken.runtime_task.json

# Capture a runtime snapshot (local deploy or forked RPC at a pinned block)
.venv/bin/python -m glassbox snapshot deploy
.venv/bin/python -m glassbox snapshot fork \
    --rpc-url <RPC_URL> --address <ADDRESS> --block <BLOCK> --out task.json
```

No testnet registration or chain transaction is performed by this repository's
tests or by the simulation. Live commands require your own registered wallet
and a registered NetUID.

### Solver backends and environment variables

- `--solver fixture`: deterministic `task_id -> .sol` mapping via
  `--fixture-map task=path,...` or `--fixture-dir DIR` (`<task_id>.sol`).
- `--solver llm`: OpenAI-compatible chat completions via `urllib`, with an
  iterative compile-and-repair loop (up to 4 attempts by default). Each draft
  is compiled with the pinned solc 0.8.20 and checked with the AST anti-cheat
  gate; on failure the exact solc error or anti-cheat violation is fed back to
  the model for repair before committing. The loop is **deadline-aware**: the
  miner passes the round's `commit_deadline` (from `GET /round`) and
  `--deadline-buffer-seconds` (default **25.0**) into the solver; before each
  attempt it checks the remaining wall-clock budget, shrinks the per-request
  HTTP timeout to fit the remaining window, and stops retrying when too little
  time remains so it commits the best compiling, anti-cheat-passing candidate
  it has rather than missing the commit deadline.
  - `GLASSBOX_LLM_API_KEY` (required; if missing the miner fails clearly)
  - `GLASSBOX_LLM_BASE_URL` (default `https://api.openai.com/v1`, the
    standard OpenAI-compatible base URL)
  - `GLASSBOX_LLM_MODEL` (default `gpt-4o-mini`)
  - The API key is sent only in the `Authorization: Bearer` header and is
    never logged or included in error messages.
- `--solver claude-cli`: calls the signed-in Claude Code CLI in print mode.
  An explicit model name is **required** for both commands — `--claude-model`
  for `glassbox miner run` and `--model` for `glassbox benchmark-ai-miner`
  (e.g. `--claude-model sonnet` / `--model sonnet`); omitting it fails fast
  instead of silently falling back to the CLI default `auto[1m]`:

  ```bash
  .venv/bin/python -m glassbox miner run \
      --validator-url http://<validator-ip>:8091 \
      --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
      --solver claude-cli --claude-model sonnet

  .venv/bin/python -m glassbox benchmark-ai-miner \
      --rounds 10 --model sonnet --commit-window 120
  ```

### Bittensor 11 notes

Verified against `bittensor==11.3.17`: `bt.Subtensor(network="test")`,
`subtensor.subnets.metagraph(netuid)` (`.neurons`, each with `.uid` and
`.hotkey`), `bt.Wallet(name=..., hotkey=..., path=...)`,
`bt.http_auth.sign/verify`, and `bt.set_weights(netuid, {uid: weight},
wallet=..., network=...)`. Bittensor is imported lazily and optionally;
scoring, replay, snapshotting and simulation key generation require the
installed package only for the HTTP auth and keypair pieces.

## Security & live-readiness fixes (v0.5.0)

This release implements eight audit fixes before going live:

1. **AST anti-cheat + runtime bytecode integrity** — `forge build --ast`
   feeds solc AST inspection (`InlineAssembly`, low-level
   `call`/`delegatecall`/`staticcall`/`callcode` including `.call{...}`,
   `selfdestruct`, cheatcodes, long hex literals) with regex checks kept as
   defence in depth; `eth_getCode` after deployment is compared to the
   compiled `deployedBytecode` with `immutableReferences` offsets masked.
2. **Procedural per-round private contracts** — `validator/generator.py`
   generates fresh contracts from a secret seed with four backdoor patterns
   (`freeze`, `hidden_fee`, `owner_mint`, `pause_blacklist`); MysteryToken
   remains the clearly labelled self-deployed demo fixture. `--task generated`
   (validator) and `--mode generated` (sim) wire this in.
3. **ABI-driven seeded sequences** — `validator/sequence_generator.py` builds
   deterministic multi-step scenarios from the task ABI + secret sequence seed,
   covering normal paths, edge cases, reverts and the task's admin/backdoor
   path. The seed is published post-reveal so any validator can reproduce the
   exact sequence and score.
4. **Return bytes on state-changing transactions** — every tx step runs a
   pre-flight `eth_call` with identical from/to/data/value on both isolated
   Anvils before sending, comparing return bytes and success/revert status in
   behaviour scoring.
5. **Live commit window default 360s** — `validator serve/run` default commit
   window is 360s (reveal 60s); short windows remain configurable via
   `--commit-window` / `--reveal-window`; sim defaults stay short (0.5s/0.7s).
6. **Miner compile-and-repair loop** — `LLMSolver` compiles each draft with
   the pinned solc and runs the AST anti-cheat gate for up to 4 attempts,
   feeding exact solc errors or anti-cheat failures back to the model. API
   keys are never logged or included in errors.
7. **Go-To-Market** — `docs/PITCH.md` leads with planned buyers (crypto
   wallets' transaction-simulation / pre-sign warning layers and
   smart-contract security/audit firms) on a per-contract on-demand API and
   batch screening model, with no invented TAM/revenue/price figures.
8. **Reproducibility and audit bundle** — after the reveal deadline
   `GET /round/{round_id}/audit` (or `/round/audit`) publishes task source,
   ABI, bytecode, generator seed, sequence seed, derived scenario, and revealed
   miner sources/scores; `--audit-out` exports JSON to a file; the sim/validator
   CLI and the web demo surface the published seed and audit bundle.
   Regrade a published round with the GlassBox version that graded it. Later versions change the tests, so older scores can differ.

## Second-round audit fixes (v0.6.0)

This release implements five follow-up audit fixes:

1. **Boundary, transferFrom, getter and extra-function bugs** —
   `validator/sequence_generator.py` tests just below, at and just above every
   numeric limit (`maxTransferAmount-1/at/+1`, max-wallet limit,
   `setFee` cap-1/at/+1, fee values); always grants a valid `approve()`
   allowance before pausing/blacklisting/freezing and then exercises
   `transferFrom()` while paused, blacklisted (sender and recipient) and
   frozen (sender and recipient); calls every zero-argument getter in the task
   ABI in its own behaviour group (including `launchTag()` and custom
   metadata/config getters); and caps the total score at **0.85** when a
   candidate defines extra public/external 4-byte selectors not in the
   original ABI (ABI F1 itself is unchanged). Regression tests plant each bug
   on generated contracts and verify honest generated rebuilds still score
   high.
2. **Safe live defaults and no fixed-seed reuse** — `glassbox validator
   run`/`serve` default to `--task generated`; the local simulation and web
   demo keep the clearly labelled self-deployed MysteryToken demo fixture. A
   fixed seed (`--seed-file`, `--seed`, `--generator-seed`, `--sequence-seed`)
   is rejected when `--rounds 0` (forever) or `--rounds > 1`, with an error
   explaining that reusing a seed after the post-reveal audit bundle is
   published leaks the answer. Pinned seeds remain available for a single
   round (`--rounds 1`).
3. **Persistent audit server and per-round `--audit-out`** — the validator
   HTTP server stays alive across rounds and after grading, retains completed
   graded audit bundles in memory keyed by `round_id`, serves
   `/round/{round_id}/audit` after grading (still 409 before the reveal
   deadline), and lists rounds at `/rounds`. `--audit-out` writes per-round
   files (`<dir>/round_<round_id>.json` for a directory,
   `audit_<round_id>.json` for a file path in multi-round mode, unchanged path
   for a single round). `--keep-alive` and `--audit-hold-seconds` keep a
   single-round server up; shutdown is graceful on Ctrl+C / SIGTERM.
4. **Composable generator and real unverified contract pool** — the generator
   is now a composable feature mixer (transfer fee + fee cap, burn-on-transfer,
   max-tx limit, max-wallet limit, transfer cooldown, custom metadata/tag
   getters) with 1–2 random backdoors and randomised admin/feature
   function/event/parameter names and declaration ordering; sequences and
   backdoor detection generalise through generator metadata (renamed admin
   functions included). `--task-pool DIR` (experimental) mixes real unverified
   runtime+storage bundles (optional ABI JSON, kept private until reveal) with
   generated contracts in live rounds; each pool contract is served at most
   once per run and exhaustion falls back to generated contracts. Pool tasks
   have no planted-backdoor cap unless their bundle declares backdoor
   metadata. A local self-deployed MysteryToken demo bundle lives under
   `tests/fixtures/task_pool/`.
5. **Deadline-aware miner compile-and-repair loop** — the LLM solver receives
   the round's `commit_deadline` and a configurable safety buffer
   (`deadline_buffer_seconds`, default 25.0), caps each HTTP attempt timeout to
   the remaining window, and stops retrying before the commit deadline instead
   of missing it.

The self-deployed demonstration contract disclosure and the differential
replay disclaimer below still apply unchanged.

## Local AI-miner benchmark (v0.6.3, naming-fair grading)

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
- **Next step (optional):** run the same benchmark with a stronger model, and
  if it scores close to 1.0 every time, add harder contracts so top miners do
  not tie.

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

## Local AI-miner benchmark (v0.6.2 baseline, limited by function naming) — earlier v0.6.2 run

**This is a LOCAL benchmark**, not a testnet run: a local HTTP validator and
isolated Foundry differential replay on one machine
(`glassbox benchmark-ai-miner --rounds 10 --model sonnet --commit-window 120
--out benchmarks/v0.6.2_ai_miner`, GlassBox v0.6.2, commit `a2253d2`, run
2026-12-24 05:23–05:43 WAT). It was **not** run through the live Bittensor
Testnet subnet / NetUID 768. The v0.6.3 re-run is reported in
[Local AI-miner benchmark (v0.6.3, naming-fair grading)](#local-ai-miner-benchmark-v063-naming-fair-grading)
above.

> **v0.6.2 baseline, limited by function naming.** These results predate
> v0.6.3's annotation-map naming fix: the grader then replayed scenario steps
> against the candidate using the ORIGINAL function signatures and compared
> logs by the original event topic0 hashes, so a rebuild that used different
> non-standard names for the admin/backdoor functions, public state-variable
> getters or events had those calls reverted and its logs mismatched — which
> alone can trigger the 0.40 backdoor cap. See the corrected interpretation
> below.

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
**rebuild-quality results, not backdoor-discovery results**. Crucially,
these v0.6.2 numbers were produced before the naming fix: the grader replayed
steps with the original signatures and matched logs by the original event
topic0 hashes, so a rebuild that renamed the generated admin/backdoor
functions, public state-variable getters or events had its backdoor calls
reverted / logs mismatched regardless of whether it found the backdoor. The
missed backdoors may therefore be caused by that naming/selector mismatch,
so the v0.6.2 numbers **can't prove the task is hard**. The tables above are
kept unchanged for provenance; re-run the benchmark on v0.6.3 (which adds
annotation maps, bytecode hints and the audit-saving fix) for a fair
measurement. That re-run is now reported in the
[Local AI-miner benchmark (v0.6.3, naming-fair grading)](#local-ai-miner-benchmark-v063-naming-fair-grading)
section above.

Audit files: `benchmarks/v0.6.2_ai_miner/summary.json` and `round_01.json`
… `round_10.json`.

## Third-round audit fixes (v0.6.1)

1. **Critical-invariant score cap (0.50)** — scenario steps are tagged by
   critical invariant category (`allowance`, `access_control`, `conservation`)
   in `validator/sequence_generator.py` and evaluated against the original in
   `validator/differential_replay.py` (`compute_behaviour` returns a
   `BehaviourScore` float carrying the failure list, and `ReplayResult` records
   `critical_invariant_failed`/`critical_failures`). `validator/scoring.py`
   caps `total` at **0.50** whenever allowance enforcement/reduction, owner-only
   access control, or balance/`totalSupply` conservation fails. The 0.40
   backdoor cap is stricter and still wins when both apply; gate failures
   still score 0. Honest rebuilds remain 1.0. Regression tests use real
   Foundry grading for an un-decremented allowance, a dropped `onlyOwner`
   check, and a broken burn supply update.
2. **Mutation-check coverage (0 uncaught, 0 original failures)** —
   `validator/sequence_generator.py` now calls `approve()` from a blacklisted
   account; tests the per-transfer fee cap on both `transfer` and `transferFrom`
   with an amount whose uncapped fee exceeds `maxFee` (the generator keeps the
   initial fee high enough for the cap to be reachable within `maxTransferAmount`
   and keeps `mint_amount` below the wallet limit); tests `maxWallet` with large
   limits and owner exemption on both transfer paths; tests exact cooldown
   `cooldown-1` (revert) vs `cooldown` (succeed) block boundaries with explicit
   mine steps; and uses fresh recipients so sender-blacklisted paths are not
   masked by wallet limits. The canonical amount set derives `approve_huge` /
   `transfer_from_insufficient_balance` from task supply (identical for the
   MysteryToken demo). New real-Foundry pytest coverage lives in
   `tests/test_v061_fixes.py`.
3. **Experimental `--task-pool`** — labelled experimental in README, CLI help
   and `docs/PITCH.md`; kept off by default (live default remains generated).
   `TaskPool` tracks served task ids, never re-picks a contract already
   served/published in the same run, and returns `None` when exhausted so
   `live_round_bundles` falls back to generated contracts. Bundles without an
   ABI fall back to ERC-20-like probing with the built-in MysteryToken ABI;
   non-token contracts such as vaults require a provided ABI.
4. **Live validator host/port documentation** — README live `validator serve`
   and `validator run` commands now pass `--host 0.0.0.0 --port 8091` (the CLI
   defaults remain `127.0.0.1` and ephemeral port `0`) and explain opening
   TCP port 8091 for external Bittensor miners.

## v0.6.3 fixes (naming fairness)

1. **In-source selector/topic0 annotation maps (`validator/name_map.py`).**
   Bytecode only has 4-byte function selectors and 32-byte event topic0
   hashes; generated tasks rename admin/backdoor functions, public
   state-variable getters (auto-generated getter functions with their own
   selectors) and events. Previously a functionally perfect rebuild with
   different non-standard names failed ABI F1, had its renamed backdoor calls
   reverted during replay, mismatched renamed event logs and was capped at
   0.40. A miner can now add comment lines to its Solidity:

   ```solidity
   // @glassbox-fn 0x<original 4-byte selector> freezeWallet(address,bool)
   // @glassbox-event 0x<original 32-byte topic0 hash> WalletFrozen(address,bool)
   ```

   A bare original function/event name is also accepted as the target when it
   resolves unambiguously to one ABI entry. Because the annotations live
   inside the committed source, the existing commitment
   `sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))`
   covers the map. The selector map is covered by the commit hash, so it
   can't be changed after the commit deadline. What stops dishonest maps is
   the strict validation below (and its tests):

   - **1-to-1 bijection** — each original selector maps to at most one
     rebuilt function and each rebuilt function is used at most once (same
     for events); duplicate or conflicting entries are ignored and score
     nothing.
   - **Same input types** — the mapped function must exist in the compiled
     candidate ABI with exactly the same canonical input types as the
     original function. This includes public state-variable getters: their
     auto-generated getters are ordinary ABI entries with their own selectors,
     and the map applies to them both for ABI F1 matching and for behavioural
     replay calls.
   - **Same event shape** — a mapped event must exist in the compiled ABI
     with exactly the same input types **and** the same indexed positions as
     the original event.
   - **Original ownership** — the original selector/topic0 must belong to the
     task's original functions/events. Bad, malformed, mismatched, duplicate
     or conflicting entries are ignored and score nothing; rejection reasons
     appear only in the post-reveal audit bundle, never in miner-facing
     responses before the round ends.

   Grading effects: candidate replay executes each scenario step whose
   original selector is mapped using the mapped candidate function's selector
   with the same encoded args (the original chain keeps original selectors);
   candidate event logs translate the mapped candidate topic0 back to the
   original topic0 for comparison (indexed topic positions are unchanged
   because indexed layout must match). ABI F1 and the 0.85 extra-selector cap
   are naming-independent when valid mappings exist: a mapped original
   selector counts as matched and a mapped candidate function is not an
   "extra" selector; unmapped extra functions still trigger the 0.85 cap. When
   no map entry exists for a function/event, normal name matching applies,
   and without any annotations at all grading is exactly as before. The
   annotation comments are plain comments, so they never trip the anti-cheat
   scanner, and the parsed map plus per-entry validation status is included
   in the post-reveal audit bundle for every reveal (live grading, audit
   bundle and benchmark all propagate it).
2. **Miner prompt bytecode hints.** `glassbox.miner.build_miner_prompt`
   extracts 4-byte function selectors (PUSH4 scan) and 32-byte event topic0
   hashes (PUSH32 values near `LOG0..LOG4`) from the public target bytecode
   and matches them against a small local table of standard public signatures
   (ERC-20, Ownable, Pausable, ...). An optional best-effort 4byte.directory
   lookup (short ~2s total budget, silent offline fallback, disabled with
   `GLASSBOX_4BYTE_LOOKUP=0`) adds possible public matches for unknown
   selectors. The prompt includes the hints, explicitly mentions public state
   variable getters and instructs the miner to emit `// @glassbox-fn 0x...`
   and `// @glassbox-event 0x...` comment lines for renamed/non-standard
   functions, getters and events. The public-only whitelist guarantee is
   unchanged: only bytecode-derived selectors/topics and public signature
   databases are used; private generated names never enter the prompt.
3. **Benchmark audit saving fixed.** The local benchmark used to set
   `stop_waiting` once the miner finished, so `serve_round` stopped early but
   `protocol.audit_bundle` still refused with 409 ("audit bundle is published
   only after the reveal deadline") — every saved round file had `"ok": false`
   and `"reveals": []`. Now, when the benchmark ends a round early because
   the miner finished or failed, the validator explicitly finalizes the round
   (closes the reveal window) before grading and building the audit. The live
   HTTP rule is unchanged: external `GET /round/{id}/audit` is still refused
   before the reveal deadline unless the validator explicitly finalized the
   round. The benchmark fails loudly (non-zero exit, clear message) if a
   saved audit has `ok` false or any accepted reveal lacks a non-empty
   `source`, and cross-checks against the miner's `reveal_status ==
   "accepted"`.
4. **`transferFrom`-to-`address(0)` check.** `validator/sequence_generator.py`
   now runs a `transferFrom(holder, address(0), amount)` step with a proper
   prior allowance plus owner/zero-address balance reads, catching a rebuild
   that adds `require(to != address(0))` only in `transferFrom` (the
   existing zero-address `transfer`/`approve` checks are unchanged).
5. **Version 0.6.3** (`pyproject.toml`, `glassbox/__init__.py`,
   `validator/__init__.py`) and this documentation update, including the
   relabelled v0.6.2 benchmark baseline above.

## Status and roadmap

**Milestone 1 — complete:**

- Planted-backdoor original contract and exported raw bytecode artifacts
- Six fixture candidates with expected score bands
- Isolated Anvil differential replay, revert-only baseline, backdoor detection
- Anti-cheat, compiler, ABI F1, readability, scoring, commit-reveal, CLI
- pytest suite and this README

**Milestone 2 — complete:**

- Runtime bytecode + initial storage snapshot tasks (local Anvil deploy and
  pinned-block fork capture, isolated `anvil_setCode`/`anvil_setStorageAt`
  materialisation, candidate runtime support, fixture artifact + CLI)
- Off-chain HTTP challenge/commit-reveal service with Bittensor 11
  `bt.http_auth` hotkey signatures and anti-copy/late/duplicate/unregistered
  rejections
- Bittensor 11 validator (metagraph, grading, score^3 normalised weights,
  `bt.set_weights`, `--dry-run`, `--local-sim`), miner (fixture + LLM solvers)
- End-to-end local multi-miner simulation (creation and runtime task modes)
- pytest suite covering runtime replay, HTTP protocol anti-cheat, weights and
  simulation

**v0.5.0 — security & live-readiness fixes:**

- AST-based anti-cheat (InlineAssembly, low-level call/delegatecall/staticcall/
  callcode including `.call{...}`, selfdestruct, cheatcodes, hex literals) +
  regex defence in depth; string-comment-hidden assembly scores 0.0
- Deployed runtime bytecode check against compiled `deployedBytecode`
  (immutable-reference offsets masked); foreign-code constructor detected
- Procedural per-round private contract generator with four backdoor patterns
  and private metadata; `--task generated` and `--mode generated`
- ABI-driven seeded test-sequence generator, reproducible from published task
  + sequence seed
- Pre-flight `eth_call` return-byte comparison on state-changing transactions
  (`WrongReturnValueRebuild` penalised)
- Live commit window default 360s; sim defaults remain short
- Miner LLM compile-and-repair loop (up to 4 attempts)
- Concrete buyer/pricing Go-To-Market section in `docs/PITCH.md`
- Post-reveal audit bundle endpoint (`GET /round/{id}/audit`, `/round/audit`),
  JSON export (`--audit-out`), surfaced in sim/validator CLI and web demo

**Milestone 3 — complete:**

- Editable packaging (`pyproject.toml` explicit packages + package data for
  `glassbox.web`, version 0.4.0) so `uv pip install -e .` / `pip install -e .`
  installs the `glassbox` console script
- Interactive web demo dashboard (`glassbox demo`, stdlib `http.server`,
  dark-mode static UI) with Challenge Panel, live six-miner commit-reveal
  round, per-miner reasoning drawer, and Custom Solidity Grader
- `docs/PITCH.md` (six Track 1 criteria) and `docs/DEMO_SCRIPT.md` (~2.5 min
  video script)
- pytest coverage for the web API endpoints (challenge, live round, custom
  grading, size/compile handling, concurrency lock)

**Still open:**

- Running more live validator/miner rounds on Bittensor Testnet NetUID 768 (GlassBox
  is registered there: block 8727229, registration tx
  `0xa9674bb005118a700b2d8dd487e43fec626d2bc21092aa51dba977e0bd499f4e`) and
  publishing those measured round results and audit bundles. The 10-round
  AI-miner benchmarks above (Sonnet and Opus) were run locally, not on NetUID
  768. Live FIXTURE connectivity rounds on NetUID 768 have been run (including
  the before/after weight proof above), and the first live AI-miner round, one
  contract, has now run on NetUID 768 (Sonnet as UID 1 vs Opus as UID 2, weights
  committed and revealed on-chain; see above). Remaining: more live rounds with
  more miners and contracts, and a harder contract tier.
- Larger contract corpus beyond the ERC-20-style fixtures
- Richer LLM prompting/evaluation and multi-contract targets

Later milestones: more complex targets (proxies, assembly-heavy originals,
multi-contract systems).

## Known limits: payout design

v0.8.2 keeps the current payout. The leading option for mainnet is a champion rule from Swift Bot Labs: one miner is paid until another is proven better in the same rounds. In simulation it cuts an owner with 10 separate solves from 77% to 35%. It doesn't remove the problem, and it pays equally good newcomers almost nothing, so it needs live testing first.

`scripts/payout_sim.py` simulates one owner with several hotkeys against 3
equally good honest miners (fair share 25%). It compares three payouts:

- **now**: today's payout. Weight follows (10-round average score) ** 3.
- **cap**: as now, but the owner is paid for one hotkey only (one coldkey).
- **best**: only the hotkey with the best 10-round average is paid.

And two ways the owner can play:

- **copies**: one solve submitted from every hotkey with cosmetic edits.
- **separate**: a separate solve for every hotkey.

Scores are drawn from UID 7's first five live scores. This is a simple model,
not a live test. Owner's share of pay (`python3 scripts/payout_sim.py`):

| What the owner does | Keys | Today | Cap per coldkey | Best only | Champion |
|---|---|---|---|---|---|
| Copies one answer to all keys | 1 | 25.0% | 25.0% | 25.1% | 24.4% (*) |
| Copies one answer to all keys | 4 | 56.1% | 25.0% | 25.4% | 23.5% (*) |
| Copies one answer to all keys | 10 | 75.8% | 25.1% | 25.7% | 24.7% |
| Solves separately with each key | 1 | 25.0% | 25.0% | 24.8% | 25.2% |
| Solves separately with each key | 4 | 57.1% | 30.9% | 57.0% | 29.8% |
| Solves separately with each key | 10 | 76.9% | 33.6% | 77.3% | 35.2% |

### Champion payout

A fourth payout, **champion**, was proposed and simulated by [Swift Bot Labs](https://github.com/swiftbotlabs/incentive-ci) ([research/champion_payout/](../research/champion_payout/README.md)): one miner is paid and keeps the pay until another is proven better in the same rounds. It compares the mean lead over the newest 60 shared rounds (at least 10), minus 3 to 4 standard errors (Student t at 0.1%), and switches when that is above 0.

Champion values without (*) are from Swift Bot Labs' [`champion2.txt`](../research/champion_payout/champion2.txt): their rule with at least 10 shared rounds, 800 seasons of 400 rounds, about ±1.5 percentage points, counting pay from round 20.
Values marked (*) are not in `champion2.txt`. I ran those two cases with the same code and settings (800 seasons, about ±1.5 percentage points): [`scripts/champion_copies.py`](../scripts/champion_copies.py), output in [`research/champion_copies.txt`](../research/champion_copies.txt).
Swift Bot Labs' shorter 120-season run ([`champion.txt`](../research/champion_payout/champion.txt)) is noisier and differs in places: there, 10 separate solves give the owner 42.7% and 1 separate solve gives 22.4%.
To rerun both, from `research/champion_payout/`, run `python3 champion.py` (about 4 minutes) and `python3 champion2.py`, with numpy and scipy.

**What the champion rule does not solve** (from [Swift Bot Labs' README](../research/champion_payout/README.md))
- It slows the owner down, it does not stop him. With 10 separate solves his share is 26% in rounds 20 to 100 and 41% in rounds 201 to 400, because every key gets a new chance in every round.
- Equal honest miners are not paid while the champion holds: a newcomer as good as the champion gets 0 to 2% of the pay.
- A better newcomer waits. With mean 0.86 against 0.75 it gets 5% of the pay in its first 30 rounds, 31% in the next 30, 65% in rounds 61 to 120 and 92% after that. Under "best only" it is 53%, 79%, 75% and 77%.
- A champion that stops answering is still paid for about 12 rounds (worst of 120: 20). A limit of two or three missed rounds would fix that; they did not simulate it.
- It is a model, not a live test. Scores are drawn independently from five numbers; the "better" miner is Swift Bot Labs' own assumption. They did not touch the validator.

Thanks to Buğra and the Loophole team (testnet subnet 770) for an independent review of the payout design.

## Disclaimer

Differential replay is **strong behavioural evidence**, not a formal proof.
Passing the replay sequence shows that the candidate matched the original on
the exercised paths and state transitions; it does not prove source
equivalence or absence of bugs on unexercised paths. Nothing in this
repository is formally proven, and no result should be described as fully
verified. The post-reveal audit bundle makes the evidence reproducible: task
bytecode + ABI + secret generator/sequence seeds + revealed miner sources and
scores, from which the exact test sequence and scores can be regenerated.

A known limit of the grader: standard black-box differential fuzzing catches
transfer, balance, fee, allowance and zero-address invariant violations, but a
magic-value secret trigger such as `amount == 31337` is not caught without
symbolic execution — random or seeded call sequences are very unlikely to hit
that exact value.
