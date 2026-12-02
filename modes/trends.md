# Mode: trends

For readers. Compares the latest period with earlier ones and records what changed, at the confidence the evidence supports. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

Every number comes from command output. Never count by reading cache or vault files.

## 1. Sync and list what exists

- Run `sync --json` if the cache may be stale.
- Run `trends list --json` first, every time. Read the titles, categories and periods so you do not record the same trend twice. If a new observation continues an existing trend, tell the user instead of adding a near-duplicate.
- Run `query people --json` and note `periods` per person. A trend needs at least two periods with data from mostly the same people.

## 2. Gather

```bash
python3 scripts/agentscan.py query usage --by month --json
python3 scripts/agentscan.py query usage --by week --since 90d --json
python3 scripts/agentscan.py query usage --by month --team T --json          # when one team is the subject
python3 scripts/agentscan.py query habits --period 2026-11 --json            # latest period
python3 scripts/agentscan.py query habits --period 2026-10 --json            # each earlier period
python3 scripts/agentscan.py query augmentations --period 2026-11 --json     # and each earlier period
python3 scripts/agentscan.py query coverage --json
```

Add `--source`, `--work-type` or `--activity` to `query usage` to look at one slice.

## 3. Decide what is a trend

Compare the latest period with the previous ones. Candidates:

- usage: episodes, sessions, tool calls or active minutes per week or month; the mix across work types, activities or sources;
- habits: a median that moved (`medians`, with `counted` people behind it);
- adoption: an augmentation whose `people` count rose or fell out of `people_total`.

Before believing a change, rule out the data:

- Coverage. If a person is in one period and not the other (`query people`, `scope`, `query coverage`), a change in totals may only be a change in who is counted. Compare like with like (`--person`, `--team`) or lower the confidence.
- Partial periods. The current month is incomplete; compare weeks instead, or say so.
- Sources. Tokens are comparable only across sources that log them. A new source can shift tool-call counts without any change in behavior.
- Size. A change carried by one person or a few episodes is an observation about that work, not a team trend.

Trends are about the team, a team, or the org. Do not record a trend about one named person, and never one that compares people.

## 4. Confidence

Set `--confidence` from the evidence, not from how interesting the change is:

| Confidence | Evidence |
| --- | --- |
| 0.8 and up | Three or more months moving the same way, same people covered, several people contributing |
| 0.5 to 0.8 | Two full periods, same people covered, a clear difference |
| 0.3 to 0.5 | Two periods with a coverage difference, a partial period, or few people |
| below 0.3 | Do not record. Mention it to the user as something to watch |

A period here is a month. Weeks inside a single month, however many, are at most 0.3 to 0.5. With one full month of data, or with two or three people, the usual result of this mode is "nothing to record yet": say which months exist and why that is not enough.

## 5. Record

Show the user each trend you propose (title, one-sentence description, the numbers, the confidence and why) and record on a yes:

```bash
python3 scripts/agentscan.py trends add --title "Test runs per person rose" \
  --description "Median test runs per person went from 1 to 2 between October and November; same three people covered." \
  --category habits --confidence 0.6 --period-start 2026-10-01 --period-end 2026-11-30 \
  --data '{"median_test_runs": {"2026-10": 1, "2026-11": 2}, "people_counted": 3}' --json
```

- `--category`: `usage`, `habits`, `adoption` or `mix`. Keep to these so `trends list` stays readable.
- `--data` holds the supporting numbers exactly as the commands returned them: counts and medians, keyed by period. No names of people, no episode text.
- New trends start as `detected`.

## 6. Status

- After the user has told the team about a trend: `trends set-status ID notified --json`.
- A trend that no longer holds, or that the user says was noise: `trends set-status ID dismissed --json`. Dismiss only on the user's say-so; show the trend and the current numbers first.
- `trends list --status detected --min-confidence 0.5 --json` is the short list worth raising.

Trends are encrypted to the vault's `all` key (and to the reader who wrote them, when that reader does not hold `all`). Exit 2 means a key changed and the user has to confirm it: go to `modes/readers.md`.

## Do not

- Do not record a trend the numbers do not support, or raise the confidence to make it worth recording.
- Do not record a trend about a named person, and no trend may rank or compare people.
- Do not compute a number by reading files.
