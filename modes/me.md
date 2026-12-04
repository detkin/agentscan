# Mode: me

Write the person's private report for one month. It is for them alone: it stays in `local/reports/` and is never published. Run from `PROJECT_ROOT`. Read `modes/_shared.md` first.

## Before you start

- `analyze` must have run for the period. If `stats` below exits 1 saying there are no episodes, offer `analyze` and stop.
- Ask which month if the user did not say. Default to the most recent month that has a summary.

## Run

```bash
python3 scripts/agentscan.py summary build --period 2026-11 --json
python3 scripts/agentscan.py stats --period 2026-11 --json
```

The first refreshes `local/summaries/2026-11.json`. The second prints everything the report needs. Do not open thread files, batches or the episode files for this mode: every number and every description you may use is in the `stats` output.

## What `stats --json` holds

`summary` is the month's Summary record (the same document `summary build` writes):

| Key | Use |
| --- | --- |
| `totals` | sessions, episodes, prompts, tool_calls, tokens (input plus output; cache reads and writes are not counted), active_minutes, active_days, projects |
| `sources` | per tool: sessions, episodes, tool_calls, tokens, `has_token_data` |
| `work_types`, `task_types` | episodes, tool calls and active minutes per type of work and per activity |
| `work_mix` | tool calls per kind of work (`edit:code`, `bash:test`, `read`, ...) |
| `augmentations` | skills, MCP servers and sub-agent types used: calls and sessions |
| `habits` | the habit numbers; see `modes/references/patterns.md` |
| `private` | counts for sensitive episodes |
| `narrative` | workflows, patterns and suggestions written by `analyze` |

`detail` is local-only and never shared:

| Key | Use |
| --- | --- |
| `episodes` | every `ok` episode: objective, summary, work_type, activity, project, ticket, started, prompts, tool_calls, active_minutes |
| `projects` | per project folder: sessions, episodes, prompts, tool_calls, active_minutes |
| `days` | per date: sessions and prompts |
| `tools` | the most used tools by call count |
| `slash_commands` | slash commands and how often |
| `sensitive_episodes` | a count |
| `unanalyzed`, `partial` | sessions `analyze` has not covered, or not fully |
| `thin_sources` | tools whose stores record prompts but almost no tool calls |
| `automated_sessions` | scripted runs set aside |
| `installed` | names of installed skills, commands, agents and MCP servers |
| `coverage` | the window collected and the tools found |

Every number outside `private` and `sensitive_episodes` counts `ok` episodes only.

## Write the report

Write `local/reports/{period}.md` under the data root (the folder that holds `summaries/`; `summary_file` in the first command's output shows where that is). Overwrite an earlier report for the same period. Use this template exactly, filling the angle brackets and dropping a table row only when its number is zero.

```markdown
# How I work with AI: <period, e.g. November 2026>

<Two or three sentences: how much, on what, and the one or two habits that stand out most.>

## At a glance

| | |
| --- | --- |
| Sessions | <totals.sessions> across <totals.active_days> days, about <totals.active_minutes, in hours or minutes> active |
| Episodes | <totals.episodes> |
| Prompts | <totals.prompts>, about <habits.tool_calls_per_prompt> tool calls each |
| Tools | <sources: name and sessions, most used first> |
| Projects | <totals.projects> |
| Tokens | <totals.tokens>, recorded for <sources where has_token_data is true> only |
| Scripted runs set aside | <detail.automated_sessions> |

## What I worked on

| Work stream | What it covers | Episodes | Days |
| --- | --- | --- | --- |
| <stream> | <one line> | <n> | <n> |

## Types of work

| Type | Episodes | Tool calls | Active time |
| --- | --- | --- | --- |
| <work_types[].label> | <episodes> | <tool_calls> | <active_minutes> |

## How I work

### <habit name>

**What:** <one or two sentences on the practice.>
**How:** <the mechanics the data shows: which skills, commands, MCP servers or agent types, on which kind of work.>
**Evidence:** <the numbers, each with what it counts.>

## Worth trying

1. **<title>.** <why, tied to work I already do and to a number or a gap in this report.>

## What this report could not see

- <one bullet per limit>

## Private

<detail.sensitive_episodes> episode(s) were marked sensitive. They are counted here and described nowhere, and they are never shared.
```

How to fill each section:

- **What I worked on.** Group `detail.episodes` into 4 to 8 work streams: what was being worked on (a product, an initiative, an area of a codebase), never how. Use objective, project, ticket prefix and summary. "Billing API" is a stream; "Build and test cycle" is not. Episodes and Days are counted from the episodes you put in the stream (days = distinct `started` dates). This is the one count you make yourself; every episode goes in exactly one stream, so the Episodes column must add up to `totals.episodes`. With fewer than four natural streams, use fewer.
- **Types of work.** Straight from `summary.work_types`, in the order given.
- **How I work.** One subsection per habit the data clearly shows, most evident first. Start from `summary.narrative.patterns` and `workflows`, check each against the numbers using `modes/references/patterns.md`, and add detail the private data allows (tool names, slash commands, project names). Skip a habit when the numbers are thin. With fewer than about ten sessions, write one short paragraph instead and say the window is short.
- **Worth trying.** At most three, from `summary.narrative.try_next`, reworded for the person and tied to their own work. If the narrative has none, write none and remove the numbered list, leaving "Nothing stands out this month."
- **What this report could not see.** Always include: tools the collector cannot read (see "What is not read" in `modes/collect.md`); each source in `detail.thin_sources`, saying its store records little of what the agent did, so its numbers understate the work; sources where `has_token_data` is false ("tokens not recorded", never "none used"); sessions in `detail.unanalyzed` or `detail.partial` (a count); the collected window from `detail.coverage` when it does not span the whole month.
- **Private.** The count only. When it is zero, keep the heading and write "No episodes were marked sensitive."

## Rules

- Describe, do not grade. No scores, no "good" or "poor", no "behind", no comparison with other people or with a notional average.
- Every number comes from the `stats` output, apart from the work-stream counts described above. Do not estimate, and do not do arithmetic beyond turning minutes into hours.
- Never describe, hint at or categorize a sensitive episode. Not its topic, not its project, not its date.
- No prompt text. You have not read any in this mode, and the report must not contain any.
- This report may name projects and tools because it is private. Say so if the user asks to send it to someone, and offer `share` instead once that mode is ready.

## The HTML page

After the markdown report, render the same window as a page:

```bash
python3 scripts/agentscan.py report me --period 2026-11 --json      # or --since 90d
```

It uses the team report's layout (`templates/report.html`) for one person: totals, the work breakdown chart, workflows and work types that expand to their sessions, the month's suggestions as recommendations, and the skills, MCP servers, sources and coverage behind them. Every number on it is counted from the local episodes, summaries and coverage. It is written to `local/reports/html/`, with an `index.html` listing every private page; nothing on it is published. Give the user `path` and `index`.

## Afterwards

Give the user the path of the report and of the page, and a three-line summary of the report. Do not paste the whole report into the conversation unless they ask.
