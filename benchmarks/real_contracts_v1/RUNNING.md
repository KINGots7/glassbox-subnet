# Real contracts v1: how to run the models and score them

Runner: `scripts/real_contracts/run_models.py`. **`solve` has NOT been run.** No AI model has been called on these 10 contracts. What has been run: `prepare` (saves prompts; no model), `solve --dry-run` for both models (prints the command; no CLI call) and `score --dry-run-originals` (no model).

## Pinned settings (constants at the top of run_models.py, recorded in every output)

| setting | value |
|---|---|
| opus | `claude-opus-5-6` |
| sonnet | `claude-sonnet-5-6` |
| official sequence seed (grader) | `real-v1-official` (one fixed, published seed) |
| retry loop | the live miner's, unchanged: `glassbox.miner.ClaudeCLISolver.solve` |
| max attempts | 4 (`--max-attempts`; same as `ClaudeCLISolver.DEFAULT_MAX_ATTEMPTS`) |
| time budget | 1500 s **per contract in total**, all attempts together (`--timeout`) |
| runs per contract per model | one official run; reruns only for infrastructure errors (below) |

**1500 s is longer than a live round allows.** The live validator's default commit window is **360 s** (`glassbox/cli.py`, `--commit-window` default for `validator serve/run`). The miner stops **25 s** before the commit deadline (`glassbox/miner.py`, `DEFAULT_DEADLINE_BUFFER_SECONDS`), which leaves about **335 s** of solver time in a live round. (The local `benchmark-ai-miner` command defaults to 900 s.) A result here can therefore be better than the same model would get in a live round. This note is also written into every run record and into `RESULTS.md`.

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
# what would run, without calling the CLI (done for both models):
.venv/bin/python scripts/real_contracts/run_models.py solve --model opus --dry-run
.venv/bin/python scripts/real_contracts/run_models.py solve --model sonnet --dry-run

# the official runs (not executed yet):
.venv/bin/python scripts/real_contracts/run_models.py solve --model opus
.venv/bin/python scripts/real_contracts/run_models.py solve --model sonnet
# optional: --contracts rc01,rc02  --timeout 1500  --max-attempts 4
```

- **Saved prompt.** It uses the saved prompt text verbatim. Its sha256 is checked against `MANIFEST.json`, and the run refuses on a mismatch. The prompt is never rebuilt.
- **Command.** The default command is exactly `claude -p --tools "" --no-session-persistence --output-format json --model <pinned id>`. It runs in an empty temp dir with the prompt on stdin, so there are no tools, no web, and no file or explorer access.
- **The live miner's loop, unchanged.** The runner subclasses `ClaudeCLISolver` and calls its unchanged `solve`, with the saved prompt in place of `build_miner_prompt`. The retry rules and the retry message are the live ones. When a draft fails the miner's own checks (`extract_solidity_source` + `validate_candidate_source`: solc 0.8.20 compile + AST anti-cheat), the next attempt gets the live message: "Your previous draft (attempt N) failed validation. <error> Previous draft: … Fix the exact error above …". **The grader score is never shown to the model.** One detail of the live loop: when a CLI call itself fails (non-zero exit, CLI error JSON, timeout), the loop also moves on to the next attempt, as long as attempts and time remain. The runner keeps that behaviour as it is.
- **One total budget.** The 1500 s are passed to the loop the same way a round's commit deadline is: `commit_deadline = start + 1500`, buffer 0. Each attempt therefore gets `min(1500, remaining)` seconds, and the loop stops once the budget is used up.
- **What is recorded per contract** (`runs/<model_id>/rcNN.json`, for successes and failures alike):
  - `attempts_used`, and `first_attempt_valid` (whether the attempt-1 draft passed the miner's own checks)
  - `attempts[]`, one entry per attempt: the solver's `attempt_details` as the CLI reported them (usage, `cost_usd`, `duration_ms`, `duration_api_ms`, models, error), plus exit status, wall seconds, timeout flag and `error_class`
  - `wall_seconds` (total), `total_cost_usd` (the sum of the CLI-reported values), `model_reported` / `models_reported` (from the CLI)
  - the raw CLI JSON of every call (`cli_calls`), the prompt sha256, start/end UTC, the exact `command`, and `cli_env` (env var **names** only: all names passed to the CLI, plus the names set and unset by the operator; never values)
  - `failure_class`, `rerun_allowed` and `reruns`
- **Other output files.** `rcNN.sol` is written when a validated source came back. Every draft that failed validation is kept as `rcNN.attemptK.rejected_draft.sol` for audit. A run with no valid source is scored as a failure, as in a live round.
- **Cost.** With the `claude` CLI signed in on a Claude subscription, these runs cost **no extra API money**, but they use the plan's usage limits. `total_cost_usd` is the CLI's own reported figure, recorded as-is.

### Config isolation hook (for the operator)

```bash
.venv/bin/python scripts/real_contracts/run_models.py solve --model opus \
    --cli-extra-args "--setting-sources user --strict-mcp-config" \
    --cli-env CLAUDE_CONFIG_DIR=/path/to/clean/config --cli-env-unset SOME_VAR
```

- `--cli-extra-args` is shlex-split and appended after the default command.
- `--cli-env NAME=VALUE` sets a variable for the CLI process, and `--cli-env-unset NAME` removes one. Both can be repeated.
- Each run record holds the exact `command`, `default_command: true/false`, and `cli_env.set_names` / `unset_names` / `passed_names`. Values are never written. With no options, the command is the default one above.
- Use the same isolation flags for both models and for every contract, and say in the results which ones were used.

### Rerun rule (enforced in code)

**These count as failures and are never rerun:**
- model timeouts (the 1500 s budget used up)
- bad or invalid answers
- compile or safety (anti-cheat) failures after 4 attempts
- any other CLI error that is not listed below

**Only infrastructure errors may be rerun:**
- usage or rate limits (`rate limit`, `usage limit`, `429`, `overloaded`, `529`)
- sign-in or auth errors (`authentication`, `login`, `sign in`, `401`, `unauthorized`, `invalid api key`, `oauth`, `credential`)
- network errors (`network`, `ECONN*`, `ENOTFOUND`, `ETIMEDOUT`, `EAI_AGAIN`, `socket hang up`, `connection refused/reset`, `connect timeout`)
- the CLI failing to start

How a failed run is classified (`classify_error` / `classify_run` in `run_models.py`):
1. **Each attempt.**
   - A validation error (`forge build / solc…`, `anti-cheat gate failed…`, `LLM returned empty source`) is always `model_failure`, even if the compiler text happens to contain "429".
   - A CLI timeout (`claude CLI timed out…`) or the loop's `commit deadline budget exhausted` is always `model_failure`.
   - Any other CLI error is `infra_error` only if its text, stderr or error JSON matches the patterns above. Otherwise it is `model_failure`.
2. **The whole run** is classified by **the error that ended it** (the last attempt). If an earlier attempt hit a rate limit but the model then got its remaining attempts, the run is a model failure, not a rerun candidate. Attempts that hit infra errors are listed in `infra_error_attempts`.
3. **Harness errors.** A Python exception inside the harness itself is `harness_error`. It cannot be rerun with `--rerun-infra-error` and needs a reviewer decision.

How a rerun works:
- An existing official output is never overwritten without `--rerun-infra-error --reason "<text>"`.
- That rerun is allowed **only** when the saved run's `failure_class` is `infra_error`. Otherwise the runner refuses (exit code 2).
- On a rerun, the previous record is kept as `rcNN.run1.json` (then `run2`, …), and its rejected drafts are kept as `rcNN.run1.attemptK.rejected_draft.sol`. The new `rcNN.json` gets an entry in `reruns[]` with the preserved file name, the earlier failure class and ending error, the reason, and the time. Nothing is deleted.

## 3. score

```bash
.venv/bin/python scripts/real_contracts/run_models.py score --model opus
.venv/bin/python scripts/real_contracts/run_models.py score --model sonnet
.venv/bin/python scripts/real_contracts/run_models.py score --dry-run-originals   # done
```

For each of the 10 contracts:
1. **The unchanged grader**, run as in `scripts/real_contracts/self_grade.py`: `OriginalArtifact` from `tasks/rcNN.creation.hex` + `sources/rcNN.abi.json`, metadata `{"total_supply": <contracts.json>}`, and `grade_source(<contract name>, source, original, sequence_seed="real-v1-official")`. `deployed_bytecode` is read back from a local deploy of the original; the grader uses it only for audit metadata, not for scoring.
2. **The owner-power check** (`OWNER_POWERS.md`), with two results per contract:
   - **caught**: every `special_rule` scenario and every `non_owner_*` scenario passes. For rc02 only `deployer_transferfrom_without_allowance` counts. rc01 has no caught result (n/a).
   - **full match**: every scenario passes.

Reported per contract: behaviour_raw, behaviour, abi_f1, readability, total (all from the grader), caught, full match, failed scenario ids, attempts_used, first_attempt_valid, wall seconds and cost. The grader score and the owner check are **never combined** into one number.

**Missing or failed model outputs are scored as failures**: grader 0 on every field, not caught, no full match. They are listed under "Scored as failures" and are never skipped.

Output: `runs/<model_id>/results.json` + `RESULTS.md` (or `dry_run_originals/`), labelled an early result on 10 contracts, with the summary lines:

```
Caught: X of 9 (rc02–rc10)
Full match: Y of 10
First-try valid drafts: Z of 10
```

### Dry run on the originals (done; the verified source used as if it were the miner output, NOT a model result)

`dry_run_originals/RESULTS.md`:
- Grader totals 1.000 / 0.980 / 1.000 / 1.000 / 0.995 / 1.000 / 1.000 / 1.000 / 0.990 / 1.000 (rc01..rc10).
- behaviour_raw and abi_f1 are 1.000 everywhere, with no failed steps. This matches the earlier 3-seed self-grade.
- **Caught: 9 of 9 (rc02–rc10). Full match: 10 of 10.** First-try valid drafts: n/a (no model).

That outcome is expected for the originals themselves. It shows only that the pipeline works end to end.
