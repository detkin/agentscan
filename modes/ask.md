# Mode: ask

For readers. Answers questions about how the team works with AI, from the decrypted cache, saved reports, durable facts and recorded trends. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

Every number in an answer comes from command output. Never count by reading cache or vault files.

## Before answering

- If the cache may be stale, or `query` says there is no cache, run `sync --json` (see `modes/sync.md`).
- Load context once per conversation: `memory list --json` and `trends list --json`. Facts are things the user or an earlier report established; let them correct your reading of the numbers.

## Commands

| Question is about | Command |
| --- | --- |
| Who is in the vault, who published | `query people [--team T]` |
| What windows and sources each person scanned | `query coverage [--since Nd \| --period YYYY-MM] [--person P] [--team T] [--source S]` |
| Volume and mix | `query usage --by week\|month\|person\|source\|work_type\|activity\|team` plus filters |
| What people actually did | `query episodes [filters] [--limit N] [--fields a,b,c]` |
| A person's period summary, habits, narrative | `query summaries [--period] [--person]` |
| Skills, MCP servers, agents and who uses them | `query augmentations [--period] [--team]` |
| Habits side by side with medians | `query habits [--period YYYY-MM]` |
| Earlier reports, and their authors' reading | `report list`, then `report show ID --json`: `report.sections` holds `comparison` (summary, highlights, per-person pattern, strengths, growth areas), `recommendations` (practice, who does it, who else could adopt it), `roles` (each person's role category) |
| Durable facts | `memory list [--subject-type org\|team\|person] [--subject S]` |
| Recorded trends | `trends list [--status S] [--min-confidence X]` |

Filters: `--since Nd` (episodes by start, coverage by end of window), `--period YYYY-MM`, `--person P` (folder name or email, repeatable), `--team T`, `--source S`, `--work-type LABEL`, `--activity A`. `--work-type` and `--activity` apply to `episodes` and `usage` only; `--source` also applies to `coverage`. `query people` takes `--person` and `--team`; a time filter does not change who is listed.

Useful details:

- `query usage` returns `totals` and `groups`, each with episodes, sessions, tool_calls, tokens, active_minutes and people. `--by team` counts a person on two teams in both.
- `query episodes` returns the most recent 200 by default, newest first, with `total` and `truncated`. Narrow with filters before raising `--limit`. `--fields objective,summary,started,person` keeps the output small.
- Every query returns `scope`: `published` (who the numbers cover), `unreadable`, `missing`, and `readers` (people in the readers list who publish nothing). `query people` gives each person's `state`: `published`, `unreadable`, `missing` or `reader`.

## Answer

- Lead with the answer, then the numbers behind it, each with its period and filter ("7 episodes in November across 3 people, from `query usage --period 2026-11`").
- Say what the numbers do not cover: anyone in `scope.unreadable` or `scope.missing`, sources without token data, a short window. `scope.readers` is not a gap: those people read and do not publish, so do not list them as missing or count them among the people expected to publish.
- Thin data: when an answer rests on a handful of episodes or one person, say so and do not generalize.
- Questions that compare people ("who uses it least", "who leans on sub-agents most") get the answer the report page would give: shares of counted work (`query usage --by person`), ordered by share, and a flag for anyone under 30% of the median session count. Say what was counted and over which window. Never invent a score, tier or level, and never judge quality from volume: a share says how much of the work was someone's, not how good it was.
- Episode objectives and summaries are manager-safe by design. Still, do not paste long lists of them; summarize.
- Sensitive work exists only as counts. Do not speculate about it.

## Strategy questions

"What should our AI strategy be?", "Where is the biggest impact we could make?", "What should we standardise?" are answered from evidence, in this order, before any opinion:

1. **The window.** `report inputs --since 90d --json` (or the window the user names): totals, usage by team and work type, adoption, habits with medians, coverage gaps. Say what it does not cover.
2. **What earlier reports concluded.** `report list --json`, then `report show ID --json` for the two most recent: their `comparison` and `recommendations`. Build on them; say when the numbers have moved since.
3. **Adoption gaps.** `query augmentations --json`: a skill, MCP server or agent used by some people and not by others doing the same kind of work (`query usage --by work_type --person P`) is the cheapest impact there is. Name who uses it and who does similar work without it.
4. **Habit gaps.** `query habits --json`: where most people sit far from the median on a habit `modes/references/patterns.md` ties to effective use (checking their own work, planning, sub-agents, keeping context clean).
5. **Where the time goes.** `query usage --by work_type` and `--by activity`: the work types with the most tool calls and active minutes are where a better practice pays most.
6. **Context.** `memory list --json` and `trends list --json`: facts and trends already agreed.

Then answer: three to five opportunities, ordered by likely impact, each with the evidence (numbers, window, command), who it applies to, and a first step someone can take this week. Say plainly where the data is thin (few people, a short window, a source that logs little). Offer to record what the user agrees with as facts (`memory add`) or a trend (`modes/trends.md`), so the next conversation starts from it.

For more than 15 people, never load episodes or full inputs wholesale. Aggregate first: `report inputs --summary` (one short line per person and the `teams` split), `query usage --by team`, `query augmentations`, `query habits`. Then drill into episodes with filters (`query episodes --person P --work-type W --fields objective,summary,started --limit 20`) only where an answer needs an example. When a question needs per-person detail across many teams ("who could teach the review skill on each team?"), split it by team: one sub-agent per team, if your tool has them, each running `report inputs --team T --json` and returning a short answer with its evidence; then combine their answers. The counting stays in the commands either way.

## Remember and forget

- When the user states something durable ("the platform team ships on Thursdays", "Ann moved to the web team in November") or corrects your reading, offer to remember it. On a yes:

```bash
python3 scripts/agentscan.py memory add --subject-type team --subject S --fact "TEXT" --source chat --json
```

  - `--subject-type` is `org`, `team` or `person`.
  - `--subject` is the team name, or the person's email or folder name; leave it out for `org`.
  - Write the fact as one plain sentence. No prompt text, no secrets, nothing sensitive about a person (health, money, job search, performance judgments). If unsure, do not store it.
  - `--source` says where it came from: `chat`, or `report ID`.
- When the user asks to forget something, find it with `memory list --json` and run `memory forget ID --json`. Confirm which fact it was. Forgetting marks the fact as deleted; earlier versions of the encrypted file remain in the repository history, readable only by readers. Say so if the user asks whether it is gone for good.
- Facts are encrypted to the vault's `all` key (and to the reader who wrote them, when that reader does not hold `all`). A reader with a team scope cannot open facts written by others; the command says so. Exit 2 means a key changed and the user has to confirm it: go to `modes/readers.md`.

## Do not

- Do not answer from memory of an earlier session when a command can produce the number now.
- Do not read files under `cache/reader/` or the vault directly.
- Do not store a fact the user did not agree to store.
