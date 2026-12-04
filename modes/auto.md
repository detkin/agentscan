# Mode: auto

For everyone. Turns automatic mode on or off, shows what it is doing, and explains a notice. Automatic mode is the "set it up once" path: after a yes here, sessions are collected, analyzed and (if the user chose that) shared without anyone running a command. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## What it is

One command does the work, `auto tick`. It is called by a lifecycle hook when a coding-agent session ends, and once an hour by a scheduled entry (the fallback, for tools without hooks and for a hook that did not fire). A tick does, in order:

| Step | Does | Runs when |
| --- | --- | --- |
| collect | Reads new sessions into the local layer, as the `collect` mode does | Always |
| analyze | Starts the user's coding agent in the background with a fixed prompt (`modes/auto-analyze.md`) to write episodes for new sessions | `analyze` is on, at least 3 sessions are waiting (or one is a day old), and none of them was active in the last 30 minutes |
| build | `episodes build`, `summary build` for the months touched, `share build` | An identity is set and something has been analyzed |
| publish | The same publish as `share publish`, with standing consent | `share` is on and the last automatic publish was at least `publish_every_hours` (24) ago |

Ticks are at least 60 minutes apart, and only one runs at a time.

## The safeguards

Say these to the user before turning sharing on, in these terms. They are never skipped, and no flag turns them off:

- **The privacy gate runs before every publish.** Any finding stops the publish.
- **A new reader does not stop anything, and is never silent.** The vault's owners can add a reader without asking; that reader can open what is already published. The user is told at their next session start: the session-start hook looks at the vault itself, at most once an hour.
- **A replaced key is checked.** A rotation signed by the previous key is accepted and the user is told who rotated. A key that is not signed, that changed without a new generation, or that was replaced with `readers recover` (a lost key, replaced without the old one) stops the publish until the user confirms.
- **Sensitive episodes never leave the machine.** Only their count does.
- **A stop is never silent.** It is recorded and shown as one line at the start of their next coding-agent session, and by `auto status`.

What changes with automatic sharing is who decides, not what is checked: nobody reads the plaintext before each publish. The agent that analyzes decides what is sensitive, with "when unsure, sensitive". The user is trusting that judgment.

## Turn it on

1. Preconditions: `config show --json` has an identity. For sharing, `vault status --json` succeeds and `pin` is `match` (otherwise the `readers` mode first).
2. Explain, in plain words, everything in "What to tell the user" below. Then ask which of the four they want:

   | Choice | Command |
   | --- | --- |
   | Full automatic: collect, analyze, share | `auto enable --share on --analyze on --json` |
   | Collect and analyze only; they still approve each publish in the `share` mode | `auto enable --share off --analyze on --json` |
   | Off, but tell me at session start when who can read my data changes | `auto enable --notices-only --json` |
   | Off, with no hooks at all | `auto disable --json` (or nothing, if nothing was ever installed) |

3. Show a dry run first: the same command with `--dry-run`. Present `changes` (each file that would change, with the exact entries) and, for the first two choices, `schedule.entry`. Nothing is written.
4. On a clear yes, run the command without `--dry-run`. `--share on` is the user's standing consent; never pass it on a vague answer, and never to "see what happens".
5. Confirm with `auto status --json`.
6. Read `fallback` in the result of the first two choices. `installed` is the normal case. `unavailable` means the hourly entry could not be installed; `fallback_reason` says why (no `crontab` command, or a platform without launchd or cron). The hooks were still installed, so automatic mode is on, but say each line of `warnings` to the user: sessions in tools without a hook are not collected until they run `auto run` or the `collect` mode, and nothing makes up for a hook that does not fire. Only when no hook could be installed either does the command exit 1 and turn nothing on.

### Notices only

`auto enable --notices-only` is not automatic mode. It installs one session-start entry per coding agent that can show a hook's line, and nothing else: no session-end entry, no hourly job. The entry runs `auto notice`, which looks at the vault at most once an hour (a few seconds at most, silent when offline) and prints one line when a reader was added or removed, a key was rotated, or a key needs the user's confirmation. Nothing is collected, analyzed or published. `auto status --json` shows `enabled` false and `notices_only` true. Run after automatic mode was on, it turns automatic mode off and keeps the session-start entry. It exits 1 when no entry could be installed; then say what the next paragraph says.

A user with no hooks at all hears about a change of readers at their next `share show`, their next publish, or the next time they run any agentscan mode (the router's Session start step runs `auto notice`). Say that, and do not promise "at your next session".

`--harness NAME` picks which coding agent does the background analysis (`claude`, `codex`, `gemini`, `copilot`, `qwen`, `opencode`). Without it the first one found on PATH is used. If `harness_used` is null, say that analysis will be skipped until one is installed; collecting still works.

### What to tell the user

- It collects after a session ends and once an hour. Raw sessions and prompt text stay on this machine.
- It analyzes new sessions by running their coding agent in the background. That uses their model quota or tokens without them watching. Name the agent (`harness_used`).
- With sharing on, it publishes on its own to the readers of the vault, after the same privacy gate. Name every reader in `readers`, by name and email.
- A reader added later can open what they already published; they are told at their next session start.
- Anything the gate stops will wait, and is shown to them at their next session. So will a replaced key that needs their confirmation (one not signed by the previous key, or one their machine cannot check).
- Sensitive sessions are held back by the agent's judgment, with "when unsure, sensitive". Nobody reviews each publish, so they are trusting that judgment.
- Teammates with access to the vault can see that they publish, and when.
- How to turn it off: `auto disable`. How to see what was sent: `share show`, `auto log`.
- For each entry in `changes` with a `note`, say the note. Codex in particular runs a new hook only after the user has trusted it with `/hooks` inside Codex.
- A change with `"action": "refused"` was not made (a config file that is not plain JSON, or a Codex `config.toml` that already defines hooks in a way that cannot be added to safely). Show the note: it has the exact text to add by hand. Do not edit the file yourself.

### When it refuses, and when the entries point at another copy

`auto enable` refuses when this copy of agentscan sits inside a coding agent's plugin cache: hooks record the absolute path of the script, and that folder is replaced on every plugin update. Show the message, which names the installer (`docs/install.md`), and stop. Do not look for a way around it.

A person who started from a clone and later ran the installer still has hooks that run the clone. `install status --json` lists every recorded path under `auto` and says so in `notes`. To move the entries to the copy in use now, keeping every choice as it is:

```bash
python3 scripts/agentscan.py auto repair --dry-run --json
python3 scripts/agentscan.py auto repair --json
```

It rewrites the entries that exist and adds none. Show `changes` the way `auto enable` does.

## Show what it is doing

```bash
python3 scripts/agentscan.py auto status --json
```

| Key | Means |
| --- | --- |
| `enabled`, `analyze`, `share`, `consented_at` | What the user turned on, and when |
| `notices_only` | Automatic mode is off and the session-start notice is installed |
| `fallback`, `fallback_reason`, `warnings` | `installed`, `unavailable` (with the reason) or `not-installed` (automatic mode is off). Read every line of `warnings` to the user |
| `harnesses` | One row per tool: `hooked`, `present` (a hook is possible and not installed), `present, no hook mechanism` (covered by the hourly entry only) or `absent` |
| `schedule` | Whether the hourly entry is installed, and how (`launchd` or `cron`) |
| `last_tick`, `last_collect`, `last_analysis`, `last_publish` | The last run of each step: `status` (`ok`, `skipped`, `failed`, `blocked`) and `reason` |
| `tick_running` | A tick is running right now. Do not start the `analyze` mode until it is false |
| `notices` | What needs the user. Empty when nothing does |
| `waiting_for` | The next thing it is waiting for, in one sentence |

`auto log --json` gives the last lines of the log. `auto log --publishes 5` also shows, for each of the last five automatic publishes, the episodes that were sent, in the same form as `share show`. Show that output to the user as it is; it is their own data.

## Explain a notice

`auto notice` prints at most one line. The hooks print it at session start; the router does too. Before it prints, and whether automatic mode is on or off, it looks at the vault for a change of who can read the user's files, at most once an hour. Each kind:

| `kind` | Means | What to do |
| --- | --- | --- |
| `enabled` | Shown once after turning it on | Nothing |
| `readers` | The keys the user's files are encrypted to changed and the user has to confirm (a new key that is not signed by the previous one or could not be checked, a key changed without a new generation, or a lost key was replaced with `readers recover`). Publishing is stopped. The line is repeated at every session start until they confirm | The `readers` mode, "Review a change that needs a confirmation". After `readers confirm` the next tick publishes to the new keys (after `readers recover`, everything the user published is encrypted again) |
| `readers-changed` | News, shown once: a reader was added or removed, or a key was rotated, with who did it and who holds the new key. Publishing carried on | Read the whole line to the user. If they do not recognize a reader or a rotation, they should raise it with the vault's owner and can stop sharing with `auto disable` meanwhile. `readers list` has the detail |
| `gate` | The privacy gate found something. Publishing is stopped. `detail.rules` has rule names and counts | The `share` mode, step 3: run `validate --json`, fix the analysis text, rebuild. The next tick publishes |
| `analysis` | The background analysis failed three times in a row | Show `last_analysis.reason`. Offer the `analyze` mode, which does the same work with the user present |
| `conflict`, `publish` | A publish could not be written (the vault kept changing, the remote was unreachable, no reader covers the user) | Show `last_publish.reason`. It is retried on the next tick |

A notice goes away when its cause does. Never clear one by turning the safeguard off, by running `readers confirm` without the user having seen the change, or by editing files under the data root.

`auto run --json` runs a tick now, ignoring the 60 minutes between ticks. Use it after fixing what a notice was about, not as a way to publish something the user has not agreed to: it publishes only when `share` is on.

## Turn it off

`auto disable --json` removes every hook it installed, the session-start one included, and the hourly entry, and withdraws the consent. Say what `note` says: nothing more is collected, analyzed or published automatically, and what was already published stays in the vault. Then say what `notices_note` says: without the session-start hook, a change of readers is seen at the next `share show`, publish or run of an agentscan mode. Offer `auto enable --notices-only --json` to keep the session-start notice with nothing else. If the user wants the weekly collect back, that is the `schedule` mode.

## Do not

- Do not run `auto enable --share on` without the user having heard who the readers are and said yes to publishing without review.
- Do not edit a coding agent's settings file, a crontab or a LaunchAgents folder by hand. The command writes its own entries, keeps a backup, and removes exactly what it wrote.
- Do not change `auto` in `config.json` by hand to turn sharing on.
- Do not read `auto.log` or the work order aloud beyond what the user asks for, and do not open thread files to "check" a run.
