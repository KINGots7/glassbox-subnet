# Leak check for the Claude CLI (30 Dec 2026, before any model run)

Question: could the Claude CLI load anything that mentions GlassBox or these 10 contracts into the model's context, even though each attempt runs in an empty temp folder with `--tools ""`?

Checked on the run machine (Claude Code 2.1.341):

| Source | Finding |
|---|---|
| Global `~/.claude/CLAUDE.md` | none exists |
| `CLAUDE.md` / `CLAUDE.local.md` / `AGENTS.md` in `/`, `/tmp` (temp-dir parent), `/home`, `/home/box` | none exist |
| `~/.claude/settings.json` | keys `theme`, `env` only; env names: CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING, ENABLE_TOOL_SEARCH, CLAUDE_CODE_DISABLE_EXPLORE_INHERIT_CAP; **no hooks**, no enabled plugins listed |
| `~/.claude/hooks`, `~/.claude/agents` | do not exist |
| `~/.claude.json` | no `mcpServers`; account/feature caches only |
| `~/.claude/commands` | one generic `rate.md` (session rating); no project text |
| `~/.claude/skills` (aws-amplify, synced pptx/deep-research/android-widget-builder), `~/.claude/plugins` | searched for glassbox, the 10 contract names, `real_contracts`, `rcNN` ids and two addresses: only false positives ("pagination" → "paga", "drift" → "rift", a Google "Antigravity" plugin listing in the plugin directory cache). No GlassBox or contract content. With `--tools ""` skills/plugins can't be invoked anyway. |
| Auto-memory (`~/.claude/projects/<cwd>/memory`) | keyed by working directory. Each attempt runs in a fresh `/tmp/glassbox-claude-*` folder that has no memory. The `-tmp` project has session logs only, no memory folder. The `-workspace-glassbox-subnet` memory folder is empty and is not used from `/tmp`. |

Result: nothing that mentions GlassBox or these contracts is loaded, so no extra isolation was used. `--bare` was not an option, because it drops subscription (OAuth) sign-in and needs an API key.

Known, accepted leak (same as live miners): the temp folder name `/tmp/glassbox-claude-XXXX` appears in the CLI's environment section, so the model can see the word "glassbox". It doesn't identify any contract. The prompt itself contains only the task id (`rcNN`), the creation bytecode and the bytecode hints. Like any live task, the bytecode includes the token name/symbol strings.

Model ID check: one harmless test message per model before the run (see `runs/model_id_check.json`).
