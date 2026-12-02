# Mode: schedule

For everyone. Installs, shows or removes a weekly job that collects this machine's sessions into the local layer. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## The rule

State this to the user before installing anything, in these terms:

- **The schedule only collects.** It reads the session logs on this machine, redacts them and writes them under the data root, exactly as the `collect` mode does. Nothing leaves the laptop.
- **Analysis happens when the user next runs the `analyze` mode.** The scheduled job starts no agent and calls no model.
- **Publishing always needs their explicit yes.** The job cannot publish. Sharing still goes through `share`, where the user reads the plaintext and the list of readers first.

Never offer to schedule `analyze`, `share`, `sync` or `report`, and do not build a wrapper that does. If the user asks for hands-off publishing, explain that the tool does not do it and why.

## Show

```bash
python3 scripts/agentscan.py schedule status --json
```

| Key | Means |
| --- | --- |
| `supported`, `mechanism` | `launchd` on macOS, `cron` on Linux. Elsewhere `supported` is false. |
| `installed`, `schedule` | Whether a job exists, and its `weekday`, `hour` (local time), `days` and `command`. On macOS `schedule.loaded` says whether launchd has it loaded. |
| `last_run` | When the job last ran, whether it worked (`ok`), session counts, or `error`. |
| `pending` | Counts from the latest scheduled collect that the user has not dealt with yet, or null. |
| `log` | Where the job's output goes. |

## Install

1. Run `schedule status --json`. If one is installed, show it and ask whether to replace it.
2. Ask for the day and hour only if the user cares. Defaults: Monday 09:00 local time, looking back 8 days so consecutive weeks overlap by a day.
3. Run a dry run and show `entry` (the exact launchd plist or crontab line) and `target` (where it goes):

   ```bash
   python3 scripts/agentscan.py schedule install --weekday mon --hour 9 --days 8 --dry-run --json
   ```

4. On a yes, run the same command without `--dry-run`.
5. Confirm with `schedule status --json`.

What to tell the user:

- macOS: a file `~/Library/LaunchAgents/io.agentscan.collect.plist` is written and loaded with `launchctl bootstrap`. If the Mac is asleep at the scheduled time, launchd runs the job when it wakes.
- Linux: one line, ending in a marker comment, is added to their crontab. Every other line is left as it was. Cron skips a run when the machine is off at that time.
- The job uses the Python interpreter and the checkout path in use right now, and the current `AGENTSCAN_HOME` if one is set. If they move the checkout or change interpreters, install again.
- If the command fails with a `launchctl` or `crontab` message, show the message as is. Do not edit the crontab or the LaunchAgents folder by hand to work around it.
- On an unsupported platform the error names the command to give to the system's own scheduler. Offer nothing beyond that.

## Remove

`schedule remove --json`. `removed: false` means there was nothing to remove. Collected data, the log and any pending note stay.

## Pending data

The scheduled job runs `schedule run`, which collects and then writes `local/pending.json` with the date and the counts (sessions, prompts, per-source sessions; never prompt text).

- The router checks for it at the start of a session and mentions it once.
- When the user has run `analyze` on the new data, or does not want the reminder, run `schedule ack --json`. It deletes the note and nothing else.
- Do not treat pending data as permission to analyze or share. Offer; wait.

## Do not

- Do not run `schedule install` without showing the dry run first.
- Do not read `schedule.log` aloud beyond the last lines the user asks about, and do not open thread files to "check" a run.
- Do not schedule anything for another user or system-wide.
