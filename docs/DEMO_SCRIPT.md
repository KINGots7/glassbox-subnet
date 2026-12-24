# GlassBox — 2.5 Minute Demo Video Script

**Target length:** ~2:30 (150 seconds).
**Setup before recording:** run `.venv/bin/glassbox demo --port 8080`, open
`http://127.0.0.1:8080` in a dark browser window. Have
`contracts/fixtures/HonestRebuild.sol` ready to paste if the fixture loader
fails.

---

### 0:00 – 0:15 — Opening and disclosure

**On screen:** Dashboard loads on the "Live Commit-Reveal Round" tab. The
amber badge **"Self-deployed demonstration contract"** is visible in the top
bar and on the Challenge Panel. The notice bar shows the bounded-equivalence
disclaimer.

**Say:**
> "I'm Mohammed Oluwaseyi, and this is GlassBox — a Bittensor subnet where
> miners reconstruct Solidity from raw EVM bytecode and validators grade it
> with isolated-EVM differential replay. The contract you see here,
> MysteryToken, is a **self-deployed demonstration contract** I wrote for this
> demo — it is not an unverified third-party mainnet protocol. And
> differential replay gives strong, bounded behavioural evidence of
> equivalence, not a formal mathematical proof."

### 0:15 – 0:38 — Challenge Panel

**On screen:** Scroll to the Challenge Panel. The opaque `0x…` bytecode fills
the code block. Under "4-byte selectors", every chip reads `unknown`. Click
**"Reveal function names (presenter)"** — chips flip to `name()`,
`transfer(address,uint256)`, etc. Click the **"Runtime bytecode + storage
snapshot"** radio — the bytecode swaps to runtime code and the initial storage
snapshot appears.

**Say:**
> "Miners get only this: opaque bytecode and four-byte selectors with names
> hidden — this is the decompilation challenge. As the presenter I can reveal
> the names. I can also switch task modes: creation bytecode, or runtime
> bytecode plus the initial storage snapshot read from a deployed contract."

### 0:38 – 1:20 — Live commit-reveal round

**On screen:** Switch back to **"Creation bytecode"**. Click
**"▶ Run Live Commit-Reveal Round"**. Status shows the signed HTTP
commit-reveal + isolated Anvil run; the six-miner table appears. Point at:

- **HonestRebuild** — 1.0000, weight 0.899310, weight bar nearly full.
- **MissingBackdoorRebuild** — 0.4000 with an amber **"capped ≤ 0.40"** pill.
- **SubtleBugRebuild** — 0.3633.
- **ProxyCheater** — 0.0000.
- **CopycatCheater** — reveal pill red: `rejected: commitment mismatch`.
- **LateRevealer** — reveal pill red: `rejected: reveal deadline passed`.

Click the **HonestRebuild** row: the drawer opens with its submitted Solidity,
reasoning list, replay checks and isolation proof (`original_code_on_candidate`
= `"0x"`). Close it. Click **MissingBackdoorRebuild**: reasoning shows
"Backdoor path: MISSED … Total is capped at 0.40." Close it. Click
**CopycatCheater**: reasoning explains the commitment is recomputed with the
revealer's hotkey, so the copied commit fails. Scroll to the **Published Audit
Bundle (post-reveal)** panel: the sequence seed and bundle preview show the
task bytecode, ABI, secret seeds, and every revealed miner source with its
score; the **Download audit JSON** button exports the full bundle.

**Say:**
> "This button runs the real commit-reveal round: six ephemeral miners sign
> HTTP commits and reveals with Bittensor 11 `http_auth`, then accepted
> reveals are graded in two isolated Anvil EVMs each. The honest rebuild takes
> the weight. A clean ERC-20 that misses the hidden freeze backdoor is capped
> at 0.40. The proxy cheater trips the anti-cheat gate and scores zero. The
> copycat's commit is accepted, but its reveal fails the commitment check —
> the validator recomputes it with the revealer's hotkey. The late revealer is
> rejected after the deadline. Clicking a miner shows the exact source and
> reasoning, including the isolation proof that the original's address holds
> no code on the candidate's chain. After the reveal deadline the validator
> publishes this audit bundle — task bytecode, ABI, secret generator and
> sequence seeds, and every revealed miner source with its score — so anyone
> can regenerate the exact test sequence and re-grade each submission."

### 1:20 – 1:50 — Custom Solidity Grader

**On screen:** Click the **"Custom Solidity Grader"** tab. In "Load fixture",
select **HonestRebuild** and click **Load** — source fills the editor. Click
**"Grade in Isolated Anvil"**. Result cards show Total 1.0000, score³
1.000000, all replay checks passed. Then edit the source to add
`assembly { }` inside a function (or load **AssemblyCheater**), click Grade
again — total 0.0000 with the anti-cheat violation listed. Optionally break a
line of syntax and grade to show the compile error handled gracefully.

**Say:**
> "Judges can paste or tweak Solidity and grade it live against the same
> isolated differential replay. The honest fixture scores 1.0. Add inline
> assembly and the compiler AST anti-cheat gate rejects it with zero — even if
> the assembly is hidden between string literals that look like comment
> markers. The same sandbox path compiles and replays everything, compares
> return bytes on state-changing transactions, checks the deployed runtime
> bytecode, and reports compile errors cleanly with the compiler message. No
> FastAPI, no external service: just Python's stdlib server."

### 1:50 – 2:15 — How it fits Bittensor 11

**On screen:** Optional quick cut to a terminal showing `glassbox --help` or
`glassbox sim --mode both` output, or stay on the results table.

**Say:**
> "Bittensor 11 removed Axon, Dendrite and Synapse, so GlassBox doesn't use
> them: rounds are served over HTTP, every commit and reveal is signed with
> `bt.http_auth`, and the validator turns accepted reveals into `score` cubed,
> normalised weights, submitted with `bt.set_weights`. Grading is
> deterministic and CPU-only after solc is cached, and it is reproducible:
> the post-reveal audit bundle publishes the task bytecode, ABI, secret seeds
> and revealed sources, so any validator can regenerate the exact sequence
> and scores. The backdoor cap, AST anti-cheat gate, runtime-bytecode check
> and return-byte comparison make cheating worse than rebuilding."

### 2:15 – 2:30 — Close

**On screen:** Back to the top of the dashboard, badge and disclaimer visible.

**Say:**
> "NeurIPS 2026 SCDBench found the single best frontier model fully
> decompiled only 42 of 600 contracts. GlassBox turns that gap into a
> competitive, verifiable incentive loop. The demo contract is
> self-deployed, the evidence is behavioural and bounded — not a formal
> proof. GlassBox is live on Bittensor Testnet as NetUID 768, with miner
> weights revealed on-chain.
> Thanks for watching."

---

## Beat checklist (for editing)

- [ ] Amber "Self-deployed demonstration contract" badge visible in opening
      and closing shots.
- [ ] Disclaimer read aloud at 0:00–0:15 and referenced in closing.
- [ ] Selector names shown as `unknown`, then presenter toggle reveals them.
- [ ] Creation ↔ runtime+storage toggle shown.
- [ ] Live round table shows all six miners and the weight bars.
- [ ] Drawer opened for at least HonestRebuild, MissingBackdoorRebuild and
      CopycatCheater.
- [ ] Custom grader shows honest 1.0, assembly rejection, and graceful
      compile-error handling.
- [ ] Bittensor 11 `http_auth` + `set_weights` mentioned; no Axon/Dendrite/
      Synapse claim.
- [ ] Post-reveal **Published Audit Bundle** panel shown with sequence seed,
      revealed sources and scores, and the Download audit JSON button.
- [ ] Reproducibility described accurately: audit bundle = task bytecode + ABI
      + secret generator/sequence seeds + revealed miner sources/scores.
- [ ] SCDBench 42/600 cited; no unsourced market or revenue figures.
