# GlassBox: demo video script

Target length: about 2 minutes 30 seconds. Read only the **Say** lines aloud.

## Open these before recording

1. The dashboard: run `.venv/bin/glassbox demo --port 8080`, then open `http://127.0.0.1:8080`.
2. Two code panels, zoomed in, from `benchmarks/live_768_ai_miners/round_1798116067.json`:
   - Original: `if (target != owner) { require(...) }`
   - Sonnet's rebuild: `if (from != owner) { require(...) }`
3. A block explorer page or terminal showing the NetUID 768 weights revealed at block 8731147.
4. The benchmark table for the results scene (at the end of this file).

Do one full practice run of the dashboard round first. Cut any waiting time in the edit.

---

### 1. The hook (0:00 to 0:25)

**Show:** the two code panels side by side. Highlight `target`, then `from`.

**Say:**
> An AI rebuilt this smart contract from its raw bytecode. It compiles. It looks right. But one word is wrong. This rule should check who receives the tokens. The AI checked who sends them. So the owner can push anyone past the wallet limit. GlassBox caught it, and paid that miner less, on-chain.

### 2. The problem (0:25 to 0:45)

**Show:** the Challenge Panel, with bytecode filling the screen. On-screen text: "SCDBench, NeurIPS 2026: 42 of 600".

**Say:**
> Many smart contracts never publish their source code. All you can see is this. AI can try to turn it back into readable code, but in the SCDBench study, the best model fully rebuilt only 42 of 600 contracts. And a wrong answer can look perfect.

### 3. How it works (0:45 to 1:10)

**Show:** click "Run Live Commit-Reveal Round". Keep the "Self-deployed demonstration contract" badge in view.

**Say:**
> I'm Mohammed, and GlassBox is a Bittensor subnet that fixes this. Validators generate a fresh contract and share only its bytecode. Miners lock in their answer, then reveal it. GlassBox runs the original and the rebuild on separate test chains, sends both the same transactions, and compares what happens.

### 4. Cheating doesn't pay (1:10 to 1:30)

**Show:** the results table. Point to each miner as you name it: HonestRebuild, MissingBackdoorRebuild, ProxyCheater, CopycatCheater.

**Say:**
> This is a demo round, with test miners. The honest rebuild wins. Miss the hidden backdoor, and your score is capped at 0.4. Try to cheat with a proxy, zero. Copy someone else's answer, rejected.

### 5. It ran live (1:30 to 1:55)

**Show:** the NetUID 768 weights. On-screen text: "Testnet, one contract. Opus 0.985, Sonnet 0.400. Weights 0.937 and 0.063."

**Say:**
> I also ran it live on Bittensor testnet, with two real AI miners on the same contract. Opus scored 0.985. Sonnet made that one-word mistake, and mistyped a function code, so it scored 0.4. Opus received about 94 percent of the miner weight. That's one contract, but the whole loop worked on-chain.

### 6. Room to improve (1:55 to 2:15)

**Show:** the benchmark table.

**Say:**
> Then I made it harder. In local tests on the hard tier, Opus averaged 0.82 across 16 valid rounds. It read the burn rule correctly every time, but still slipped on the wallet limit. So miners have something real to compete on.

### 7. Close (2:15 to 2:30)

**Show:** the repo page, then the GlassBox name with "NetUID 768, Bittensor testnet".

**Say:**
> After each round, everything is published, so anyone can check the grading. These tests are strong evidence, not a mathematical proof. GlassBox: see what a contract really does. Thanks for watching.

---

## On-screen table for scene 6

| Hard tier, local benchmark, Opus 5.5 | Result |
|---|---|
| Mean, 16 valid rounds (one solver timeout counted as 0) | 0.8193 |
| Mean, all 20 rounds (4 lost when the host paused) | 0.6554 |
| Burn rule correct | 5 of 5 |
| Wallet-limit rule correct | 3 of 4 |

## Check before uploading

- [ ] The demo contract badge is readable in scenes 3 and 4.
- [ ] Scene 5 says "testnet" and "one contract".
- [ ] Scene 6 says "local", and both means are readable on screen.
- [ ] No seed phrase, password, API key, private file or notification is visible.
- [ ] Nobody could think Opus is proven better than Sonnet overall.
