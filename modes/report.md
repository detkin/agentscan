# Mode: report

For readers. Writes a period report across the people this reader can open, then stores it encrypted in the vault, with its HTML page (`templates/report.html`): the same layout as Pulse's AI Insights report, with charts, per-person cards, work cards that expand to their sessions, recommendations, and role and team filters. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

The script counts; this mode reads, describes and recommends. Every number in the report comes from command output. Never count by reading cache or vault files.

## 1. Sync and scope

- Run `sync --json` (see `modes/sync.md`). A report on a stale cache describes the wrong period.
- Ask for the window if the user did not give one: a month (`--period YYYY-MM`) or the last N days (`--since Nd`). Optionally one team (`--team T`) or named people (`--person P`, repeatable).
- Ask once whether there is a focus question ("how are we using sub-agents?", "what changed since the migration?"). It goes into `focus` and shapes the emphasis. With no focus, write the general report.
- Read context: `memory list --json` for durable facts and `trends list --json` for recorded trends. Use them to interpret numbers. Cite a fact or trend when it is used.

## 2. Gather

```bash
python3 scripts/agentscan.py report inputs --period 2026-11 --json      # or --since 30d, plus --team / --person
```

One JSON document holds everything:

| Key | Holds |
| --- | --- |
| `period` | `start`, `end`, the `months` in the window |
| `coverage` | `published`, `missing`, `unreadable`, `readers` (people in the readers list who publish nothing: they are here to read, and are never a gap); `people`: per person the periods published, sources and covered windows; `gaps`, each `{person, kind, detail}` with kind `missing`, `unreadable`, `months_not_published` (nothing published for the month and no scan window reaching into it), `no_coverage_in_window` or `coverage_ends_before_period_end` |
| `totals` | episodes, sessions, tool_calls, tokens, active_minutes, people |
| `usage` | `by_week`, `by_source`, `by_work_type`, `by_activity`, `by_team` (a person on two teams counts in both) |
| `people` | per person: `totals`, `work_types`, `activities`, `sources`, `top_augmentations`, `habits` and `narrative` per period, `recent_episodes` (objective and summary), `private` |
| `augmentations` | `people_total`, and `items`: per skill, MCP server or agent the calls, sessions, `people`, `people_list` |
| `habits` | per period: each person's habits, the `medians` across people, and how many people each median `counted` |
| `token_data` | per source whether token numbers exist |
| `private` | per person, counts of episodes held back as sensitive. Counts only |

`--recent N` changes how many recent episodes are listed per person (default 5). For a closer look at one thing, use `query` (see `modes/ask.md`); do not open files.

### More than 15 people: write per team

The full document is about 12 KB per person, too much to read at once for a large team. Start from the summary instead:

```bash
python3 scripts/agentscan.py report inputs --period 2026-11 --summary --json
```

It keeps `period`, `totals`, `usage`, `habits` and `token_data` as they are, and cuts the rest: `coverage` holds the four lists plus `gap_counts` and `people_with_gaps`; `augmentations` the 25 most widely used items (`items_total` says how many there are); `people` one short line each (`totals`, `work_types` and `sources` as episode counts, three `top_augmentations`); and `teams`, `[{team, people, published}]`, the split to write by.

Then, for each team in `teams` with someone published, hand one sub-agent (if your tool has them; otherwise do it yourself, one team at a time) this job:

- run `report inputs` with the same window plus `--team T --json`;
- write, for each person in that team's `people`, the per-person section (step 3, item 6) and that person's entries for `comparison` (strengths and ideas to improve, from their numbers against the team's);
- write the team's section for `team_sections`;
- return those as JSON, with every claim tied to a number or an episode id from its own inputs, and nothing about anyone outside the team.

A person on two teams is written once: give them to the first team that lists them and tell the other sub-agent to skip them. Write the org-wide sections (coverage, work, distribution, augmentations, habits, recommendations, caveats) yourself from the summary, then merge the sub-agents' JSON into one `report.json`. Never paste one team's full inputs into another team's sub-agent.

## 3. Write

Create a working folder under the data root, for example `~/.agentscan/local/reports/drafts/2026-11/`. Never write a draft inside this repository or the vault.

Write `report.md` from `templates/report.md`, keeping its section order:

1. **Coverage.** First, before any finding: who is included, who is `missing`, who is `unreadable`, and every entry in `coverage.gaps` in plain words. A reader of the report must know what the numbers do not cover before reading them. People in `coverage.readers` are readers who publish nothing: name them once as readers if it helps ("Rae reads this vault and does not publish"), never as missing, and leave them out of every "N of M people published" count.
2. **What the team worked on with AI.** From `usage.by_work_type`, `usage.by_week` and the episode objectives and summaries. Themes, not a list of episodes.
3. **How work is distributed.** Across work types, activities, sources and teams, from `usage`.
   Work-type labels are chosen by each person's own analysis, unless the vault sets a shared list (`vault work-types --json`); then everyone uses those labels and "Other". When `usage.by_work_type` has near-duplicate rows from different people ("Infrastructure", "Infra and ops"), say so next to the table and read them together; do not add the rows up yourself. If that keeps happening, suggest the vault's owner set the shared list with `vault work-types --set "A,B,C"`.
4. **Augmentations and their adoption.** From `augmentations`: "the review skill is used by 2 of 3 people". Counts by default.
5. **Habits that go with effective use.** From `habits` and the per-person `narrative`. Describe the habit, what it looks like in practice, and how many people show it. Use `modes/compare.md` for this section when the user wants depth.
6. **Per-person sections.** One per person in `people`, in the order given. What they worked on, how they work, what stands out as worth sharing. Description only.
7. **Recommendations.** Each one names the evidence (a number from the inputs, with its period) and a concrete next step someone can take this week.
8. **Data caveats.** Sources without token data (`token_data`), sources that log few tool calls, short windows, small counts, held-back episode counts.

Write `report.json` next to it:

```json
{"schema_version": 1, "title": "November 2026 team report", "focus": "",
 "period_start": "<period.start>", "period_end": "<period.end>",
 "people": ["<coverage.published>"],
 "coverage": {"published": [], "missing": [], "unreadable": [], "readers": []},
 "totals": {"<copied from inputs.totals>": 0},
 "sections": {"coverage": "...", "work": "...", "distribution": "...", "augmentations": "...",
              "habits": "...", "people": {"<person>": "..."}, "recommendations": [], "caveats": "..."}}
```

- Copy the four `coverage` lists and `totals` from the inputs unchanged (not `coverage.people` or `coverage.gaps`; `readers` may be left out, and reports saved before it existed do not have it). Leave out `id`, `generated_at` and `generated_by`; `report save` fills them. The id becomes `{period_end date}-{slug of title}`.
- No other top-level keys are accepted. `sections` is free-form, and the page reads these keys from it:

```json
{"comparison": {"summary": "One paragraph: how the group uses AI, from the numbers.",
                "highlights": ["One line each: a practice worth noticing."],
                "assessments": [{"name": "<person slug>", "pattern": "Two to four words naming how they work",
                                 "assessment": "Two or three sentences from their numbers and episodes.",
                                 "strengths": ["Short tag"], "growth_areas": ["One concrete idea to improve"]}],
                "problems": []},
 "recommendations": [{"title": "A practice worth spreading", "person": "<slug of who already does it>",
                      "what": "What they do", "how": "How they do it, from their episodes",
                      "examples": ["An episode objective"], "tools": [{"kind": "skill|mcp|agent", "name": "..."}],
                      "evidence": "The numbers, with the period", "adopters": [{"name": "<slug>",
                      "reason": "Why it fits their work", "first_steps": "What to try this week"}]}],
 "roles": {"<person slug>": "Engineering|Product|Design|Support|Customer Success|Sales|Marketing|Operations|Leadership|Other"},
 "work_type_descriptions": {"<work type label>": "One sentence on what the label covers"}}
```

- `roles` buckets each person's free-text role (`people[].role` in the inputs) into one of those categories; the page filters by them. Every count on the page (totals, shares, workflows, work types, augmentations, coverage) is computed by `report save` from the reader cache over the report's people and window, so nothing numeric goes into these sections except the `evidence` sentences, which quote input numbers.
- Workflows on the page come from each person's narratives (their `episode_ids` give the drill-down), not from the report.

## Rules for the text

- The page compares people the way Pulse does: each person's share of the work, people ordered by it, a "well below team average" flag (fewer than 30% of the median session count, counted by the page), and the strengths and growth areas you write. Ground every assessment, strength and growth area in the inputs: name the habit or number it comes from.
- No invented scores, tiers, levels or leaderboards, and no "most productive" or "lagging": shares describe how much of the work was someone's, not how good it was.
- In `report.md`, people appear in the order the script gives (alphabetical by folder name).
- Sources log different amounts. A person with few tool calls on a source that does not log them is not a person who did less. Say so where it matters.
- Tokens are input plus output tokens; cache reads and cache writes are not counted. Sum or compare them only across sources where `has_token_data` is true, and say which sources those are.
- Sensitive work appears only as the count in `private`, and only where it explains coverage. Never guess what it was.
- Thin data: with fewer than a handful of episodes for a person or a period, say that the picture is partial instead of drawing a conclusion.
- Never include prompt text, file paths, secrets or email addresses.

## 4. Optional team version

If the user wants a version the whole team can read, write `team.md` in the same folder: the same report with every per-person section removed and no names anywhere. Counts only ("5 of 6 people"). It is stored unencrypted, so anyone who can clone the vault can read it. `report save --team-md` refuses the file (exit 2) if it contains a roster name, part of a name, an email or a person's folder name, and prints the lines. Fix the lines; do not work around the check.

`report save --team-md` is also blocked (exit 2) when fewer than four people published data in the report's period (`coverage.published` in `report.json`). With so few, counts point at individuals even without a name. Tell the user why, and offer to save the report without the team version. `--allow-small-team` overrides the block; pass it only when the user says the people concerned accept being recognizable, and say that the override is recorded in the vault's audit log.

The check finds names, not people who can be recognized without one. Before saving `team.md`, also remove:

- any breakdown by team, source or work type where a row covers fewer than three people (`people` in the `usage` rows): on a small roster "the web team" or "the one person using datadog" is a person;
- "1 of N" statements when N is under four, for the same reason. Say "in use" or "not yet widely used" instead;
- recommendations that name who should do something.

People who are not readers get it with `sync --json` and then `report show ID --json`: `report list --json` names the report under `team_md_only`, and `report show` returns `team_markdown` with `report` null.

## 5. Review and save

- Show the user `report.md` (and `team.md` if written) and wait for a yes. Say who will be able to open it: readers with scope `all`, plus this reader.
- Run:

```bash
python3 scripts/agentscan.py report save --dir DIR --json            # add --team-md to store DIR/team.md in clear
```

- Exit 2 is a block: `report.json` failed its schema, `team.md` names someone, too few people published for a team version, or a key the report would be encrypted to changed and the user has to confirm it. For that case go to `modes/readers.md`, "Review a change that needs a confirmation". Do not retry around a block.
- `report save` renders the page from the reader cache, so run it after `sync`. It stores `report.html` encrypted beside `report.json` and `report.md`.
- On success show `id` and `written`. Run `sync --json`, then `report list --json` to confirm the report is there. `report show ID --json` returns the markdown.
- Run `report html --json` and give the user the `index` path: a paginated list of every report in the cache, each opening its page. Reports saved before pages existed are rendered from the cache. The pages hold decrypted data: they stay on this machine.
- Offer to record durable facts the user stated along the way (`memory add`, see `modes/ask.md`) and to check trends (`modes/trends.md`).

## Do not

- Do not write a report without the coverage section, or bury a gap below the findings.
- Do not compute a total, an average or a share by reading files. If a number is not in `report inputs` or `query`, say it is not available.
- Do not write to `reports/` in the vault by hand or with git.
- Do not send the report anywhere. Storing it in the vault is the only delivery this mode does.
