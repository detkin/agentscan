# Modes

Every `/agentscan` mode: who it is for, when to use it, and what it writes.

A mode is a set of instructions your coding agent follows, backed by plain commands (`agentscan ...` after the installer, `python3 scripts/agentscan.py ...` in a clone) that do the counting, checking and encrypting. You can always ask the agent which command it is about to run.

## Running a mode

After [the installer](install.md), the skill is available in every project, in every coding agent it found on the machine:

- **Claude Code.** Type `/agentscan <mode>`. The installer linked the skill into `~/.claude/skills`.
- **Codex, Gemini CLI, Cursor, Copilot, OpenCode and others.** The installer linked the skill into `~/.agents/skills`, which these agents read, and into an agent's own folder where it needs that. Use the agent's way of calling a skill (`$agentscan` in Codex, `/agentscan` in most others), or ask it to use the agentscan skill with the mode you want.
- **`/agentscan` with no mode** lists the modes.

Two other ways in, both covered in [Install](install.md):

- **In a clone**, for contributors. Type `/agentscan <mode>` in a session opened in the clone. `.claude/skills/agentscan` is a link to the router in `.agents/skills/agentscan`, Claude Code picks up project skills from `.claude/skills/`, and agents that read `.agents/skills/` find the router directly. A session in the clone uses the clone's code.
- **As a Claude Code plugin.** From inside Claude Code:

```text
/plugin marketplace add detkin/agentscan
/plugin install agentscan@agentscan
```

The skill is then `/agentscan:agentscan <mode>`. Claude Code keeps an installed plugin in its own cache, a folder that is replaced when the plugin updates. Modes work from there. Hooks and the scheduled job need a path that stays put, so `auto enable` and `schedule install` refuse in a plugin session until you have run the installer once, and the skill says so in one line.

## Reference

| Mode | For | What it does |
| --- | --- | --- |
| `setup` | everyone | Profile, sharing preferences, create or join a vault, show who can read, ask once about automatic mode |
| `doctor` | everyone | Check the machine, the config, the keys and the vault |
| `collect` | everyone | Read the session logs on this machine, redact them, record which tools and dates were scanned |
| `analyze` | everyone | Split sessions into episodes, mark what is sensitive, summarize. Scripts compute the numbers |
| `me` | everyone | Your private report for a month |
| `share` | everyone | Validate, show the plaintext and the readers, encrypt and publish on your yes |
| `readers` | readers | Generate a key, add or remove a reader, replace a key, review a key change |
| `sync` | readers | Pull the vault, decrypt into a local cache, report who has published |
| `report` | readers | A period report across the people this reader can open |
| `compare` | readers | Habits that strong users share and others lack, without ranking anyone |
| `ask` | readers | Questions over episodes, reports, facts and trends |
| `trends` | readers | Compare periods and record trends above a confidence threshold |
| `dashboard` | readers | Build one static HTML file over the decrypted cache |
| `schedule` | everyone | Install, inspect or remove a weekly collect. It never analyzes or publishes |
| `auto` | everyone | Turn automatic mode on or off, show what it is doing, explain a notice |
| `update` | everyone | Compare the installed copy (or the clone) with its origin and fast-forward it |

"Readers" marks the modes that need a reader key to be useful. Anyone can run `readers` to see who can read their files or to confirm a key change.

## For everyone

### setup

Run it once per machine. It asks for your email, name, role and teams, creates a vault or joins your team's, shows you who can read what you publish, and asks once whether to turn on automatic mode. If you say no, it offers a session-start hook that only tells you when your readers change. It writes your config under `~/.agentscan/` and, in a team vault, your entry in the roster.

### doctor

Run it when something does not work, and after an update. It checks Python, `age`, git, your identity, your reader key's file mode, the vault, the keys you encrypt to and the separation between the tool, your data and the vault. It changes nothing.

### collect

Run it to bring in new sessions. It reads the last 30 days from every supported tool on the machine, strips secrets and email addresses, and writes one file per session under `~/.agentscan/local/threads/`. Nothing leaves the laptop.

### analyze

Run it after a collect. This is the agent's own work and has no single command: it reads the collected sessions in batches, splits them into episodes, labels each one, marks anything personal as sensitive and writes a short narrative per month. Scripts then compute every number. It writes under `~/.agentscan/local/` only.

### me

Run it when you want your own picture of a month: what you worked on, how, which habits show up and what to try next. It writes a Markdown report to `~/.agentscan/local/reports/` that is never published.

### share

Run it when you want to publish to your team's vault. It builds the shareable copy, runs the privacy gate, shows you the plaintext and the readers, and publishes only on your yes. A publish is one commit: your files under `people/<you>/` and one line in the vault's audit log.

### schedule

Use it if you want fresh data waiting without turning on automatic mode. It installs one weekly collect through launchd or cron. It never analyzes or publishes, and the agent mentions at your next session that sessions are waiting.

### auto

Use it to turn automatic mode on or off, to see what it last did, or when a one-line notice appeared at the start of a session. It writes hook entries into your coding agents' settings and one hourly scheduled entry, and removes exactly those when you turn it off. It can also install the session-start notice alone, for people who share by hand. [Automatic mode](automatic-mode.md) is the full guide.

### update

Run it to bring agentscan up to date: the installed copy when you used the installer, the clone when you work in one. It compares that copy with its origin, fast-forwards when that is safe, refreshes the skill entries of an installed copy, and runs `doctor` afterwards. It never merges, rebases or discards local changes, and never touches your data or a vault.

## For readers

### readers

Use it to become a reader (generate a key), to add or remove a reader, to rotate a key, to recover a scope whose only key was lost, to take someone who left off the roster, or to review a key change your tool is waiting for you to confirm. Changes are one commit to the vault's `readers.json` and `keys/`. [The admin guide](admin.md) covers each task.

### sync

Run it before any other reader mode. It pulls the vault, decrypts what your key opens into `~/.agentscan/cache/reader/`, and says who has published, who has not, and whose records your key cannot open. The cache is rebuilt from scratch each time.

### report

Use it to write a period report across the people you can open. The scripts count and the agent describes. It opens with what the report covers and what it does not, and it is stored encrypted in the vault once you approve it. An optional team version without names can be stored unencrypted, subject to the rules in [Privacy](privacy.md#team-reports).

### compare

Use it to find habits and tools that people with strong verified-work habits share and others have not picked up yet, so the practice can spread. It never ranks people. It reads the cache and writes nothing to the vault.

### ask

Use it for a specific question about how the team works with AI. It answers from the decrypted cache, saved reports, recorded facts and trends, and can record a durable fact you state along the way (encrypted, in the vault).

### trends

Use it after a few periods have been published. It compares the latest period with earlier ones and records what changed, at the confidence the evidence supports. Trends are stored encrypted in the vault.

### dashboard

Use it to browse coverage, usage, adoption, habits and episodes in a browser. It writes one static HTML file into the reader cache that makes no network request. The file holds decrypted content, so do not commit it or send it to anyone who is not a reader. The next `sync` removes it.

## The commands underneath

Every mode runs commands you can run yourself. [docs/SPEC.md](SPEC.md) has the full table of commands, flags, outputs and exit codes, and every command takes `--json`.

Next: [The team guide](team-guide.md), for a walkthrough of joining a vault and reading one.
