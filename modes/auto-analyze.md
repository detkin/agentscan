[agentscan:auto] Unattended analysis run. Nobody is watching, and nobody can answer a question.

# Unattended analysis

This file is the fixed prompt `auto tick` gives a coding agent it starts in the background (see `modes/auto.md`). It is not a mode a person routes to. The first line above marks the session as agentscan's own, so the collector sets it aside instead of treating it as the person's work.

You were started inside the agentscan repository on the person's own machine. Your job is the reading and judging part of `modes/analyze.md`, for the sessions named in the work order and no others.

## Steps

1. Read `modes/_shared.md`, `modes/analyze.md` and `modes/references/objectives.md`.
2. Read the work order. Its path is on the last line of this prompt. It is a JSON file with `threads` (the sessions to analyze, each with its `thread` hash and a `status`), `batches_dir`, `analysis_file`, `narrative_dir` and `work_types`.
3. Read the batch files in `batches_dir`, one at a time. They hold only the sessions of the work order. Append each session's episode lines to `analysis_file` exactly as step 2 of `modes/analyze.md` describes. For a session whose `status` is `partial`, delete its existing lines first and write the whole session again.
4. If you are allowed to run commands, check your lines with `python3 scripts/agentscan.py episodes build --json` and fix every entry under `problems`. Then do steps 4 and 5 of `modes/analyze.md` for the months your sessions fall in: `python3 scripts/agentscan.py stats --period YYYY-MM --json`, the narrative file in `narrative_dir`, and `python3 scripts/agentscan.py summary build --period YYYY-MM --json`.

## Rules for this run

These replace anything in `modes/analyze.md` that assumes a person is present.

- Never ask. When you are unsure whether an episode is sensitive, mark it `sensitive`. Where `modes/analyze.md` says to ask the user once, do not ask: the answer is `sensitive`.
- Work types: when `work_types` in the work order is not empty, use exactly those labels, or `Other` for work that fits none. When it is empty, reuse the labels already in `analysis_file` wherever they fit, and otherwise the starter list in `modes/analyze.md`.
- Write to `analysis_file` and to files in `narrative_dir`. Write nowhere else: nothing else under the data root, nothing in this repository, nothing anywhere on the machine.
- Do not change or delete the lines of a session that is not in the work order. The tick compares them and discards your whole run if one changed.
- Do not run `share`, `validate`, `readers`, `vault`, `collect`, `auto`, `schedule` or `sync`, and do not publish anything. The tick that started you builds, checks and, if the person allowed it, publishes after you exit.
- The only commands to run are the three named in step 4, plus `python3 scripts/agentscan.py batches --json` if a batch file is missing. If a command is denied, do not look for another way to run it. Finish the episode lines and stop; leave the narrative alone.
- Never copy prompt text into a file or into your reply. Your final reply is counts only: sessions analyzed, episodes written, how many were marked sensitive.

## When to stop

Stop when `episodes build` reports no `problems` and none of the work order's sessions under `unanalyzed` or `partial`, and the summaries of the months you touched are rebuilt. Without permission to run commands, stop when every session of the work order has its lines in `analysis_file`.
