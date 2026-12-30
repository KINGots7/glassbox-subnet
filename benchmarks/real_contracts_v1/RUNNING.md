# Real contracts v1: how to run the models and score them

Runner: `scripts/real_contracts/run_models.py`. **`solve` has NOT been run.** No AI model has been called on these 10 contracts. What has been run: `prepare` (saves prompts; no model) and `score --dry-run-originals` (no model).

## Pinned settings (constants at the top of run_models.py, recorded in every output)

| setting | value |
|---|---|
| opus | `claude-opus-5-6` |
| sonnet | `claude-sonnet-5-6` |
| official sequence seed (grader) | `real-v1-official` (one fixed, published seed) |
| timeout per contract | 1500 s (`--timeout`) |
| max attempts | 1 (`--max-attempts`; the miner's validation-retry loop, 1 = a single CLI call) |
| attempts per contract per model | one official attempt; no reruns for a better score |

## 1. prepare (done)

```bash
.venv/bin/python scripts/real_contracts/run_models.py prepare          # refuses to overwrite
.venv/bin/python scripts/real_contracts/run_models.py prepare --force  # only if you really mean to re-freeze
```

For rc01..rc10 it builds the public task `{"type":"creation","task_id":"rcNN","creation_bytecode":<tasks/rcNN.creation.hex>}` and saves:
- `prompts/rcNN.prompt.txt`: the exact output of `glassbox.miner.build_miner_prompt` (unchanged)
- `prompts/rcNN.hints.json`: `build_bytecode_hints` output
- `prompts/rcNN.task.json`: the public task
- `prompts/MANIFEST.json`: sha256 of every file

The prompt includes the miner's optional best-effort 4byte.directory lookup, made by the harness, not by the model. That lookup is cached during `prepare`, so the prompt and hints come from the same single lookup. It was enabled and reached the network on this run (`fourbyte_lookup_enabled: true`; 0–4 remote matches per contract). The result is frozen in the saved prompt.

## 2. solve (NOT run)

```bash
# what would run, without calling the CLI:
.venv/bin/python scripts/real_contracts/run_models.py solve --model opus --dry-run
.venv/bin/python scripts/real_contracts/run_models.py solve --model sonnet --dry-run

# the official runs (not executed yet):
.venv/bin/python scripts/real_contracts/run_models.py solve --model opus
.venv/bin/python scripts/real_contracts/run_models.py solve --model sonnet
# optional: --contracts rc01,rc02  --timeout 1500  --max-attempts 1
```

- It uses the **saved prompt text verbatim**. Its sha256 is checked against `MANIFEST.json` and the run refuses on mismatch. The prompt is never rebuilt.
- It uses the Claude CLI exactly like `glassbox.miner.ClaudeCLISolver` (a subclass: the unchanged `solve` with the saved prompt in place of `build_miner_prompt`). Each call is `claude -p --tools "" --no-session-persistence --output-format json --model <pinned id>`, run in an empty temp dir with the prompt on stdin. So there are no tools, no web, no file or explorer access. The usual solc 0.8.20 + anti-cheat validation applies to the returned source.
- Output per contract, saved for successes, failures and timeouts: `runs/<model_id>/rcNN.json`. It holds the prompt sha256, model requested, model reported by the CLI, start/end UTC, wall seconds, timeout flag, exit status, the raw CLI JSON (incl. `usage` and `total_cost_usd`), solver metadata and error text. Also `runs/<model_id>/rcNN.sol` when a validated source came back. If the draft failed validation, it is kept as `rcNN.rejected_draft.sol` for audit and scored as "no submission", as in a live round.
- **No reruns.** An existing official output is never overwritten. `--force-rerun-with-reason "<text>"` moves the old files to `runs/<model_id>/superseded/<timestamp>/` and records the reason in the new output.
- **Cost:** with the `claude` CLI signed in on a Claude subscription, these runs cost **no extra API money** but use the plan's usage limits. `total_cost_usd` in the CLI JSON is the CLI's own reported figure and is recorded as-is.

## 3. score

```bash
.venv/bin/python scripts/real_contracts/run_models.py score --model opus
.venv/bin/python scripts/real_contracts/run_models.py score --model sonnet
.venv/bin/python scripts/real_contracts/run_models.py score --dry-run-originals   # done
```

For each contract with an output:
1. **The unchanged grader**, as in `scripts/real_contracts/self_grade.py`: `OriginalArtifact` from `tasks/rcNN.creation.hex` + `sources/rcNN.abi.json`, metadata `{"total_supply": <contracts.json>}`, `grade_source(<contract name>, source, original, sequence_seed="real-v1-official")`. (`deployed_bytecode` is read back from a local deploy of the original; the grader uses it only for audit metadata, not for scoring.) It reports behaviour_raw, behaviour, abi_f1, readability, backdoor checks and total **separately**.
2. **The owner-power check** (`OWNER_POWERS.md`), reported **separately**.

The two are never combined into one number. Output: `runs/<model_id>/results.json` + `RESULTS.md` (or `dry_run_originals/`). It includes the line `Owner powers/limits caught: X of 8 (rc03–rc10)` and is labelled an early result on 10 contracts.

### Dry run on the originals (done; verified source used as if it were the miner output, NOT a model result)

`dry_run_originals/RESULTS.md`: grader totals 1.000 / 0.980 / 1.000 / 1.000 / 0.995 / 1.000 / 1.000 / 1.000 / 0.990 / 1.000 (rc01..rc10). behaviour_raw and abi_f1 are 1.000 everywhere, with no failed steps; this matches the earlier 3-seed self-grade. Owner check: all scenarios pass on all 10. **Owner powers/limits caught: 8 of 8 (rc03–rc10)**. That is expected for the originals themselves and shows only that the pipeline works end to end.
