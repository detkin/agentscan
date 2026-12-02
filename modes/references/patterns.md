# Habits to look for

The habits that most often separate people who get a lot from coding agents from people who get a little. Treat each as a question to put to this person's numbers, not a checklist to score. A habit counts only when the data shows it happening often enough to matter.

The analyze mode uses this file to write `patterns` and `try_next` in the Narrative. The `me` mode uses it to write "How I work". Every key below is in the output of `python3 scripts/agentscan.py stats --period YYYY-MM --json`; `summary.` and `detail.` say which half.

| Habit | Numbers that support it | What it looks like in the episodes |
| --- | --- | --- |
| **Plans before building** | `summary.habits.plan_mode_uses`, `todo_uses`; `summary.work_mix` `plan` and `edit:docs`; `planning` in `summary.task_types` | Planning or spec-writing episodes ahead of coding ones in the same project |
| **Lets the agent check its own work** | `summary.habits.verified_edit_share`, `test_runs`, `build_runs` | Edits and a test or build run in the same prompt, without a separate request |
| **Runs work in parallel** | `summary.habits.peak_parallel_sessions`, `subagent_launches`; `agent` rows in `summary.augmentations` | Sessions open at once on different objectives; sub-agents sent to explore or review |
| **Hands over large pieces** | `summary.habits.tool_calls_per_prompt`; `detail.episodes[].tool_calls` against `prompts` | Few prompts, long stretches of tool work, few corrections |
| **Encodes repeat work** | `skill` rows in `summary.augmentations`; `detail.slash_commands`; `detail.installed` | The same kind of task done through a skill or command each time |
| **Connects the agent to real systems** | `mcp` rows in `summary.augmentations`; `mcp` in `summary.work_mix` | Tickets, logs, dashboards or docs reached through MCP instead of pasted in |
| **Keeps context clean** | `summary.habits.clears`, `compactions`, `interrupts` | A fresh start when the objective changes; few very long sessions full of corrections |
| **Takes work to a pull request** | `summary.habits.commits`, `prs` | Episodes that end in a commit or a pull request the agent opened |
| **Uses the agent beyond code** | `summary.task_types`; `edit:docs`, `edit:config`, `edit:data`, `read` in `summary.work_mix` | Writing, research, ops and review episodes alongside coding |
| **Automates the routine** | `detail.automated_sessions` | Scripted or scheduled runs, which are counted and left out of the analysis |

## Writing a pattern (Narrative)

```json
{"name": "Lets the agent check its own work", "evidence": "0.72 of prompts that edit files also ran a test or build; 41 test runs across 18 sessions."}
```

- `name`: the habit, worded as in the table or close to it.
- `evidence`: the numbers that make the case, each with what it counts. Copy them from the output; do not round differently or derive new ones.
- The Narrative is shared. No project names, tool-internal names, paths or people in it, and nothing from sensitive episodes. Names of public tools, skills and MCP servers already listed in `summary.augmentations` are fine.

## Writing a habit (private report)

Three parts, as in the report template: **What** (the practice), **How** (the mechanics the data shows: which skills, commands, servers or agent types, on which kind of work), **Evidence** (the counts). The private report may name projects and tools.

## Writing a suggestion

For habits that are absent or rare, do not list shortcomings. Pick at most three, each tied to work this person already does and to a number:

- Weak: "Use plan mode more."
- Better: "Plan before the larger features. Plan mode was used once across 9 feature episodes, and three of those ran past 40 prompts."

`detail.installed` helps here: a skill or MCP server that is installed and never appears in `summary.augmentations` is a concrete thing to try.

## Reading the numbers carefully

- **A low count can mean a blind spot.** Work done in a tool the collector cannot read does not appear. Check `detail.coverage.sources` and `detail.thin_sources` before reading a low number as absence, and say which it is.
- **Thin sources understate.** A source in `detail.thin_sources` logs prompts and few tool calls. Its `tool_calls`, `work_mix` and every habit number are floors, not measurements.
- **`verified_edit_share` is null** when no prompt in the month had an edit. Say "not measurable", not zero.
- **`peak_parallel_sessions`** counts sessions whose start and end overlap. A session left open overnight inflates it. Call it a habit only when `detail.days` shows several sessions on the same days as well.
- **Test and build detection** matches common commands. A team-specific test command is not caught. If `test_runs` looks low for someone whose episodes are full of testing, say the command may not be recognized.
- **Tokens** are input plus output tokens; cache reads and cache writes are left out so tools can be compared. They are recorded for some tools only. `sources[].has_token_data` false means not recorded.
- **Thread-level names.** Skill, MCP server and sub-agent names are known per session, not per prompt. In a session with several episodes each episode that made that kind of call lists all of the session's names.
- **`interrupts`** cannot be placed on a prompt. They are counted on the first episode of their session.
- **Small samples mislead.** Under about ten sessions, describe what you see and say the window is short.
