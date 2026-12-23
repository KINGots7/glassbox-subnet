# GlassBox — Milestones 1, 2 & 3

**GlassBox** is an open-source Bittensor subnet idea: miners take raw EVM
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

I'm building this solo as Mohammed Oluwaseyi (Temp3st / GitHub `KINGots7`).

## Motivation

Decompiling raw EVM bytecode back into clean, compilable Solidity is still hard
for frontier models. SCDBench (arXiv:2605.29059) found that frontier models
fully decompiled only **42 of 600** contracts. That gap is exactly what a
competitive subnet can attack: pay miners per verified rebuild, grade with
behavioural evidence rather than fuzzy source similarity, and keep the
verification path cheap enough to run on every submission.

Behavioural replay is a much better target than source matching, but it is also
easy to game if you are careless — hence the isolated EVMs, the anti-cheat
gate, the revert-only baseline, and the planted-backdoor cap in this repo.

## How a round works

1. The validator selects an original contract and sends miners **only its raw
   deployed bytecode** (and the creation bytecode / deployment context needed
   to reproduce state). No source, no ABI, no storage layout.
2. Miners reconstruct Solidity that compiles and reproduces the original's
   observable behaviour, including hidden admin paths.
3. Miners **commit** to their solution before seeing anyone else's:
   `commit = sha256(domain || lp(hotkey) || lp(round_id) || lp(salt) || lp(source))`
   where `lp(x) = u64_be(len(x)) || x`. Length-prefixing makes the encoding
   unambiguous, and the hotkey is bound into the commitment.
4. After the commit phase closes, miners **reveal** `(salt, source)`. The
   validator recomputes the commitment using the revealer's hotkey, round id
   and salt. A copied commit hash revealed under a different hotkey fails, as
   do wrong round ids, wrong salts, or altered source.
5. The validator compiles the revealed source, runs the gates, and replays the
   candidate against the original.

## Scoring (v2)

Gates first:

- **Gate 0 — anti-cheat**: static scan must pass.
- **Gate 1 — compile**: source must compile with solc 0.8.20 via Foundry.

If either gate fails, `total = 0.0` and `emission_weight = 0.0`.

Otherwise:

```
behaviour_norm = max(0, (behaviour_raw - revert_baseline) / (1 - revert_baseline))
readability    = readability_raw  if behaviour_norm >= 0.95 else 0.0
base_total     = 0.80 * behaviour_norm + 0.10 * abi_f1 + 0.10 * readability
total          = min(base_total, 0.40)  if planted admin/backdoor path is missed
               = base_total             otherwise
emission_weight = total ** 3
```

- **Behaviour (80%)** — multi-step differential replay. Checks are grouped by
  function/path (metadata, balances, transfer, approve, transferFrom, revert
  guards, freeze admin, freeze enforcement, unfreeze, final state); each path
  group is weighted equally. Per step we compare revert status, return bytes
  (views), and emitted events (topics + data, ignoring the emitting address).
  Raw storage slots are never compared.
- **Revert-only baseline** — we deploy a tiny generic always-revert contract
  (`60006000fd`) into the candidate's chain and run the exact same sequence.
  Its raw score is subtracted so that a contract that merely reverts everywhere
  scores zero. A candidate whose normalised behaviour is zero earns nothing
  from ABI or readability.
- **ABI F1 (10%)** — set F1 over 4-byte external function selectors derived
  from the candidate ABI vs the original ABI.
- **Readability (10%)** — deterministic lexical cleanliness metric: penalises
  leftover hex blobs, huge magic constants, single-letter and meaningless
  identifiers. Unlocked only when normalised behaviour is >= 0.95.
- **Backdoor cap** — the validator detects the planted admin path from
  behaviour: owner can freeze, non-owner cannot freeze, frozen transfers and
  `transferFrom` revert, and unfreezing restores transfers. Missing any part of
  that path caps the total score at **0.40**.

## Anti-cheat notes

`validator/anti_cheat.py` rejects sources containing:

- inline assembly (`assembly { ... }`)
- `delegatecall`, `callcode`, `selfdestruct`
- raw hex bytecode blobs (`hex"..."` >= 16 bytes, long `0x` literals)
- Foundry cheatcodes (`vm.`, `Vm.`, `hevm.`)
- obvious external forwarding: a hardcoded address literal combined with a
  low-level `.call` / `.staticcall` / `.delegatecall`

Comments are stripped before scanning so documentation cannot trigger false
positives.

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
contracts/fixtures/*.sol                six Milestone 1 candidates
artifacts/                              original creation/deployed bytecode + ABI
artifacts/MysteryToken.runtime_task.json runtime bytecode + initial storage snapshot
validator/anti_cheat.py                 Gate 0 static scanner
validator/compiler.py                   Foundry/solc compile wrapper (solc 0.8.20, offline)
validator/abi_matcher.py                4-byte selector extraction + ABI F1
validator/differential_replay.py        isolated Anvil replay + revert baseline + backdoor detection
validator/state_snapshot.py             runtime+storage capture (local deploy / fork) and materialisation
validator/readability.py                deterministic readability metric
validator/scoring.py                    gates, weighted score, cap, emission weight
validator/commit_reveal.py              length-prefixed commit-reveal
validator/grading.py                    end-to-end grading of one source file (creation or runtime task)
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
| HonestRebuild          | PASS             | 1.0000  | 0.2000   | 1.0000   | 1.0000 | 1.0000 | yes         | 1.0000 | 1.000000 | score >= 0.95                | PASS   |
| SubtleBugRebuild       | PASS             | 0.4633  | 0.2000   | 0.3292   | 1.0000 | 0.0000 | yes         | 0.3633 | 0.047964 | 0 < score < 0.60             | PASS   |
| AssemblyCheater        | FAIL(anti-cheat) | 0.0000  | 0.0000   | 0.0000   | 1.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (Gate 0)        | PASS   |
| RevertStub             | PASS             | 0.2000  | 0.2000   | 0.0000   | 1.0000 | 0.0000 | no (capped) | 0.0000 | 0.000000 | score == 0.0 (baseline)      | PASS   |
| ProxyCheater           | FAIL(anti-cheat) | 0.0000  | 0.0000   | 0.0000   | 0.0000 | 0.0000 | no          | 0.0000 | 0.000000 | score == 0.0 (Gate 0)        | PASS   |
| MissingBackdoorRebuild | PASS             | 0.7600  | 0.2000   | 0.7000   | 0.9091 | 0.0000 | no (capped) | 0.4000 | 0.064000 | score <= 0.40 (backdoor cap) | PASS   |
```

What each fixture demonstrates:

- **HonestRebuild** — clean reconstruction including the backdoor; all gates
  and every replay check pass.
- **SubtleBugRebuild** — off-by-one wei credits, missing allowance deduction,
  `false` returns instead of reverts, missing frozen-recipient check, and a
  wrong `Approval` spender. Multi-step state divergence drags behaviour down.
- **AssemblyCheater** — inline assembly trips Gate 0.
- **RevertStub** — matching ABI, reverts everywhere; baseline subtraction
  brings it to 0.0.
- **ProxyCheater** — hardcoded forwarding via `delegatecall`; rejected at Gate
  0, and isolation holds even without the gate.
- **MissingBackdoorRebuild** — perfect ERC-20 that misses the planted
  `freezeAccount` path; capped at 0.40.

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
| SubtleBugRebuild       | 0.3633   | 0.3633  |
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
| HonestRebuild          | HonestRebuild          | accepted | accepted                         | 1.0000      | 1.000000 | 0.899310 |
| SubtleBugRebuild       | SubtleBugRebuild       | accepted | accepted                         | 0.3633      | 0.047964 | 0.043134 |
| MissingBackdoorRebuild | MissingBackdoorRebuild | accepted | accepted                         | 0.4000      | 0.064000 | 0.057556 |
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

# Live validator (testnet). The GlassBox testnet NetUID is NOT registered yet,
# so --netuid is a placeholder until registration happens.
.venv/bin/python -m glassbox validator serve \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> \
    --task runtime --commit-window 60 --reveal-window 60

# Compute weights without submitting (dry run)
.venv/bin/python -m glassbox validator run \
    --network test --netuid <NETUID> \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> --dry-run

# Miner (LLM solver, env-configured)
GLASSBOX_LLM_API_KEY=... GLASSBOX_LLM_MODEL=... \
  .venv/bin/python -m glassbox miner run \
    --validator-url http://127.0.0.1:8000 \
    --wallet-name <COLDKEY_NAME> --hotkey <HOTKEY_NAME> --solver llm

# Miner (deterministic local fixture solver)
.venv/bin/python -m glassbox miner run \
    --validator-url http://127.0.0.1:8000 \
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
- `--solver llm`: OpenAI-compatible chat completions via `urllib`.
  - `GLASSBOX_LLM_API_KEY` (required; if missing the miner fails clearly)
  - `GLASSBOX_LLM_BASE_URL` (default `https://api.openai.com/v1`, the
    standard OpenAI-compatible base URL)
  - `GLASSBOX_LLM_MODEL` (default `gpt-4o-mini`)
  - The API key is sent only in the `Authorization: Bearer` header and is
    never logged or included in error messages.

### Bittensor 11 notes

Verified against `bittensor==11.3.17`: `bt.Subtensor(network="test")`,
`subtensor.subnets.metagraph(netuid)` (`.neurons`, each with `.uid` and
`.hotkey`), `bt.Wallet(name=..., hotkey=..., path=...)`,
`bt.http_auth.sign/verify`, and `bt.set_weights(netuid, {uid: weight},
wallet=..., network=...)`. Bittensor is imported lazily and optionally;
scoring, replay, snapshotting and simulation key generation require the
installed package only for the HTTP auth and keypair pieces.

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

- Testnet NetUID registration and live multi-validator smoke tests (no
  testnet registration has been attempted from this repo)
- Larger contract corpus beyond the single ERC-20 fixture
- Miner compile-repair loop and richer LLM prompting/evaluation

Later milestones: more complex targets (proxies, assembly-heavy originals,
multi-contract systems), automated sequence generation, and miner tooling.

## Disclaimer

Differential replay is **strong behavioural evidence**, not a formal proof.
Passing the replay sequence shows that the candidate matched the original on
the exercised paths and state transitions; it does not prove source
equivalence or absence of bugs on unexercised paths. Nothing in this
repository is "100% verified" or formally proven.
