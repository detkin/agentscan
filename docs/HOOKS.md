# Lifecycle hooks and unattended runs, per harness

What automatic mode (`modes/auto.md`) relies on in each coding agent: the user-level hook that starts a tick, and the command line that runs the agent unattended for analysis. Everything here was read from the vendor pages listed, on **December 2, 2026**. Nothing was run inside a real tool: the tests use fake home folders and a stand-in agent. When a vendor changes a format, this file and the module named in each section are what to update.

Each section says plainly how far it was verified:

- **verified against docs**: the file location, the shape and the event names were read on the vendor's documentation page.
- **partly verified**: said in the section, with what is missing.
- **not built**: no user-level hook mechanism was found, or the page that would describe it could not be opened.

## What gets installed

For a harness whose config folder exists, `auto enable` adds two entries:

| When | Runs | Why |
| --- | --- | --- |
| A session starts | `<python> <repo>/scripts/agentscan.py auto notice --trigger NAME` | Prints at most one line: when who can read the person's data changed, or when automatic mode needs them (a stopped publish, a failing analysis). At most once an hour it first looks at the vault for a change of readers (a few seconds at most, silent when offline), whether automatic mode is on or off. Silent and fast otherwise |
| A session ends, or the closest event the harness has | `<python> <repo>/scripts/agentscan.py auto tick --detach --trigger NAME` | Starts a tick in the background and returns at once. The tick is throttled to one an hour, so an event that fires after every turn is cheap |

`auto enable --notices-only` adds the first entry alone, for people who do not use automatic mode, and adds nothing in Cursor and Antigravity, where a hook has no documented way to show a line.

`AGENTSCAN_HOME=...` is put in front when the person uses a non-default data root. The hourly scheduled entry (`schedule`, launchd or cron) runs `auto tick --trigger schedule --quiet` for every tool below that has no hook, and for any hook that does not fire.

## Hooks

### Claude Code: verified against docs

- Source: <https://code.claude.com/docs/en/hooks>
- File: `~/.claude/settings.json`, key `hooks`: `{"Event": [{"matcher": "...", "hooks": [{"type": "command", "command": "...", "timeout": 10}]}]}`. Timeout in seconds.
- Events used: `SessionStart` with matcher `startup|resume` (notice), `SessionEnd` (tick). The docs give `SessionEnd` hooks a shared budget of 1.5 seconds, raised to a hook's own `timeout`; the detached tick returns well inside it.
- Output: plain stdout from a `SessionStart` hook goes to the model, not the person, so the notice is printed as `{"systemMessage": "..."}`, which the docs describe as a warning shown to the user.
- Module: `scripts/hooks/claude.py`.

### Codex CLI: verified against docs

- Source: <https://developers.openai.com/codex/hooks> (it redirected to `learn.chatgpt.com/docs/hooks.md`, which is what was read).
- File: `~/.codex/hooks.json` (`$CODEX_HOME/hooks.json`), the same matcher-group shape as Claude Code, or inline `[[hooks.Event]]` tables in `~/.codex/config.toml`. Hooks are on by default; `[features] hooks = false` turns them off.
- Events used: `SessionStart` with matcher `startup|resume` (notice), `SessionEnd` (tick; default timeout 1 second, at most 3, so ours is set to 3). `SessionEnd` runs when a conversation is archived or deleted, when Codex closes normally, or after 30 idle minutes.
- Output: the notice is `{"systemMessage": "..."}`. Plain text would be added as developer context instead.
- **The person has to trust the hook.** The docs say a new or changed hook is skipped until it has been reviewed (`/hooks` in the CLI). `auto enable` says so; until then Codex sessions are covered by the hourly entry.
- Which file: `hooks.json`, unless `config.toml` already has `[[hooks.…]]` tables and there is no `hooks.json` (Codex warns when one layer uses both). `config.toml` is TOML, which Python 3.9 cannot parse and the standard library cannot write, so it is edited as text: one block between two marker comments, appended at the end. The edit is refused, with the block printed to add by hand, when hooks are switched off, when `hooks` is written as a key or as a plain `[hooks]` table, or when a marker has no pair. On Python 3.11 and later the result is also parsed with `tomllib` before it is written.
- The older `notify` setting was not used: the hooks page does not mention it.
- Module: `scripts/hooks/codex.py`.

### Gemini CLI: verified against docs

- Sources: <https://geminicli.com/docs/hooks/>, <https://geminicli.com/docs/hooks/reference/>
- File: `~/.gemini/settings.json`, key `hooks`, matcher groups with handlers `{"type": "command", "command": "...", "name": "...", "timeout": 10000}`. Timeout in milliseconds.
- Events used: `SessionStart` (notice), `SessionEnd` (tick). The reference says the CLI does not wait for a `SessionEnd` hook, which suits a detached tick.
- Output: a hook may print nothing on stdout except one JSON object. `auto notice` prints `{"systemMessage": "..."}` or `{}`, and `auto tick --detach` prints `{}`.
- Not confirmed on those pages: whether a settings file with comments is accepted by Gemini. Ours is refused by `auto enable` when it is not plain JSON.
- Module: `scripts/hooks/gemini.py`.

### Cursor: partly verified (vendor forum, not the docs page)

- The documentation URLs (<https://cursor.com/docs/hooks>, <https://cursor.com/docs/agent/hooks>) redirected to another host that could not be opened from the environment this was written in. What follows comes from two threads on the vendor's forum with replies from Cursor staff: <https://forum.cursor.com/t/cursor-cli-2026-11-05-macos-user-level-cursor-hooks-json-is-never-loaded-project-level-cursor-hooks-json-works/177989> and <https://forum.cursor.com/t/sessionend-hook-fires-only-on-window-close-after-shell-exec-teardown-plugin-hook-commands-can-never-execute/165492>.
- File: `~/.cursor/hooks.json`, `{"version": 1, "hooks": {"event": [{"command": "..."}]}}`. Staff state that the IDE and the CLI both read this file.
- Events used: `sessionStart` (notice), `stop` (tick). `stop` fires at the end of an agent turn; staff describe `sessionEnd` as tied to the window closing and, at the time, unable to run a command, and recommend `stop` as the per-turn trigger. Staff also say headless mode (`agent -p`) does not run `stop`.
- Output: both commands print `{}`. No documented way to show a line to the person from a hook was found, so in Cursor a notice is not shown; it appears in the next session of another tool, and in `auto status`.
- Open on the first thread: a report that the CLI did not load the user-level file on one machine, unresolved when read.
- Module: `scripts/hooks/cursor.py`.

### GitHub Copilot CLI: verified against docs

- Source: <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference>
- File: any `*.json` in `~/.copilot/hooks/` (`$COPILOT_HOME/hooks/`). Ours is `agentscan.json`, a file of its own: `{"version": 1, "hooks": {"sessionStart": [{"type": "command", "bash": "...", "timeoutSec": 10}], "sessionEnd": [...]}}`.
- Events used: `sessionStart` (notice), `sessionEnd` (tick).
- Output: only `additionalContext` from `sessionStart` is used by Copilot, so the notice is printed as `{"additionalContext": "..."}`. That reaches the model, which may or may not pass it on. `sessionEnd` output is ignored.
- Not confirmed: whether command hooks run in `-p` mode.
- Module: `scripts/hooks/copilot.py`.

### Kiro: partly verified

- Sources: <https://kiro.dev/docs/hooks/>, <https://kiro.dev/docs/hooks/types/>
- File: any JSON file in `~/.kiro/hooks/`, which the hooks page describes as running in every workspace (CLI V3). Ours is `agentscan.json`: `{"version": "v1", "hooks": [{"name": "...", "trigger": "...", "action": {"type": "command", "command": "..."}, "timeout": 10}]}`. That schema is from the hooks page.
- Events used: `SessionStart` (notice), `SessionEnd` (tick, CLI V3 only).
- What is missing: the types page gives `SessionStart` and `SessionEnd` as event names; neither page shows a complete hook file using them as `trigger` values. If Kiro wants another spelling, the entries will not fire, and the hourly entry covers Kiro. What Kiro does with a command's stdout was not found either, so the notice is a plain line.
- Module: `scripts/hooks/kiro.py`.

### Qwen Code: verified against docs

- Source: <https://qwenlm.github.io/qwen-code-docs/en/users/features/hooks/>
- File: `settings.json` at user level (`~/.qwen/settings.json`), key `hooks`, the matcher-group shape, timeout in seconds. Hooks are on by default (`"disableAllHooks": true` turns them off).
- Events used: `SessionStart` (notice), `SessionEnd` (tick).
- Output: `{"systemMessage": "..."}` or `{}`.
- Module: `scripts/hooks/qwen.py`.

### Google Antigravity: verified against docs

- Source: <https://antigravity.google/docs/hooks>
- File: `~/.gemini/config/hooks.json`, the global level for the app, the IDE and the CLI. It maps a hook name to its events: ours is the key `agentscan`, `{"SessionStart": [{"type": "command", "command": "...", "timeout": 10}], "Stop": [...]}`. Timeout in seconds.
- Events used: `SessionStart` (notice), `Stop` (tick; there is no session-end event, and `Stop` fires when the execution loop ends).
- Output: hooks return JSON, so both commands print `{}`. No documented way to show a line to the person was found.
- Module: `scripts/hooks/antigravity.py`.

### Not built

| Tool | Why |
| --- | --- |
| OpenCode | Extension is by plugin: JavaScript or TypeScript modules in `~/.config/opencode/plugins/` (<https://opencode.ai/docs/plugins/>). That is code this project would have to ship and keep working against a plugin API whose event page was not reached, not an entry in a config file. Covered by the hourly entry |
| Cline, Roo Code, Kilo | The hooks page (<https://docs.cline.bot/customization/hooks>) was a stub pointing at SDK plugins when read. Nothing confirmed |
| Factory Droid | The hooks pages (`docs.factory.ai`) redirected to a host that could not be opened. Nothing confirmed |
| Amp, Goose | No hook mechanism found in a search of their documentation |
| Claude's desktop agent (Cowork) | No user-level command hooks |

All of these are still collected: `auto status` lists them as `present, no hook mechanism`, and the hourly entry picks their sessions up.

## Unattended analysis

`scripts/headless.py` holds one adapter per harness with a documented non-interactive mode. The person picks one with `auto enable --harness NAME`; otherwise the first whose command is on PATH is used, in the order below. Each runs with the repository as working directory, `AGENTSCAN_HOME` set, a hard timeout, and its output discarded. `PROMPT` is the text of `modes/auto-analyze.md` plus the path of the work order.

No adapter uses a flag that approves everything (`--dangerously-skip-permissions`, `--yolo`, `--force`, `--allow-all`). Where a harness cannot allow single commands, the agent gets file edits only, and the tick does the commands itself (`batches` before, `episodes build` and `summary build` after).

| Harness | Command line | What the agent may do | Source |
| --- | --- | --- | --- |
| `claude` | `claude -p PROMPT --permission-mode dontAsk --no-session-persistence --add-dir DATA_ROOT --allowedTools Read "Edit(//DATA_ROOT/local/analysis/**)" "Bash(python3 scripts/agentscan.py batches *)" "Bash(python3 scripts/agentscan.py episodes build *)" "Bash(python3 scripts/agentscan.py stats *)" "Bash(python3 scripts/agentscan.py summary build *)"` | Read files; edit only under the analysis folder; run only those four commands. `dontAsk` denies everything else. The session is not saved, so there is nothing for the collector to pick up | <https://code.claude.com/docs/en/headless>, <https://code.claude.com/docs/en/cli-reference>, <https://code.claude.com/docs/en/permissions> |
| `codex` | `codex exec --sandbox workspace-write --skip-git-repo-check --ephemeral --add-dir DATA_ROOT PROMPT` | The workspace-write sandbox: writes limited to this checkout and the data root. `--ephemeral` does not save the session | <https://developers.openai.com/codex/noninteractive> |
| `gemini` | `gemini -p PROMPT --approval-mode auto_edit --include-directories DATA_ROOT` | File edits are approved automatically | <https://geminicli.com/docs/cli/cli-reference/>, <https://geminicli.com/docs/cli/headless/> |
| `copilot` | `copilot -p PROMPT -s --no-ask-user --add-dir DATA_ROOT --allow-tool=write` | The write tool only; the docs say a request that still needs approval is denied in a non-interactive run | <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference> |
| `qwen` | `qwen -p PROMPT --approval-mode auto-edit --include-directories DATA_ROOT` | File edits are approved automatically | <https://qwenlm.github.io/qwen-code-docs/en/users/features/headless> |
| `opencode` | `opencode run PROMPT` | Whatever the person's own OpenCode permission config allows; no flag widens it | <https://opencode.ai/docs/cli/> |

How far each was verified:

- **Claude Code.** Every flag is on the pages above, and each was also found in `claude --help` of version 2.1.334. The permission rule forms (`Edit(//absolute/path/**)`, `Bash(command *)`) are from the permissions page. Not run with a real model.
- **Codex CLI.** `--sandbox workspace-write`, `--skip-git-repo-check` and `--ephemeral` are on the non-interactive page. `--add-dir` appears there in the context of resuming a session; the command-line reference that would confirm it for a first run redirected to a page that could not be opened. If Codex rejects it, the run fails, is recorded, and backs off.
- **Gemini CLI and Qwen Code.** The flags are documented. Neither set of docs says what happens to a shell command that needs approval in a non-interactive run, so these agents may be unable to check their own work; the tick checks it regardless.
- **Copilot CLI.** Documented flags. `--allow-tool` can match a shell command exactly but takes no arguments pattern for one, so no shell access is given.
- **OpenCode.** Only `opencode run PROMPT` is used. Its default permission behavior in `run` is not stated on the page read.
- **Cursor CLI: no adapter.** The pages for its print mode (<https://cursor.com/docs/cli/headless>) could not be opened, and the only way known to let it write files unattended is a flag that also lets it run any command. `auto enable --harness cursor` is refused with that reason.
- **Kiro CLI, Factory Droid, Antigravity CLI, Amp, Goose: no adapter.** Their non-interactive modes were not looked up for this work.

The agent's own session would be collected like any other. Two things prevent that: where the harness can run without saving a session it does (`--no-session-persistence`, `--ephemeral`), and the prompt's first line is `[agentscan:auto]`, which makes the collector flag the session as automated whatever tool wrote it. The agent's process tree carries `AGENTSCAN_AUTO_CHILD=1`, so the hooks it fires itself start no second tick and print no notice.

## Pages that could not be opened

Redirects from these went to a host the environment would not fetch, so nothing on them was used:

- `https://cursor.com/docs/hooks`, `https://cursor.com/docs/agent/hooks`, `https://cursor.com/docs/cli/headless`, `https://cursor.com/docs/cli/reference/parameters`, `https://docs.cursor.com/en/cli/headless`
- `https://docs.factory.ai/reference/hooks-reference`, `https://docs.factory.ai/cli/configuration/hooks-guide`
- `https://developers.openai.com/codex/cli/reference` (the Codex command-line reference)
