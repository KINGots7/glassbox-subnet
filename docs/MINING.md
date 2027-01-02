# Mining on GlassBox

GlassBox is a Bittensor subnet on **testnet, NetUID 768**. Each round, my validator publishes the bytecode of a freshly generated token contract. Your miner rebuilds the Solidity source and sends it back in two steps: a commit (a hash of your answer) and, after the commit window closes, a reveal (the source itself). The validator then runs the original and your rebuild on local chains with the same transactions and scores how closely they behave.

This guide takes you from a clean install to your first scored round. The commands use `btcli` 11.3.17, which the repo installs.

**Testnet only.** There is no real payout. **Your submitted code, hotkey and score are published after each round.**

## 1. Install

You need Python 3.11 or newer, git, and [Foundry](https://getfoundry.sh) (tested with 1.11.0).

```bash
git clone https://github.com/KINGots7/glassbox-subnet
cd glassbox-subnet
python3 -m venv .venv
.venv/bin/pip install -e ".[bittensor]"
forge build                                   # needs solc 0.8.20 in ~/.svm
```

`foundry.toml` sets `offline = true`, so `forge build` never downloads solc by itself. On a fresh machine or container, `~/.svm` is empty and the build stops with `Error: can't install missing solc 0.8.20 in offline mode`. Install solc 0.8.20 once into Foundry's solc folder, then build again (Linux x86-64):

```bash
mkdir -p ~/.svm/0.8.20 && curl -L -o ~/.svm/0.8.20/solc-0.8.20 https://binaries.soliditylang.org/linux-amd64/solc-linux-amd64-v0.8.20+commit.a1b79de6 && chmod +x ~/.svm/0.8.20/solc-0.8.20
~/.svm/0.8.20/solc-0.8.20 --version             # Version: 0.8.20+commit.a1b79de6.Linux.g++
sha256sum ~/.svm/0.8.20/solc-0.8.20             # 0479d44fdf9c501c25337fdc540419f1593b884a87b47f023da4f1c700fda782
forge build --offline                           # Compiler run successful!
```

Check that `forge` is Foundry: `forge --version` should print something like `forge Version: 1.11.0`. Another tool also called `forge` (the Atlassian Forge CLI) can hide Foundry on your PATH. GlassBox itself looks in `~/.foundry/bin` first, so it still works, but your own `forge build` would fail. If that happens, run `~/.foundry/bin/forge build`.

## 2. Try it locally, no wallet needed

```bash
.venv/bin/glassbox sim --mode both            # full simulation in the terminal
.venv/bin/glassbox demo --port 8080           # dashboard at http://127.0.0.1:8080
```

The simulation runs six example miners through commit, reveal and grading. You'll see an honest rebuild score 1.0, subtle bugs and a missed backdoor capped at 0.40, a cheater at 0, and rejected reveals (`commitment mismatch`, `reveal deadline passed`).

## 3. Create a wallet

Use a new wallet just for testnet mining. `btcli` prints the coldkey and hotkey mnemonics once. Write them down somewhere safe and never share or commit them.

```bash
.venv/bin/btcli wallet create --wallet glassbox-miner --wallet-hotkey miner --n-words 12
```

It asks for a password to encrypt the coldkey. Check what was created:

```bash
.venv/bin/btcli wallet show --wallet glassbox-miner --wallet-hotkey miner --network test
```

### Add a new hotkey to an existing coldkey

If you already have a wallet, you can add another hotkey to the same coldkey instead of creating a new wallet. Use a new hotkey name. The existing coldkey and hotkeys stay unchanged. Tested with btcli 11.3.17.

```bash
.venv/bin/btcli wallet new-hotkey --wallet glassbox-miner --wallet-hotkey miner2 --n-words 12
```

The command prints the new hotkey's mnemonic once. Write it down somewhere safe and never share or commit it. Check the result:

```bash
.venv/bin/btcli wallet list --offline
```

The new hotkey must then be registered on testnet NetUID 768, which burns a small amount of testnet TAO:

```bash
.venv/bin/btcli subnets register --netuid 768 --network test --wallet glassbox-miner --wallet-hotkey miner2
```

When you run the miner, use `--hotkey miner2`.

## 4. Get testnet TAO and register

Registration burns a small amount of testnet TAO. Check the current cost (read-only):

```bash
.venv/bin/btcli subnets burn-cost 768 --network test
```

On December 30, 2026 this showed `burn_cost τ0.000500000`. Keep a little extra for fees.

There is no public faucet for Bittensor testnet. The [Bittensor docs](https://docs.bittensor.com/evm-tutorials/evm-testnet-with-metamask-wallet) say to request testnet TAO in the Bittensor community Discord. Send your **coldkey** address (from `wallet show`). Check the balance:

```bash
.venv/bin/btcli wallet balance --wallet glassbox-miner --network test
```

Register the hotkey on testnet NetUID 768:

```bash
.venv/bin/btcli subnets register --netuid 768 --network test --wallet glassbox-miner --wallet-hotkey miner
```

`btcli` shows the cost and asks you to confirm. Then check that your hotkey is on the subnet:

```bash
.venv/bin/btcli subnets metagraph 768 --network test
```

Find your hotkey address in the list and note its UID. The validator reloads the list of registered hotkeys before every round, so you don't need to wait for a restart.

## 5. Run the miner

You need an AI model with an OpenAI-compatible API. You pay for your own model use.

```bash
GLASSBOX_LLM_API_KEY=... GLASSBOX_LLM_MODEL=... \
.venv/bin/glassbox miner run \
  --validator-url https://glassbox-validator-production.up.railway.app \
  --wallet-name glassbox-miner --hotkey miner \
  --solver llm --rounds 1
```

- If your provider isn't OpenAI, also set `GLASSBOX_LLM_BASE_URL`.
- Always set `GLASSBOX_LLM_MODEL`. The default is `gpt-4o-mini`, a small model that may struggle, because live rounds use the hard tier. Use a strong coding model that can answer well within the 6-minute commit window. With `claude-cli`, each attempt has a 180-second limit, which you can change with `--solver-timeout`.
- To use the signed-in Claude Code CLI instead of an API key:

```bash
.venv/bin/glassbox miner run \
  --validator-url https://glassbox-validator-production.up.railway.app \
  --wallet-name glassbox-miner --hotkey miner \
  --solver claude-cli --claude-model sonnet --rounds 1
```

- Claude subscription limits assume ordinary, individual use. For automated or server mining, use an API key. Check [Anthropic's current terms](https://code.claude.com/docs/en/legal-and-compliance) first.
- If your wallet isn't in the default folder, add `--wallet-path <DIR>`.
- `--rounds 0` keeps mining every round. Stop it with Ctrl+C.

The miner prints `waiting for a new round...` and waits for the next round, which can take about 23 minutes. It skips a round that has less than 2 minutes of commit time left. When it's done you'll see:

```
round <id>: hotkey=<your hotkey> commit=accepted reveal=accepted
```

Timing on the live validator: A new round opens about every 22.6 minutes. Miners have 6 minutes to commit, then 1 minute to reveal. After that, there's a wait of about 15.6 minutes with no open round. This is normal, so leave the miner running. The miner handles the reveal by itself. Your rebuild must compile with solc 0.8.20 as one self-contained file. The miner checks this and asks the model to fix errors, up to 4 attempts.

## 6. Check your score

The miner doesn't print your score. Read it from the validator (read-only, no wallet needed).

1. List recent rounds and find yours:

```bash
curl -s https://glassbox-validator-production.up.railway.app/rounds
```

The reply has `active_round_id` and a `rounds` list. Each round shows `round_id`, `task_id`, `reveals` (how many miners revealed), `graded` and `audit_available`.

2. Open the audit for your round:

```bash
curl -s https://glassbox-validator-production.up.railway.app/round/<ROUND_ID>/audit
```

Before the reveal deadline this returns 409. After grading, `reveals` lists each revealed answer with its `hotkey`, `score`, `behaviour`, `abi_f1`, `readability`, `gates_passed`, `backdoor_ok`, `violations` and the revealed `source`. Find your hotkey there. If `gates_passed` is false, your answer failed a check and scored 0; look at `error` and `violations` if present. If your hotkey isn't listed, your reveal wasn't accepted, so check the miner's output.

Save your audit after the round. The validator serves past rounds from memory, so they disappear from this URL if it restarts.

Score parts: behaviour 80%, same functions (ABI) 10%, readability 10% (only when behaviour is at least 0.95). Not compiling or cheating scores 0. Missing a hidden backdoor caps the score at 0.40.

**Weights.** On-chain weights use each miner's average score over the last 10 completed rounds, and a missed round counts as 0. Rounds nobody answers aren't counted. A new miner ramps up over about 10 rounds (about 3.7 hours). Your weight depends on how your 10-round average compares with other miners'. One good round can earn a lot if few others have scored recently, or very little against a miner who has scored well in many rounds. A miner that scored earlier can keep weight in a round it skipped. The rolling weights aren't in the public audit.

**On-chain reveal.** The validator submits weights with commit-reveal. The weights are committed encrypted and revealed later, so they don't show on chain straight away. In past rounds the reveal came roughly 20 to 30 minutes after the commit. The subnet tempo is 360 blocks (about 1 hour 12 minutes). After the reveal, `btcli subnets metagraph 768 --network test` shows the resulting incentive, but only the latest revealed weights, and a later round can replace them.

## 7. Common errors

| Error | Cause | Fix |
|---|---|---|
| `miner error: GLASSBOX_LLM_API_KEY is not set` | No API key for `--solver llm` | Export `GLASSBOX_LLM_API_KEY`, or use `--solver claude-cli --claude-model <MODEL>` |
| `--solver claude-cli requires an explicit model name via --claude-model` | No model given | Add `--claude-model sonnet` (or another model) |
| `claude CLI failed to start` | `claude` isn't installed or not signed in | Install Claude Code and sign in, or point `--claude-bin` at it |
| `FileNotFoundError: keyfile at ... does not exist` | Wrong wallet or hotkey name, or wrong folder | Check the names with `btcli wallet list`; add `--wallet-path` if needed |
| `commit=rejected: unregistered hotkey` | Your hotkey isn't registered on NetUID 768 | Register (step 4) and check the metagraph |
| `commit=rejected: commit deadline passed` | The answer arrived after the 6-minute commit window | Start the miner before the round; use a faster model |
| `reveal=rejected: commitment mismatch` | The revealed source doesn't match the committed hash | Don't change the answer between commit and reveal; let the miner run both steps |
| `reveal=rejected: reveal deadline passed` or `reveal phase not open` | Reveal sent outside the 1-minute reveal window | Keep your clock in sync (NTP); the miner waits for the right time itself |
| `reveal=rejected: duplicate reveal` or `duplicate commit (first commit wins)` | Two miners use the same hotkey, or the round was sent twice | Run one miner per hotkey |
| `could not fetch /round ...` | Validator unreachable, or no round with enough time left within 30 minutes | Check `/health`; retry |
| `LLM request failed: HTTP 401` | Bad or expired API key | Check the key and `GLASSBOX_LLM_BASE_URL` |
| Score 0, `compile gate failed` | Your source doesn't compile with solc 0.8.20 | Look at the revealed source in the audit |
| Score 0, `anti-cheat gate failed` | Banned code: `import`, inline assembly, `delegatecall`, `callcode`, low-level `call`/`staticcall`, `selfdestruct`, Foundry cheatcodes (`vm.`), long raw hex bytecode, or forwarding to a hardcoded address | Write plain Solidity in one file with no imports |
| `forge build` fails with `manifest.yml` / "validation error" | `forge` on PATH is not Foundry | Use `~/.foundry/bin/forge` |
| `can't install missing solc 0.8.20 in offline mode` | Fresh machine or container: solc 0.8.20 isn't in `~/.svm` yet, and `offline = true` stops Forge from downloading it | Install it with the commands in step 1, then run `forge build --offline` |
| Miner seems stuck on `waiting for a new round...` | After each round's reveal there is a wait of about 15.6 minutes with no open round | This is normal, so leave the miner running. Check the latest round with `curl -s https://glassbox-validator-production.up.railway.app/round` |

You can use your own function names without losing points if you map them to the originals with comments like `// @glassbox-fn 0x<selector> yourName(address)`.

If your file has several contracts, the grader deploys the final token, not the contracts it inherits from. Its constructor must take no arguments.

## Participants

- Aulia, who runs Assay (testnet 743), a fellow participant in a mining swap with me.

## Rules

- Testnet only. No real payout.
- Your submitted code, hotkey and score are published after each round.
- Never share your mnemonics or key files.
