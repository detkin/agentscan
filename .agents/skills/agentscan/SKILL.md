---
name: agentscan
description: >-
  Analyze how you or your team work with AI coding agents. Use when the user
  asks how they use AI, wants a report on their coding-agent sessions, wants to
  share a summary with their team, or wants a team report from an agentscan
  vault.
arguments: mode
user-invocable: true
argument-hint: "[setup | collect | analyze | share | me | readers | sync | report | compare | ask | trends | dashboard | schedule | auto | doctor | update]"
license: Apache-2.0
---

# agentscan router

## Project root

Before reading any repo-relative path, find `PROJECT_ROOT`. Resolve every path against it, never against the current working directory.

1. Take the real path of this file: follow symbolic links (`realpath`, `readlink -f`, or `python3 -c "import os,sys; print(os.path.realpath(sys.argv[1]))" <this file>`). Start at its directory and walk upward to the nearest directory containing both `AGENTS.md` and `modes/`. A user-level entry (`~/.claude/skills/agentscan`, `~/.agents/skills/agentscan`) is a link into the installed app, and a clone carries `.claude/skills/agentscan`, a link to this directory, so the walk ends at the right root either way. Walking up from the link's own path, unresolved, also works inside a clone.
2. If the walk finds no such directory (your tool showed you only the link's path, or this skill is a copy: the installer copies it for an agent that does not follow links, and a skill manager such as sx distributes copies), run `agentscan root`. It prints the root. If that command is not found, read `app` from `~/.local/share/agentscan/install.json` (`$XDG_DATA_HOME/agentscan/install.json` when that variable is set).
3. If neither names a directory that holds `AGENTS.md` and `modes/`, agentscan is not installed on this machine. Tell the user in one line to run the installer, and stop:

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
```

Then, once per session, run from the root you found:

```bash
python3 scripts/agentscan.py root --json
```

Use its `root` as `PROJECT_ROOT` from here on. It differs from where you are only when this copy sits in a coding agent's plugin cache and an installed copy exists. If `hint` is not empty (a plugin cache and no installed copy), show it to the user once, in one line, and carry on: every mode works from here, and only `auto enable` and `schedule install` refuse, because hooks record a path that must outlive a plugin update.

## Session start

Once per session, before routing, run from `PROJECT_ROOT`:

```bash
python3 scripts/agentscan.py auto status --json
```

Then, whether automatic mode is on or off:

- Run `python3 scripts/agentscan.py auto notice`. It prints at most one line. If it prints one, show it to the user once, in full and as it is. If it prints nothing, say nothing. When a vault is configured the command first looks at the vault itself for a change of who can read the user's data, at most once an hour and for a few seconds at most, so this step is how a user with no hooks installed hears about one.
- A line that says "the readers of your data changed" is news the user is owed and is printed once: a reader was added or removed, or a key was replaced, with who did it. Read it out even when the user asked for something else. `modes/readers.md` explains it.
- A line that says "the keys your files are encrypted to changed and need your confirmation" is repeated until the user has confirmed. Read it out in full and offer the `readers` mode ("Review a change that needs a confirmation"). Never run `readers confirm` as a reaction to it.
- For any other line, offer the `auto` mode to deal with it. Do not start `analyze` or `share` as a reaction to it, and never clear what a notice is about by other means: a stopped publish waits for the user.

If `enabled` is true, automatic mode is on (`modes/auto.md`): sessions are collected, analyzed and, when `share` is true, published without anyone running a command.

If `enabled` is false and `notices_only` is true, only the session-start notice is installed: nothing is collected, analyzed or published on its own.

If `enabled` is false, check the weekly collect instead:

```bash
python3 scripts/agentscan.py schedule status --json
```

- If `installed` is false, say nothing about it and carry on.
- If `installed` is true and `pending` is not null, tell the user once, in one sentence: sessions were collected on `pending.date` (`pending.sessions` of them) and have not been analyzed or shared. Offer `analyze`. Do not repeat it later in the session, and do not start `analyze` or `share` without being asked.
- If `last_run.ok` is false, say the scheduled collect failed and show `last_run.error`.
- After the user has run `analyze` on that data, or says they do not want the reminder, run `schedule ack --json`.
- The weekly schedule only collects. Without automatic mode nothing is analyzed or published on a timer, and publishing needs the user to read the plaintext and say yes (`modes/share.md`).

## Routing

Read `modes/_shared.md` first, every time. Then route on `$mode`:

| Input | Mode file | Status |
| --- | --- | --- |
| (empty) | show this table | |
| `setup` | `modes/setup.md` | ready |
| `doctor` | `modes/doctor.md` | ready |
| `collect` | `modes/collect.md` | ready |
| `analyze` | `modes/analyze.md` | ready |
| `me` | `modes/me.md` | ready |
| `share` | `modes/share.md` | ready |
| `readers` | `modes/readers.md` | ready |
| `sync` | `modes/sync.md` | ready |
| `report` | `modes/report.md` | ready |
| `compare` | `modes/compare.md` | ready |
| `ask` | `modes/ask.md` | ready |
| `trends` | `modes/trends.md` | ready |
| `dashboard` | `modes/dashboard.md` | ready |
| `schedule` | `modes/schedule.md` | ready |
| `auto` | `modes/auto.md` | ready |
| `update` | `modes/update.md` | ready |

If the mode file does not exist, say that the mode is not built yet and point to `docs/PLAN.md`. Do not improvise the mode.
