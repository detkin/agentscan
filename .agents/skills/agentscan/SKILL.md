---
name: agentscan
description: >-
  Analyze how you or your team work with AI coding agents. Use when the user
  asks how they use AI, wants a report on their coding-agent sessions, wants to
  share a summary with their team, or wants a team report from an agentscan
  vault.
arguments: mode
user-invocable: true
argument-hint: "[setup | collect | analyze | share | me | readers | sync | report | compare | ask | trends | doctor | update]"
license: Apache-2.0
---

# agentscan router

## Project root

Before reading any repo-relative path, find `PROJECT_ROOT`: start at this file's directory and walk upward to the nearest directory containing both `AGENTS.md` and `modes/`. Resolve every path against it, never against the current working directory.

## Routing

Read `modes/_shared.md` first, every time. Then route on `$mode`:

| Input | Mode file | Status |
| --- | --- | --- |
| (empty) | show this table | |
| `setup` | `modes/setup.md` | planned, phase 1 |
| `doctor` | `modes/doctor.md` | planned, phase 1 |
| `collect` | `modes/collect.md` | planned, phase 2 |
| `analyze` | `modes/analyze.md` | planned, phase 3 |
| `me` | `modes/me.md` | planned, phase 3 |
| `share` | `modes/share.md` | planned, phase 4 |
| `readers` | `modes/readers.md` | planned, phase 5 |
| `sync` | `modes/sync.md` | planned, phase 5 |
| `report` | `modes/report.md` | planned, phase 5 |
| `compare` | `modes/compare.md` | planned, phase 5 |
| `ask` | `modes/ask.md` | planned, phase 5 |
| `trends` | `modes/trends.md` | planned, phase 5 |
| `update` | `modes/update.md` | planned, phase 6 |

If the mode file does not exist, say that the mode is not built yet and point to `docs/PLAN.md`. Do not improvise the mode.
