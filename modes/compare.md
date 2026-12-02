# Mode: compare

For readers. Finds habits and augmentations that people with strong verified-work habits share and that others have not adopted yet, so the practice can spread. It never ranks people. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

The output is either a section for a report (`modes/report.md`, section 5) or an answer straight to the user. Ask which if it is unclear.

## 1. Gather

Run `sync --json` first if the cache may be stale. Then, for the period the user cares about (default: the latest month with summaries):

```bash
python3 scripts/agentscan.py query habits --period 2026-11 --json
python3 scripts/agentscan.py query augmentations --period 2026-11 --json
python3 scripts/agentscan.py query summaries --period 2026-11 --json
python3 scripts/agentscan.py query usage --period 2026-11 --by person --json
```

- `query habits` gives each person's habits side by side, `medians`, and `counted` (how many people each median is based on).
- `query augmentations` gives, per skill, MCP server and agent, `people` and `people_list` out of `people_total`.
- `query summaries` carries each person's `narrative` (workflows and patterns written by their own analysis).
- Add `--team T` to stay inside one team. `scope.unreadable` and `scope.missing` list who is not in the numbers.

Do not count anything by reading files. If a number is not in these outputs, it is not available.

## 2. Find the reference group

"Strong verified-work habits" means the evidence that edits get checked: `verified_edit_share` at or above the median, supported by `test_runs`, `build_runs`, `commits` and `prs`. Use the group only as a lens for finding practices. It is never named, listed or presented as a result.

- A person whose `verified_edit_share` is null has no edit prompts in the period. Leave them out of this lens; do not treat null as low.
- A source that does not log tool calls makes test and build counts look low. Check `query usage --by source` and say so instead of drawing a conclusion.
- With fewer than four people with a summary, say that the group is too small for "shared by" to mean much, and describe practices individually instead.

## 3. Look for what they share

Within the reference group, look for things most of them do and most others do not:

- habits: plan mode, todo lists, sub-agent launches, tool calls per prompt, parallel sessions, compactions and clears;
- augmentations: a skill, MCP server or agent most of them use;
- workflows and patterns named in their narratives.

Keep a candidate only when the numbers support it in both directions (most of the group, few of the rest) and it is something a person could adopt.

## 4. Phrase each finding

Use this shape, with counts by default:

> **N of M people do X.** What it looks like: one or two sentences from episode summaries or narratives, with no prompt text. Why it may matter: the observed association, stated as an association. Who could show it: only if the user asked for names.

- Default to counts. Ask "do you want names of people who could demonstrate this?" before giving any. When names are wanted, give them as people who could show the practice, in alphabetical order, never as a contrast with people who do not do it.
- Never list who has not adopted something. "3 of 5 do not use it yet" is the limit.
- Correlation is not cause. Say "people who run tests after edits also tend to use plan mode", not "plan mode makes people verify".
- Three to five findings. Fewer if the data is thin; say so.

## 5. Deliver

- For a report: put the findings under "Habits that go with effective use". The `team.md` version uses counts only.
- For the user directly: the findings, the period, who was not covered (`scope`), and one suggested next step per finding (a demo, a shared skill, a default to change).
- Offer to record a confirmed, durable observation with `memory add` (see `modes/ask.md`).

## Do not

- No rankings, scores, tiers or leaderboards. No "top", "best", "weakest", "behind".
- No comparison of one named person against another.
- No inference about a person from sensitive counts or from what they have not published.
