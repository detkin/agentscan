# Mode: analyze

Turn the collected sessions into episodes, then into a per-month summary. You do the reading and the judging: where one piece of work ends and the next begins, what it was, whether it is private. Scripts do every count. Nothing leaves the laptop in this mode.

Run every command from `PROJECT_ROOT`. Read `modes/_shared.md` first.

## Before you start

- `python3 scripts/agentscan.py config show --json` must show an identity email. If it does not, offer the `setup` mode and stop: `episodes build` refuses to run without one.
- Threads must exist. If the `batches` step below reports 0 sessions, offer the `collect` mode and stop.
- If automatic mode is on (`python3 scripts/agentscan.py auto status --json` has `enabled` true), look at `tick_running`. While it is true a background tick may be writing the same analysis file: wait and ask again until it is false before you write anything. Two writers at once can cost one of them its work.
- Tell the user, in two sentences, that you will read their redacted prompts on this machine to describe the work, and that the result stays under the local data root until they choose to share. With automatic sharing on, say instead that the next tick publishes it.

## The files

| File | Who writes it | What it is |
| --- | --- | --- |
| `local/batches/NNN.json` | `batches` | Your input: sessions with numbered prompts |
| `local/analysis/episodes.jsonl` | you | One line per episode: your judgments, no numbers |
| `local/episodes.jsonl` | `episodes build` | The episodes with computed numbers |
| `local/analysis/narrative/{period}.json` | you | Workflows, habits and suggestions for one month |
| `local/summaries/{period}.json` | `summary build` | The month's summary, narrative merged in |

All paths are under the data root. The command outputs print the absolute paths (`batches_dir`, `analysis_file`, `episodes_file`, `summary_file`); use those, never a guessed path.

## Step 1: write the batches and find out what is left

```bash
python3 scripts/agentscan.py batches --since 30d --json
python3 scripts/agentscan.py episodes build --since 30d --json
```

Use the same window the user collected. The second command is how you resume: its `unanalyzed` list names every human session that has no episode lines yet (`thread`, `source`, `started`, `prompts`), and `partial` names sessions whose lines leave prompts uncovered. On a first run every session is in `unanalyzed`. If both lists are empty and `problems` is empty, skip to step 4.

## Step 2: read one batch at a time and write its episodes

Read `local/batches/001.json`, write its episode lines, then read `002.json`, and so on. Do not load several batches before writing: a long run that stops must be able to pick up from the file.

A batch is `{"batch": 1, "of": 3, "sessions": [...]}`. Each session has:

- `thread`: the session's hash. This is the value you write back.
- `source`, `project` (folder name only), `started`, `active_minutes`.
- `prompts`: each with `n` (its number in the whole session), `text` (redacted, clipped), and when they apply `gap_before` (`12m`, `3h`), `marker` (`clear`: the person reset the context) and `work` (what the agent did after the prompt, as `kind×count`, for example `bash:test×1 edit:code×3`).
- `window`: `2/3` means this entry is the second of three slices of one long session. `n` keeps counting across slices. Session-level extras (`subagents`, `skills`, `mcp_servers`, `signals`) appear on the first slice only.

Skip a session whose `thread` is not in `unanalyzed` or `partial`. For a session in `partial`, delete its existing lines from the analysis file and write the whole session again.

### Segment each session into episodes

An episode is one objective the person pursued: "Build the CSV export", "Find why deploys time out". It usually runs through several phases (code, test, review) that belong together.

- Lean toward fewer, larger episodes. Most sessions are one episode.
- Start a new episode only when the objective changes: a prompt that pivots to different work, a new ticket id, a long gap (`gap_before` of hours) followed by different work, or a `clear` marker followed by different work. A gap or a clear followed by the same work is the same episode.
- A prompt that is only a command (`/clear`, `/plan`, `/compact`) still has an `n` and must be covered. Put it with the work that follows it; when it is the session's last prompt, with the work before it.
- Episodes of a session are consecutive prompt ranges. Together they must cover every prompt, from 1 to the last `n`. They must not overlap.
- An episode open at the end of one window carries on into the next. Write a windowed session's lines only after you have read its last window. If its windows straddle two batch files, read the next batch before writing that session.

### Write one line per episode

Append to the analysis file (`analysis_file` in the `episodes build` output) after each batch. The file does not exist before your first line; its folder does, because `episodes build` in step 1 creates it. One compact JSON object per line:

```json
{"thread": "0f4e297332f5e613", "ordinal": 1, "first_prompt": 1, "last_prompt": 7, "objective": "Build a CSV export for a billing report", "summary": "Wrote a short spec, built the export with tests and opened a pull request.", "sensitivity": "ok", "work_type": "Feature work", "activity": "coding", "ticket": "BILL-412"}
```

| Key | Rule |
| --- | --- |
| `thread` | Copied from the batch. |
| `ordinal` | 1 for the session's first episode, then 2, 3, with no gap. |
| `first_prompt`, `last_prompt` | The `n` of the episode's first and last prompt, inclusive. |
| `objective` | Required. A short goal a manager could read. See the writing rules. |
| `summary` | One or two sentences: what was worked on and what the agent did. Same rules. |
| `sensitivity` | `ok` or `sensitive`. See below. |
| `work_type` | One of the labels you chose for this run. See below. |
| `activity` | One word from the fixed list below. |
| `ticket` | An issue id the prompts mention (`BILL-412`), else `""`. |

No other keys. Write no numbers beyond these: counts, minutes and tokens are computed by the script.

### Writing rules for `objective` and `summary`

These two fields are what a reader of the vault sees, so write them as if the person's manager will read them.

- Describe the work. Do not quote or closely paraphrase a prompt.
- No names of people, customers or companies. No file paths, URLs, hostnames, branch names or email addresses. No secrets, even redacted ones.
- Name the kind of thing, not the thing: "a billing report", "a deploy script", "an on-call runbook".
- Start the objective with a verb. Keep it under about ten words.
- The summary says what happened, in the past tense, without judging how well it went.

`modes/references/objectives.md` has worked examples of good and bad ones. Read it before your first batch.

### Deciding `sensitivity`

Mark an episode `sensitive` when it concerns personal matters, health, money, legal or family matters, a job search, a side project the person keeps private, or anything else they would not say to their manager. Sensitive episodes are never published and are described nowhere; they add to a count.

- When unsure, `sensitive`. A work episode wrongly marked sensitive costs one line of a report. The opposite mistake cannot be undone once shared.
- Work can be sensitive too. Anything about named or identifiable colleagues or candidates (hiring, pay, performance, a dispute) is `sensitive` unless the user says it is theirs to share with this vault's readers. Ask once when a session like that turns up; without an answer, `sensitive`.
- Split, do not taint: if a work session contains a personal detour, make the detour its own `sensitive` episode and keep the rest `ok`.
- A sensitive episode still needs an objective. Keep it generic ("Personal finance question"); it stays on this machine.

### Choosing `activity`

One of: `coding`, `debugging`, `review`, `testing`, `planning`, `research`, `writing`, `data`, `ops`, `config`, `other`.

What the agent did outranks what the prompt said. Read the `work` field first and the text second. Pick the activity that describes most of the episode's work:

| What the `work` shows | Activity |
| --- | --- |
| Mostly `edit:code` | `coding` |
| Code edits mixed with repeated `bash` or `bash:test` chasing a failure | `debugging` |
| Mostly `bash:test`, or writing and running tests | `testing` |
| Reading a diff or pull request and commenting, few edits | `review` |
| Only `read`, search or `mcp` lookups, no edits | `research` |
| Little or no tool work, a plan or design discussed; `plan` | `planning` |
| Mostly `edit:docs` | `writing` |
| Mostly `edit:data`, queries, notebooks, analysis of numbers | `data` |
| Deploys, infrastructure, CI, cluster or cloud commands | `ops` |
| Mostly `edit:config`, tool or environment setup | `config` |
| None of these | `other` |

When two rows fit equally (a single prompt with one edit and one test run, or a long run of change-a-setting-then-rerun), choose by what the episode was for: `coding` when the edit was the point and the test checked it, `testing` when the run was the point and the edit fed it, `debugging` when a failure was being chased. Do not use `other` for these.

A source that shows prompts but almost no `work` anywhere may not log its tool calls. For those sessions judge from the text, and expect `stats` to list the source under `thin_sources`.

### Choosing `work_type` labels

`work_type` says why the work was done; `activity` says what kind of doing it was. A bug fix (`work_type`) can be mostly `debugging` or mostly `coding`.

- **When the vault defines work types, use exactly those labels, plus "Other".** The `batches` output says so: `work_types` lists them and `work_types_from` is `vault`. Use each label character for character, put work that fits none under "Other", and add no label of your own. The rest of this list applies only when `work_types` is empty (`work_types_from` is `starter-list`). The vault's owner sets the list with `vault work-types --set "A,B,C"`; do not run that in this mode.
- Choose 5 to 8 labels for the whole run and reuse them exactly, character for character. The summary groups by label, so "Bug fixing" and "Bug fixes" become two rows. The label for sensitive episodes does not count toward the 8; it never leaves the machine.
- Use plain developer labels. Start from this list and use its wording exactly wherever it fits: "Feature work", "Bug fixing", "Incident response", "Refactoring", "Docs", "Tooling and automation", "Research and prototyping", "Reviews", "Infrastructure and operations", "Performance". Readers group the whole team by these labels, so a private variant of a listed label ("Infra", "Perf tuning", "Maintenance and performance") splits one row into several in every team report. Add a label of your own only for work none of these covers.
- The label says why the work was done, not what was produced. A spec written for a feature is "Feature work"; a ticket write-up for an incident is "Incident response"; "Docs" is for documentation that is the goal itself (a runbook, a handbook page).
- When resuming, read the labels already in the analysis file (the `work_type` values, nothing else) and keep using them.
- Sensitive episodes can share one label such as "Personal", whether or not the vault defines work types: the label of a sensitive episode never leaves the machine.

## Step 3: build, and fix what it reports

```bash
python3 scripts/agentscan.py episodes build --since 30d --json
```

- Exit code 0: `local/episodes.jsonl` was written. Check that `unanalyzed` and `partial` are empty. If not, go back to step 2 for those sessions.
- Exit code 1: nothing was written. `problems` lists every fault as `{line, thread, problem}`, where `line` is the line number in the analysis file. Fix each line in place and run the command again. The faults it catches: a thread hash that is not a collected human session, an automated session, a prompt range outside the session or overlapping another episode, ordinals that do not run 1, 2, 3, an empty objective or work type, a `sensitivity` or `activity` outside its list, a missing or unknown key, a line that is not JSON.

Running it again with nothing changed writes the same file.

## Step 4: write the narrative for each month

`periods` in the build output lists the months that have episodes. For each one:

```bash
python3 scripts/agentscan.py stats --period 2026-11 --json
```

Read the output (described in `modes/me.md`), then write `local/analysis/narrative/2026-11.json` in the same folder as the analysis file:

```json
{"workflows": [{"title": "Spec, build, test, pull request", "description": "Feature episodes start from a short written spec and end in a pull request.", "episodes": 2, "episode_ids": ["0f4e297332f5e613:1", "5b2c90d1aa3e4f07:2"]}],
 "patterns": [{"name": "Lets the agent check its own work", "evidence": "0.72 of prompts that edit files also run a test or build; 41 test runs."}],
 "try_next": [{"title": "Plan before larger features", "why": "Plan mode was used once across 9 feature episodes."}]}
```

- `workflows`: recurring ways of working that span several episodes, each with the number of `ok` episodes that follow it and their ids in `episode_ids` (`thread:ordinal`, as `detail.episodes[].id` in the `stats` output lists them; the count must equal the number of ids). The report page uses the ids for each workflow's numbers and session drill-down. Count them, from the episodes you wrote in step 2 and what you saw of each in the batches (`detail.episodes` in the `stats` output lists the same episodes with their numbers, but not the per-prompt work); do not estimate. A workflow seen once is not a workflow.
- `patterns`: habits the numbers clearly show. Each needs evidence quoted from the `stats` output: the number and what it counts. `modes/references/patterns.md` lists the habits to look for and the numbers that support each. Leave out a habit the data does not show.
- `try_next`: at most three suggestions. Each must be tied to a gap you observed in this month's numbers or episodes, and to work the person already does. No generic advice.
- The narrative is published with the summary. The writing rules above apply to every string: no prompt quotes, names, paths or project names. Use nothing from sensitive episodes.
- Describe, do not grade. No scores, no "should", no comparison with other people.
- Exactly these keys. Empty lists are valid when the month is too thin to say anything; with fewer than about ten sessions, say less.

## Step 5: build the summaries

```bash
python3 scripts/agentscan.py summary build --period 2026-11 --json
```

Once per month. Exit code 1 with a message about the narrative means the file is malformed (an unknown or missing key, an empty string, more than three suggestions): fix it and run again.

## Afterwards

Tell the user, from the command outputs only:

- how many sessions became how many episodes, and how many were marked sensitive (the count, never what they were);
- the months summarized, and any session still in `unanalyzed`;
- any source listed in `detail.thin_sources`, in plain words: that tool records little of what the agent did, so its numbers understate the work.

Then offer `me` for the private report, and after it `share`, which shows exactly what would be published and to whom before anything leaves the machine. Do not start either without being asked.

If `auto status --json` shows `enabled` true, say that new sessions are analyzed in the background from now on, and that this mode remains the way to do it with them present.

Last, clear the scheduled-collect reminder if there is one:

```bash
python3 scripts/agentscan.py schedule status --json
```

If `pending` is not null, the data it describes has now been analyzed. Run this once, after the summaries are built:

```bash
python3 scripts/agentscan.py schedule ack --json
```

If `pending` is null, there is nothing to clear. Do not run `ack` when the analysis stopped early or `episodes build` still reports problems.

## Rules

- Never copy prompt text into any file you write, into your reply, or into a commit.
- Never compute a total yourself. If you need a number, it is in a command output.
- Do not edit `local/episodes.jsonl` or a summary by hand. Change the analysis or narrative file and rebuild.
- Do not analyze automated sessions. The batches leave them out.
