# Automatic mode

Set agentscan up once and let it keep your data current: what runs, when, what it costs, what stops it, and how to turn it off.

Running `collect`, `analyze` and `share` again every week gets old. Automatic mode does it for you after your coding-agent sessions end. `/agentscan setup` asks about it once, and `/agentscan auto` changes the answer later.

Read [How far this has been tested](#how-far-this-has-been-tested) first if you plan to rely on it: no hook has yet fired inside a real tool.

## The four choices

| Choice | What happens | Command |
| --- | --- | --- |
| Full automatic | Collects, analyzes and shares without asking each time | `auto enable --share on --analyze on` |
| Collect and analyze only | Keeps your local picture current. You still read and approve each publish | `auto enable --share off --analyze on` |
| Off, but tell me when who can read my data changes | You run the modes yourself. One session-start hook tells you when a reader is added or removed or a key changes. This is what setup installs when you say "off" | `auto enable --notices-only` |
| Off, with no hooks | You run the modes yourself. You hear about a change of readers at your next `share show`, publish, or run of any agentscan mode | `auto disable` |

The third choice is not automatic mode. [Notices without automatic mode](#notices-without-automatic-mode) says exactly what it installs.

See every file it would touch before anything is written, then turn it on:

```bash
python3 scripts/agentscan.py auto enable --share off --analyze on --dry-run
python3 scripts/agentscan.py auto enable --share off --analyze on
python3 scripts/agentscan.py auto status
```

The dry run prints what the mode will do in plain words, then each settings file it would create or change with the exact entries, then the scheduled entry. Nothing is written.

`--share on` is your standing consent to publish without reading each one first. It is refused unless you have an identity, a vault, keys your tool has accepted, and at least one reader who covers you. A flag you leave out keeps its current value when automatic mode is already on.

## What turning it on changes on your machine

- **A session hook in each coding agent that has one.** Two entries per tool: one that runs at session start and prints at most one line when something needs you, and one that runs at session end and starts the work in the background. Your existing settings are kept, and a timestamped backup of each file is made before the first change.
- **One scheduled entry that runs every hour**, at minute 7, through launchd on macOS or cron on Linux. It covers the tools without hooks and any hook that did not fire. If a weekly collect was installed, this replaces it.
- **Your choices in `~/.agentscan/config.json`,** with the time you made them.

`auto disable` removes exactly these things.

**The hooks record where agentscan lives.** Each entry holds the absolute path of the script and of the Python interpreter, so the code has to stay at one place. [The installer](install.md) gives it one, and an update there does not move it. `auto enable` refuses when agentscan runs from a coding agent's plugin cache, because that folder is replaced on every plugin update. If you turned automatic mode on from a clone and installed later, your hooks still run the clone: `python3 scripts/agentscan.py install status` shows that, and one command moves them, keeping your choices:

```bash
python3 scripts/agentscan.py auto repair --dry-run    # see every file it would change
python3 scripts/agentscan.py auto repair
```

**When the hourly entry cannot be installed.** On Linux without the `crontab` command, or on a platform with neither launchd nor cron, there is no hourly entry. `auto enable` still turns automatic mode on when at least one hook was installed, and says what that costs:

```text
Hourly fallback:
  not installed: the `crontab` command is not installed. Install cron and run `agentscan.py auto enable` again, or have another scheduler run this once an hour: ...
  fallback: unavailable

Warning: The hourly fallback is unavailable (...). Automatic mode runs from the hooks of Claude Code only: sessions in tools without a hook are not collected until you run `agentscan.py auto run` or the collect mode yourself, and a hook that does not fire is not made up for.
```

The JSON result carries the same as `fallback` (`installed` or `unavailable`), `fallback_reason` and `warnings`, and `auto status` repeats the warning for as long as it holds. When no hook could be installed either, nothing would ever start a tick, so `auto enable` exits 1 and turns nothing on.

## Notices without automatic mode

```bash
python3 scripts/agentscan.py auto enable --notices-only --dry-run
python3 scripts/agentscan.py auto enable --notices-only
```

This is for people who share by hand and still want to hear, at the start of a session, that the people who can read their data changed. What it installs:

- **One session-start entry in each coding agent that can show a hook's line.** It runs `auto notice`. Cursor and Antigravity get none, because a hook there has no documented way to show you anything.
- **Nothing else.** No session-end entry, no hourly entry. Nothing is collected, analyzed or published, and `auto status` shows automatic mode as off.

What the entry does at each session start: at most once an hour it looks at your vault, for a few seconds at most, and compares who holds the keys your files are encrypted to with what you were last told. It prints one line when a reader was added or removed, when a key was rotated, or when a key change needs your confirmation. Offline, it prints nothing and tries again an hour later. Automatic mode's session-start entry does the same.

Run after automatic mode was on, the command turns automatic mode off and keeps the session-start entry. `auto disable` removes it.

With no hook at all, the same check runs whenever you start an agentscan mode in your coding agent, and `share show` and `share publish` always say what changed. You are then told at one of those moments, not at session start.

## What runs, and when

Both the hooks and the hourly entry call one command, `auto tick`. A tick does up to four steps in order.

| Step | Does | Runs when |
| --- | --- | --- |
| Collect | Reads new sessions from every tool into `~/.agentscan/local/`, with secrets and email addresses stripped | Every tick |
| Analyze | Starts your coding agent in the background with a fixed prompt, to split new sessions into episodes and mark what is sensitive | Analysis is on, and the waiting rules below are met |
| Build | Computes the numbers and rebuilds the shareable copy | An identity is set and something has been analyzed |
| Publish | The same publish as `share publish`, under your standing consent | Sharing is on, the build succeeded, and the last automatic publish was at least 24 hours ago |

The limits that keep it quiet and cheap:

- **At most one tick an hour.** A hook that fires after every turn costs one fast Python start and nothing more. Only one tick runs at a time.
- **At most one publish a day.** Every publish is a commit in a repository the whole team pulls, so a day's changes go up together (`publish_every_hours`, 24 by default).
- **The 30-minute quiet rule.** Analysis never touches a session that was active in the last 30 minutes, so it does not read a conversation you are still having.
- **It waits for a batch.** Analysis starts when at least three sessions are waiting, or when one has waited a day.
- **Limits per run.** One run analyzes at most 25 sessions and is stopped after 20 minutes. The rest wait for the next run.
- **It backs off.** A failed analysis is retried after an hour, then two, doubling up to a day. After three failures in a row you get a notice.
- **It checks the agent's work.** After the background agent finishes, the tick validates what it wrote and discards anything malformed or outside the sessions it was asked to analyze.

These numbers are the defaults recorded under `auto` in your config file.

## What it costs

The analysis step runs your own coding agent, signed in as you, without you watching. It uses your model quota or tokens. The per-run limits above bound a single run, and there is no spending cap across runs.

The first agent found on your PATH is used, from Claude Code, Codex CLI, Gemini CLI, Copilot CLI, Qwen Code and OpenCode. To pick one:

```bash
python3 scripts/agentscan.py auto enable --harness codex
```

No agent is started with a flag that approves everything. Each gets the narrowest permission its command line offers, and [docs/HOOKS.md](HOOKS.md) lists the exact command line per tool. If none of these agents is installed, collecting still works and analysis is skipped until one is.

Collecting and publishing cost nothing beyond a few seconds of your machine's time.

## The safeguards

These apply to every automatic publish, and no flag turns them off.

- **The privacy gate runs before every publish.** Any finding stops the publish.
- **Sensitive episodes never leave the machine.** Only their count does.
- **A new reader does not stop anything and is never silent.** The vault's owners can add a reader without asking you, and that reader can open what you already published. You are told at the start of your next session: the session-start hook looks at the vault itself, at most once an hour.
- **A key replaced with `readers recover` always waits for you.** When a reader's key was lost and a new one was started without it, your tool does not encrypt to the new key until you have confirmed it.
- **A replaced key is checked.** Your tool verifies that the new key is signed by the one before it. When it is, your tool accepts the rotation, tells you who rotated, and publishing carries on. A new key that is not signed by the previous one, one your machine cannot check because it has no `ssh-keygen`, and a key that changed without a new generation always pause it: standing consent never covers a key nobody signed.
- **A stop is never silent.** It is recorded, shown as one line at the start of your next coding-agent session, and listed by `auto status`.
- **The agent's own session is set aside.** The background analysis is marked so the collector does not count it as your work.

What changes with automatic sharing is who looks, and the checks stay the same: nobody reads the plaintext before each publish. The agent decides what is sensitive, with "when unsure, sensitive", and the gate catches patterns such as secrets, addresses and paths. It does not catch a sentence that names a customer. [Privacy](privacy.md#automatic-mode-is-a-trade) says more about that trade.

## Notices, and what to do

A notice is one line starting with `agentscan:`. The session-start hook prints it, and so does `/agentscan` at the start of a session. The two lines about readers and keys are found by a look at the vault that the same command makes at most once an hour, whether automatic mode is on or off.

| The line says | Means | What to do |
| --- | --- | --- |
| `automatic mode is on (...)` | Shown once after you turn it on | Nothing |
| `the readers of your data changed: ...` | News, shown once: a reader was added or removed, or a key was rotated, with who did it and "verified: signed by the previous key". Publishing carried on | Read it. If you do not recognize it, ask the vault's owner, and stop sharing with `auto disable` in the meantime |
| `automatic sharing is paused: the keys your files are encrypted to changed ...` | A key change needs your confirmation. Nothing is published until you give it | `readers list` to read the change, then `readers confirm` if you recognize it |
| `the keys your files are encrypted to changed and need your confirmation: ...` | The same, found at session start before any publish was tried. It is repeated at every session start until you confirm. With `NOT SIGNED BY THE PREVIOUS KEY` in it, a key was put in the vault by someone who did not hold the old one, and you should not confirm before the vault's owner has told you it was meant; with `NOT CHECKED`, your machine needs OpenSSH's `ssh-keygen` to check the change. With `WAS REPLACED WITHOUT THE OLD KEY` in it, a lost key was replaced with `readers recover` | As above. For a recovered key, first check with the vault's owner that it was meant |
| `automatic sharing is paused: the privacy gate found ...` | The gate stopped a publish. The line gives rule names and counts, never the matched text | `validate` to see the findings, reword the line in your analysis, rebuild. `/agentscan share` walks through it |
| `automatic analysis has failed 3 times in a row ...` | The background agent could not finish | `auto status` for the reason, or run `/agentscan analyze` yourself |
| `an automatic publish did not go through ...` | The vault was unreachable or kept changing | Usually nothing. It is retried on the next tick |

An example of the news line, with made-up people:

```text
agentscan: the readers of your data changed: Mia Wu <mia.wu@example.com> was added as a reader (all) and can open what you publish, including what is already in the vault. Details: agentscan.py readers list
```

A notice goes away when its cause does. After fixing something, `python3 scripts/agentscan.py auto run` runs a tick at once instead of waiting for the hour.

In Cursor and Antigravity a hook has no documented way to show you a line, so a notice appears in your next session in another tool and in `auto status`.

## See what it is doing

```bash
python3 scripts/agentscan.py auto status
```

```text
Automatic mode is on since 2026-12-02T23:11:24Z: collect, analyze, share.
Coding agent for the background analysis: claude
Coding agents:
  Claude Code: hooked (SessionEnd, SessionStart)
  Codex CLI: hooked (SessionEnd, SessionStart). Codex skips a new hook until you have reviewed and trusted it: open Codex and run /hooks once. ...
  OpenCode: present, no hook mechanism. ...
Hourly fallback: installed (cron)
Last tick: 2026-12-02T23:11:24Z (trigger manual)
Last collect: 2026-12-02T23:11:24Z, ok
Last analysis: 2026-12-02T23:11:24Z, skipped (no session is waiting for analysis)
Last publish: 2026-12-02T23:11:24Z, ok (published 6 file(s))
Needs you:
  nothing
Waiting for: the next tick, in about 60 minute(s) (or the end of a session after that)
```

Each step shows its last result: `ok`, `skipped` with the reason, `failed` or `blocked`.

## See what it sent

Three views, from shortest to fullest:

```bash
python3 scripts/agentscan.py auto log --publishes 5       # the last log lines, and what each of the last five automatic publishes sent
python3 scripts/agentscan.py share show --since-last-publish   # what would go next: new, changed and withdrawn episodes
python3 scripts/agentscan.py share show                   # everything that is shared, and who can read it
```

The log holds one line per step of every tick, with counts, names and times. The record of automatic publishes holds episode objectives and summaries, because it is your own record of what was sent. Both stay on your machine. The vault's audit log marks each automatic publish with `consent: standing`, and each one you approved by hand with `interactive`.

## Turn it off

```bash
python3 scripts/agentscan.py auto disable
```

This removes every hook entry it added, the session-start one included, and the hourly entry, and withdraws your consent. Nothing more is collected, analyzed or published automatically. What you already published stays in the vault, and readers who pulled it keep it.

To keep hearing at session start when your readers change, follow it with `auto enable --notices-only`. See [Notices without automatic mode](#notices-without-automatic-mode).

If you want something lighter than automatic mode, `/agentscan schedule` installs a weekly collect and nothing else. The next time you open a session, the agent mentions that new data is waiting. Analysis and sharing remain yours to start.

## Hooks by tool

"Hook" says whether `auto enable` adds a session hook to that tool. Tools without one are still collected by the hourly entry.

| Tool | Hook | Evidence |
| --- | --- | --- |
| Claude Code | Yes | Vendor docs |
| OpenAI Codex CLI | Yes. Codex skips a new hook until you trust it with `/hooks` | Vendor docs |
| Gemini CLI | Yes | Vendor docs |
| Cursor | Yes | Partly verified: vendor forum threads, because the docs page could not be opened |
| GitHub Copilot CLI | Yes. The VS Code agent has none | Vendor docs |
| Kiro | Yes | Partly verified: event names are documented, a complete example is not |
| Qwen Code | Yes | Vendor docs |
| Google Antigravity | Yes | Vendor docs |
| Claude Cowork (the desktop app's agent) | No | No user-level command hooks |
| OpenCode | No | Its extension point is a code plugin |
| Cline, Roo Code, Kilo Code and Kilo CLI | No | Nothing confirmed in the vendor docs |
| Factory Droid | No | The docs could not be opened |
| Amp, Goose | No | No hook mechanism found |

[docs/HOOKS.md](HOOKS.md) has the source page, the file location, the events used and the module for each tool.

## How far this has been tested

"Vendor docs" in the table means the file location, the shape and the event names were read on the vendor's documentation page on December 2, 2026. It does not mean the hook was seen to run.

- **No hook has yet fired inside a real tool.** The tests install, inspect and remove every hook in fake home folders.
- **No unattended analysis has run with a real model.** The tests use a stand-in for the coding agent.
- **The hourly entry on macOS** is tested with the launchd calls stubbed, and has not run on a real Mac.

If a hook does not fire on your machine, the hourly entry still collects, and `auto status` shows what last ran. A report of what you saw in a real tool is very welcome: [CONTRIBUTING.md](../CONTRIBUTING.md) says how to send one without sharing any session data.

Next: [Supported tools](supported-tools.md), for which tools are read and how well each is understood.
