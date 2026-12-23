# GlassBox — Milestone 1

**GlassBox** is an open-source Bittensor subnet idea: miners take raw EVM
bytecode and reconstruct it as compilable, readable Solidity; validators grade
the rebuilds with Foundry-based differential replay against the original
bytecode.

This repository is **Milestone 1** of the v2 design: a fully local, CPU-only
grading pipeline that grades six fixture candidates against a planted-backdoor
ERC-20 (`MysteryToken`) and produces the exact score breakdown a validator
would use. No Bittensor dependencies are needed yet — that is Milestone 2.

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
artifacts/                              exported original creation/deployed bytecode + ABI
validator/anti_cheat.py                 Gate 0 static scanner
validator/compiler.py                   Foundry/solc compile wrapper (solc 0.8.20, offline)
validator/abi_matcher.py                4-byte selector extraction + ABI F1
validator/differential_replay.py        isolated Anvil replay + revert baseline + backdoor detection
validator/readability.py                deterministic readability metric
validator/scoring.py                    gates, weighted score, cap, emission weight
validator/commit_reveal.py              length-prefixed commit-reveal
validator/grading.py                    end-to-end grading of one source file
validator/cli.py                        fixture grading table
scripts/export_original.py              compile original and write artifacts/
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

# Export original raw bytecode artifacts (already committed under artifacts/)
.venv/bin/python scripts/export_original.py

# Run tests
.venv/bin/pytest -v

# Grade all six fixtures
.venv/bin/python -m validator.cli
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

## Status and roadmap

**Milestone 1 — complete:**

- Planted-backdoor original contract and exported raw bytecode artifacts
- Six fixture candidates with expected score bands
- Isolated Anvil differential replay, revert-only baseline, backdoor detection
- Anti-cheat, compiler, ABI F1, readability, scoring, commit-reveal, CLI
- pytest suite and this README

**Milestone 2 — next:**

- Bittensor SDK (11.x) integration: validator axon, miner serving, weight
  setting from emission weights
- Live commit-reveal round lifecycle on-chain / via validator-issued rounds
- Testnet deployment and multi-validator smoke tests
- Larger contract corpus beyond the single ERC-20 fixture

Later milestones: more complex targets (proxies, assembly-heavy originals,
multi-contract systems), automated sequence generation, and miner tooling.

## Disclaimer

Differential replay is **strong behavioural evidence**, not a formal proof.
Passing the replay sequence shows that the candidate matched the original on
the exercised paths and state transitions; it does not prove source
equivalence or absence of bugs on unexercised paths. Nothing in this
repository is "100% verified" or formally proven.
