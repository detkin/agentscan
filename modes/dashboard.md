# Mode: dashboard

For readers. Builds one static HTML file from the decrypted cache so the reader can browse coverage, usage, adoption, habits and episodes in a browser. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

The dashboard shows the same numbers `query` and `report inputs` give. It is a viewer, not an analysis: for findings and recommendations use `report`.

## 1. Sync

Run `sync --json` first (see `modes/sync.md`). `sync` rebuilds the cache from scratch, which also deletes a dashboard built earlier, so build after every sync.

## 2. Build

```bash
python3 scripts/agentscan.py dashboard build --json                       # everything published so far
python3 scripts/agentscan.py dashboard build --period 2026-11 --json      # one month
python3 scripts/agentscan.py dashboard build --since 30d --team platform --json
```

- `--since Nd` or `--period YYYY-MM` sets the window; not both. With neither, the window starts at the first month anyone published.
- `--team T` restricts every section to people on that team. People on other teams do not appear anywhere in the file.
- `--out PATH` writes somewhere other than the default, `cache/reader/dashboard.html` under the data root. A path inside this repository is refused.
- `--max-episodes N` caps the episode list (default 5000, newest first). Totals and breakdowns always count every episode.

From the output show: `path`, the `window`, how many people are `published`, `missing` and `unreadable` (and how many `readers` publish nothing), `episodes_total`, and the `warning`, word for word.

## 3. Sensitivity

Say this every time, not only on request:

- The file holds decrypted objectives, summaries and per-person numbers. It is as sensitive as the reader cache.
- It must not be committed, attached, uploaded, or sent to anyone who is not a reader of the vault. A team-scoped reader's dashboard holds only what that reader's key opens; it still must not go to the team.
- If `inside_reader_cache` is false, the user chose a path the tool does not clean up. Tell them to delete the file when they are done.

Do not open the file in a hosted preview, paste its contents into the conversation, or upload it anywhere. Give the user the path and let them open it in their own browser.

## What the page contains

| Section | From |
| --- | --- |
| Coverage | Who has published, who has not, whose records this key cannot open, months and last publish date. Plain status. A reader who publishes nothing is shown as "Reader" and is not counted among the people expected to publish. |
| Totals | Episodes, sessions, tool calls, active time, tokens, people. |
| Usage over time | Bars by week, with a measure selector and a table view. |
| Breakdowns | By source, work type, activity and team. |
| Augmentation adoption | Skills, MCP servers and agents: calls, sessions, how many people. |
| Habits | Per person for one month, with the median across people. |
| Episodes | Objective, summary, person, source, work type, activity, date and numbers, with text search and filters. |
| Data caveats | When the vault was synced, which sources have no token data, what is not counted. |

The page makes no network request. Styles, script and data are inside the file.

## How to talk about it

- People are listed alphabetically everywhere. There is no ranking, score or colour that grades a person, and none should be added in conversation: do not read the habits table aloud as who is ahead or behind.
- `missing` and `unreadable` are facts about the data. State them once. Do not suggest chasing anyone. A "Reader" row is not a gap at all: say nothing about it beyond the word.
- Token numbers exist for some sources only. A zero means not recorded.
- If the user wants a different view (another grouping, one person over time), use `query` (see `modes/ask.md`). Do not edit the HTML by hand, and do not count from cache files.

## Do not

- Do not write the dashboard into this repository, the vault, or a synced or shared folder.
- Do not build it on a schedule that also sends it somewhere.
- Do not strip the sensitivity notice from the page.
