<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/logo.svg">
  <img src="docs/images/logo.svg" alt="agentscan" width="360">
</picture>

### See how you and your team work with AI coding agents
#### It reads the session logs your agents already keep, analyzes them on your laptop, and shares only a redacted, encrypted summary. No server.

[![Stars](https://img.shields.io/github/stars/detkin/agentscan?style=flat&color=F59E0B)](https://github.com/detkin/agentscan/stargazers)
[![Star History](https://img.shields.io/badge/Star_History-chart-8B5CF6)](https://star-history.com/#detkin/agentscan&Date)
[![Tests](https://github.com/detkin/agentscan/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/detkin/agentscan/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-3B82F6)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB)](#for-yourself)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-10B981.svg)](https://github.com/detkin/agentscan/pulls)

⭐ [Star this repo](https://github.com/detkin/agentscan) · [Quickstart](#quickstart) · [How it works](#how-it-works) · [Privacy](#privacy) · [License](LICENSE)

</div>

agentscan shows you, and your team, how you really work with AI coding agents. Claude Code, Codex, Cursor and a dozen other tools already keep a log of every session on your disk. agentscan reads those logs, has the coding agent you already use turn them into a plain account of what you worked on and how, and keeps all of that on your laptop. If you choose to share, a redacted summary goes to a private git repository, encrypted so that only the readers you can see by name (a manager, for example) can open it. They get team reports and a dashboard. Your prompts never leave your machine.

![The reader dashboard, built from synthetic data: who has published, totals, and usage by week](docs/images/dashboard.png)

*The reader dashboard, here built from made-up data. It is one static HTML file on the reader's own machine.*

## The 2-minute version

Two minutes of typing. The analysis takes as long as your agent needs to read a month of sessions.

1. **Clone the repository and open your coding agent in it.** There is nothing to install: Python 3.9 and the standard library are enough to start.
2. **Ask the agent to set you up.** In Claude Code that is `/agentscan setup`. It asks for your email, name and team, and creates a vault, which for one person is a folder on your disk.
3. **Ask for your report.** `/agentscan collect` reads your sessions, `/agentscan analyze` makes sense of them, and `/agentscan me` writes a private report that stays on your machine.

The same thing as lines you can paste:

```bash
git clone https://github.com/detkin/agentscan.git && cd agentscan
claude        # or codex, gemini, or any agent that reads files and runs commands
```

```text
/agentscan setup
/agentscan collect
/agentscan analyze
/agentscan me
```

Every mode is backed by a plain command, `python3 scripts/agentscan.py ...`, so you can see and run each step yourself. The [Quickstart](#quickstart) shows them.

## Why agentscan?

Most teams know how much they spend on AI coding agents and very little about how the work gets done with them. The evidence exists, in session logs on each person's laptop, but those logs hold prompts that nobody should have to hand over. agentscan is built around that constraint:

- **No server.** A team vault is a private git repository you already know how to host. There is no service to deploy, no account to create and nothing that phones home.
- **Raw prompts stay local.** Sessions and prompt text are read and analyzed on your laptop and are never written to a vault. A validator checks every publish for secrets, email addresses and file paths.
- **Encrypted, and only named readers hold the key.** What you share is encrypted with [age](https://age-encryption.org) to the vault's keys, which only its readers hold. Teammates with access to the repository hold your files and cannot open them. A reader can only be added by someone who already is one, and you are told when that happens.
- **Works across 15+ agent tools.** One collector reads Claude Code, Codex, Gemini CLI, Cursor, GitHub Copilot, Kiro, OpenCode, Cline and more, so a person who uses three tools gets one picture.
- **Set up once.** Session hooks in your agents keep the data current after that. You choose whether that includes sharing, and you can turn it off with one command.
- **Describes, does not grade.** Reports say what people worked on and which habits show up. People are listed alphabetically and no output ranks them.

## Quickstart

### For yourself

You need Python 3.9 or newer (standard library only, nothing to `pip install`), a coding agent that can read files and run shell commands, and macOS or Linux. [age](https://github.com/FiloSottile/age) and git are needed only when you share with a team.

**1. Clone it** somewhere outside your projects, and check the machine:

```bash
git clone https://github.com/detkin/agentscan.git
cd agentscan
python3 scripts/agentscan.py doctor
```

**2. Open your coding agent in the clone.**

- **Claude Code.** The skill is there as `/agentscan <mode>` with nothing to install: `.claude/skills/agentscan` is a link to the router in `.agents/skills/agentscan`, and Claude Code picks up project skills from `.claude/skills/`.
- **Codex, Gemini CLI, Cursor, OpenCode and others.** `AGENTS.md` is the entry point and the router is `.agents/skills/agentscan/SKILL.md`. Agents that discover skills under `.agents/skills/` offer `agentscan` directly. With any other, ask it to follow that file with the mode you want.

<details>
<summary>Have the skill in every project (Claude Code plugin)</summary>

Add the clone as a plugin from inside Claude Code:

```text
/plugin marketplace add /absolute/path/to/agentscan
/plugin install agentscan@agentscan
```

The skill is then `/agentscan:agentscan <mode>`. Claude Code copies an installed plugin into its own cache, so a plugin session runs that copy and not your clone. Use a session opened in the clone for the `update` and `schedule` modes, which act on the clone itself.

</details>

**3. Set up.** `/agentscan setup` asks for your email, name, role and teams, and creates a vault. Underneath it runs:

```bash
python3 scripts/agentscan.py config set --email you@example.com --name "Your Name" --role engineer --team platform
python3 scripts/agentscan.py vault init --type path --url /absolute/path/agentscan-vault --org Personal
```

**4. Collect.** `/agentscan collect` reads the last 30 days of sessions, strips secrets and email addresses, and writes one file per session under `~/.agentscan/local/threads/`. Nothing leaves the laptop.

```bash
python3 scripts/agentscan.py collect --list-sources   # which tools were found on this machine
python3 scripts/agentscan.py collect --days 30
```

**5. Analyze.** `/agentscan analyze` is the agent's own work and has no single command. The agent reads the collected sessions in batches, splits them into episodes (one piece of work each), marks anything personal as sensitive and writes a short narrative. Scripts then compute the numbers:

```bash
python3 scripts/agentscan.py episodes build
python3 scripts/agentscan.py summary build --period 2026-11
```

**6. Read your report.** `/agentscan me` writes your private report for a month: what you worked on, how, which habits show up and what to try next. It stays on your machine. The numbers behind it:

```bash
python3 scripts/agentscan.py stats --period 2026-11
```

### Set it up once

Running those modes again every week gets old, so `/agentscan setup` asks one more question: should agentscan keep the data flowing by itself? `/agentscan auto` changes the answer later. There are three choices:

| Choice | What happens | Command |
| --- | --- | --- |
| Full automatic | Collects, analyzes and shares without asking each time | `auto enable --share on --analyze on` |
| Collect and analyze only | Keeps your local picture current. You still read and approve each publish | `auto enable --share off --analyze on` |
| Off | You run the modes yourself | `auto disable` |

See every file it would touch before anything is written, then turn it on:

```bash
python3 scripts/agentscan.py auto enable --share off --analyze on --dry-run
python3 scripts/agentscan.py auto enable --share off --analyze on
python3 scripts/agentscan.py auto status
```

What turning it on does:

- **It adds a session hook** to each coding agent on the machine that has a documented user-level hook, so a run starts when a session ends. One scheduled entry (launchd or cron) also runs every hour, which covers the tools without hooks and any hook that did not fire. Your existing settings are kept and a backup is made before the first change. [Supported tools](#supported-tools) says which tools get a hook.
- **It collects, then analyzes** by running your coding agent in the background on new sessions. That uses your model quota without you watching. It waits for at least three new sessions and never touches a session that was active in the last 30 minutes.
- **With sharing on, it publishes on its own** to the vault's readers. The privacy gate still runs before every publish. A gate finding stops publishing until you have dealt with it, and you are told at the start of your next session. You are told there too when a reader is added or a key is replaced. Sensitive episodes never leave.

Turn it off, or see what it sent:

```bash
python3 scripts/agentscan.py auto disable             # removes exactly what was added
python3 scripts/agentscan.py auto log --publishes 5   # what the last five automatic publishes sent
python3 scripts/agentscan.py share show               # everything that is shared
```

If you want something lighter, `/agentscan schedule` installs a weekly collect and nothing else. The next time you open a session the agent mentions that new data is waiting. Analysis and sharing remain yours to start.

### For a team

One or more people act as **readers**: whoever writes the team report. Everyone else publishes.

**The first reader sets up the vault.** `/agentscan readers` and `/agentscan setup` walk through it.

1. Create an empty private repository that the whole team can push to.
2. Generate a reader key. The private key stays in `~/.agentscan/keys/`. Back it up, because nothing can recover it.

   ```bash
   python3 scripts/agentscan.py readers keygen
   ```

3. Initialize the vault and add yourself as a reader, using the public key that `readers keygen` printed:

   ```bash
   python3 scripts/agentscan.py vault init --type git --url git@github.com:your-org/agentscan-vault.git --org "Your Org"
   python3 scripts/agentscan.py readers add --name "Your Name" --email you@example.com --key age1yourpublickey --scope all
   ```

   That creates the vault's `all` key and gives you a copy locked to your own key. `--scope` is `all` or a comma-separated list of teams. A team-scoped reader can open only people on those teams.

4. Protect `readers.json` and `keys/`. Only readers ever write to those two places, and whoever can push a change to `keys/` decides who can read what people publish from then on. On GitHub, add a push ruleset that restricts changes to the paths `readers.json`, `keys/**` and `.github/CODEOWNERS` to the vault's owners. The `.github/CODEOWNERS` file that `vault init` wrote has the steps. Do not use a blanket "require a pull request" rule: each person publishes by pushing to their own folder, and that rule would block them.

**Adding a manager is one command, and it works immediately.** The new reader runs `readers keygen` and sends you the public key. You, or anyone who already reads the vault, run:

```bash
python3 scripts/agentscan.py readers add --name "Mia Wu" --email mia@example.com --key age1miaspublickey --scope all
```

Mia runs `/agentscan sync` and can open everything, including what was published before she was added. Nobody on the team has to approve, publish again or do anything else, and nobody's sharing is interrupted. Each person is told, at the start of their next session and in `share show`, that Mia can now read their records.

Two things to know:

- A team lead who is the first reader of their team (`--scope platform`) sees each person on the team from that person's next publish. If you expect team leads later, give the teams a key on day one with `readers add-scope --scope platform,web`. A lead added after that reads everything published since.
- `readers remove --email mia@example.com` takes a reader out and replaces the keys they held. Everyone's next publish moves their files to the new keys. People are told who did it.

**Each engineer joins and shares.**

1. `/agentscan setup`, choosing "my team already has a vault". It shows who the readers are and which of them can open your records:

   ```bash
   python3 scripts/agentscan.py vault join --type git --url git@github.com:your-org/agentscan-vault.git
   ```

2. `/agentscan collect`, then `/agentscan analyze`, as above.
3. `/agentscan share` builds the shareable copy, runs the validator, shows you the plaintext and the readers, and publishes only on your yes:

   ```bash
   python3 scripts/agentscan.py share build
   python3 scripts/agentscan.py validate
   python3 scripts/agentscan.py share show
   python3 scripts/agentscan.py share publish --yes
   ```

   A publish is one commit: the files under `people/<you>/` and one line in the vault's audit log.

**A reader reads.**

1. `/agentscan sync` pulls the vault and decrypts what your key opens into `~/.agentscan/cache/reader/`. It reports who has published, who has not, and whose records your key cannot open.
2. `/agentscan report` writes a period report and stores it encrypted in the vault. `/agentscan compare`, `/agentscan ask` and `/agentscan trends` work over the same cache.
3. `/agentscan dashboard` builds one static HTML file to open in your own browser.

   ```bash
   python3 scripts/agentscan.py sync
   python3 scripts/agentscan.py report inputs --period 2026-11
   python3 scripts/agentscan.py dashboard build
   ```

   The dashboard file contains decrypted content. It is as sensitive as the cache it is written into: do not commit it or send it to anyone who is not a reader.

## What you get

The excerpts below come from a run on synthetic sessions. Nothing in them is from a real person.

**A private report** (`/agentscan me`). For you alone, written to `~/.agentscan/local/reports/` and never published.

```text
# How I work with AI: November 2026

I ran 27 sessions on 19 days, about 4.7 hours of active time. Most of the tool work sits in one
long Claude Code session that tuned a benchmark; the rest is many short sessions of feature work,
refactoring and writing. Two habits stand out: edits are almost always followed by a test run in
the same prompt, and the agent is connected to the systems around the code.

| Type                        | Episodes | Tool calls | Active time |
| Feature work                | 10       | 36         | 62 min      |
| Maintenance and performance | 4        | 194        | 188 min     |
| Refactoring                 | 4        | 8          | 18 min      |
```

**The share summary** (`/agentscan share`). Before anything is published, `share show` prints exactly what would leave the machine and who can open it. This is the screen you say yes or no to:

```text
What would be shared for ann-lee-example-com

Who can read it
  Rae Kim <rae.kim@example.com>, who reads everyone in the vault
  Nobody else can open the files, including teammates with access to the vault.
  The vault's owners can add a reader without asking you. A new reader can open everything
  you have published, and you are told here and at your next session.
  Everyone with access to the vault can also see, unencrypted: that you published, when,
  which months, and the number and size of your files.

What stays on this machine
  Your sessions, prompt text and file paths. They are never written to a vault.
  1 episode held back as sensitive: nothing about it is shared except that count, and the
  scan windows below leave out sessions that were sensitive throughout.
  Project and ticket names are left out: your own setting is off and the vault's policy is off.

Totals
  29 episodes from 28 sessions over 2 months (November 2026, December 2026): 134 prompts,
  261 tool calls, 5h 03m active, 172.2k tokens.

Episodes
November 2026 (28 episodes)
  Bug fixing (3)
    Fix a compile error in a library  (Nov 12, coding, goose; 1 prompt, 3 tool calls, 4 min)
        Corrected a borrow-checking error in library code and ran the tests; one lookup went
        through a code-hosting integration.
    Stabilize an intermittent test  (Nov 27, testing, copilot-vscode; 1 prompt, 1 tool call, 4 min)
        Ran the test suite against an intermittent sign-in test; no edits were recorded.
  ...
```

(Shortened and wrapped to fit. The real screen goes on to list every episode, each month's summary, the tools scanned and the names of installed skills and MCP servers.)

**A team report** (`/agentscan report`). Written by a reader's agent from numbers the scripts counted. It opens with what it covers and what it does not, then describes the work, its distribution, adoption of skills and MCP servers, habits, recommendations and caveats.

```text
# November 2026 team report

## What this covers and what it does not
- Included: 2 of 2 people expected to publish.
- Sources seen: amp, antigravity, claude-code, codex, cursor, gemini-cli, ... Token numbers exist
  for: claude-code, codex.

## What the team worked on with AI
- Feature work is the largest stream by episode count: 17 of 47 episodes, in both people's data.
- One long performance session carries most of the tool activity.
- Writing is a regular use: runbook updates, design notes, incident summaries.
```

**A dashboard** (`/agentscan dashboard`). The page at the top of this README: coverage, totals, usage over time, breakdowns by work type and tool, skills and MCP servers in use, habits, and the episodes themselves. It makes no network request.

## Privacy

Nothing leaves your laptop until you run `share` and say yes, or until you turn on automatic sharing yourself.

| Where | What | Who can read it |
| --- | --- | --- |
| **Stays on your laptop** (`~/.agentscan/`, or `AGENTSCAN_HOME`) | Collected sessions with prompt text, the full analysis, your private reports, episodes marked sensitive, file paths | You |
| **Goes to the vault, encrypted** | Episodes: a one-line objective and a short summary written for a manager to read, plus counts (minutes, prompts, tool calls, tokens), the tool used, and the names of skills and MCP servers. A monthly summary of those counts and your habits. Which tools were scanned over which dates. The names of your installed skills, commands, agents and MCP servers | The readers who hold the vault's `all` key or the key of one of your teams. `share show` lists them by name |
| **In the vault, in the clear** | The roster (names, emails, roles, teams), the readers list, the public half of each key, that you published and when and for which months, file sizes, and the audit log of who published or generated what | Everyone with access to the repository |

Some points worth knowing before you share:

- **Sensitive episodes are never published.** They contribute to a count and nothing else. Project and ticket names are left out unless you and the vault's owner both turn them on.
- **A team vault is one git repository, and git has no per-folder read permission.** Teammates hold your ciphertext and cannot open it, but they can see that you publish, and roughly how much.
- **You do not approve each reader.** Your records are encrypted to the vault's keys. Someone who already holds a key can give it to a new reader, who can then open what you have already published. That is how a company adds a manager without waiting for everyone. You are always told who was added, and `share show` always lists who can read. Someone who does not hold a key cannot give it to anyone, themselves included.
- **Removing a reader protects new records only.** Removal replaces the keys, and your next publish moves your files to the new ones. A removed reader who kept a copy of the repository and their key can still read what was published before. A leaked reader key exposes what its keys open, to anyone with a clone.
- **Under the default policy, push access to the vault's `keys/` folder is the trust boundary for future data.** When a key is replaced, your tool accepts the new one and tells you who replaced it, when, and who holds it (`readers_changes: notify`). Someone who can push to the vault and is not a reader could replace a key with their own, and your next publish would be encrypted to it. agentscan cannot prevent that. It makes it loud: you get the notice, and the real readers' `doctor` and `sync` fail at once. So restrict who can push to `readers.json` and `keys/` (step 4 above), or set `vault policy --readers-changes confirm`, which stops each person's next publish until they have looked at the change and confirmed it.
- **Automatic sharing is a trade.** With `auto enable --share on` you give standing consent: the validator still runs every time and a finding still stops the publish, but nobody reads the plaintext before it goes. What counts as sensitive is then decided by the agent that analyzes ("when unsure, sensitive") and by the validator's patterns. The validator catches secrets, addresses and paths. It does not catch a sentence that names a customer. If that trade is wrong for you, choose "collect and analyze only" and approve each publish yourself.

The full boundary, and the tests that hold it in place, are in [DATA_CONTRACT.md](DATA_CONTRACT.md).

## How it works

```mermaid
flowchart LR
  subgraph you["Your laptop"]
    logs["Session logs<br/>your agents already keep"] --> collect["collect<br/>redact secrets, emails"]
    collect --> analyze["analyze<br/>your own coding agent"]
    analyze --> me["me<br/>private report"]
    analyze --> gate["privacy gate<br/>validate"]
    gate --> encrypt["encrypt<br/>to the vault's keys"]
  end
  encrypt --> vault[("vault<br/>private git repo")]
  subgraph reader["A reader's laptop"]
    sync["sync<br/>unwrap the vault key, decrypt"] --> out["report<br/>dashboard"]
  end
  vault --> sync
```

agentscan is a set of agent skills plus small Python scripts. You type a mode, your coding agent follows that mode's instructions in `modes/`, and the scripts do the counting, redaction, validation and encryption. Judgment (what an episode was about, what is sensitive) belongs to the agent. Arithmetic belongs to the scripts, so every number in a report comes from script output.

The vault is plain files: JSON and JSONL, validated against the schemas in `schemas/`, in the same layout whether it is a local folder or a git repository. Each person writes only their own folder, `people/<you>/`, and a publish is one commit. Readers pull the repository and decrypt what their key opens into a local cache, and reports and the dashboard are built from that cache. Any index or dashboard is derived and safe to delete.

## Modes

Run a mode as `/agentscan <mode>` in the clone (`/agentscan:agentscan <mode>` with the plugin), or ask your agent for it. `/agentscan` with no mode lists them.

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
| `update` | everyone | Compare the clone with its origin and fast-forward it |

## Supported tools

The collector reads the local session stores of the tools below. "Automatic hook" says whether automatic mode can add a session hook to that tool. Tools without one are still collected by the hourly scheduled run.

| Tool | Sessions read | Automatic hook |
| --- | --- | --- |
| Claude Code | Yes, with token counts | Yes, from vendor docs |
| Claude Cowork (the desktop app's agent) | Yes | No hook mechanism |
| OpenAI Codex CLI | Yes, with token counts | Yes, from vendor docs. Codex skips a new hook until you trust it with `/hooks` |
| Gemini CLI | Yes | Yes, from vendor docs |
| Cursor (editor agent and CLI) | Yes | Partly verified: from vendor forum threads, the docs page could not be opened |
| GitHub Copilot (CLI and VS Code agent) | Yes | CLI only, from vendor docs |
| Kiro (IDE and CLI) | Yes | Partly verified: event names are documented, a complete example is not |
| OpenCode | Yes | No (its extension point is a code plugin) |
| Cline, Roo Code and Kilo Code (extensions) | Yes | No, nothing confirmed |
| Kilo CLI | Yes | No, nothing confirmed |
| Qwen Code | Yes | Yes, from vendor docs |
| Google Antigravity | Yes | Yes, from vendor docs |
| Amp | Yes | No hook mechanism found |
| Factory Droid | Yes | No, the docs could not be opened |
| Goose | Yes | No hook mechanism found |

How far to trust this table:

- **Sessions read.** The formats for Claude Code, Codex and Claude's desktop agent follow those tools' own logs. Every other format was written from a third-party parser's source and has only met synthetic fixtures. See [Status](#status).
- **Hooks.** "From vendor docs" means the file location, shape and event names were read on the vendor's documentation page on December 2, 2026. No hook has yet fired inside a real tool. [docs/HOOKS.md](docs/HOOKS.md) has the detail for each one.
- **Token counts** are recorded for Claude Code and Codex only. Elsewhere a zero means "not recorded".
- **Background analysis** in automatic mode can run Claude Code, Codex CLI, Gemini CLI, Copilot CLI, Qwen Code or OpenCode. Pick one with `auto enable --harness NAME`.

Not read:

- Windsurf's own Cascade history, which is encrypted on disk. Cline or Roo Code running inside Windsurf are read.
- Aider, Zed's agent, Warp, Crush and JetBrains AI.
- Cloud agents that run on a vendor's servers, and AI chat in a browser. Their history is not on your disk.

## Status

Early, and honest about it. Every mode in the table above is built and the suite of over 400 tests passes, but all of it has run only against synthetic fixtures. These are the places where an early user can help most:

- **Run it on your machine.** It is tested on Linux with Python 3.9 and 3.13. The collector formats for Claude Code, Codex and Claude's desktop agent are the best understood. The formats for every other tool came from a third-party parser's source and have not yet been run against real machines. If one gives empty or odd counts, please open an issue describing the shape of the store, never its contents.
- **Try automatic mode in a real tool.** It is tested end to end with a stand-in for the coding agent and with fake home folders. The hook entries and the unattended command lines were written from each vendor's documentation and have not been run inside the real tools.
- **Try it on a Mac.** macOS scheduling (launchd) is covered by tests with the operating-system calls stubbed. It has not been run on a real Mac.
- **Try a real GitHub vault.** The git vault is tested against local bare repositories. It has not been run against a real GitHub remote, and the push-ruleset advice above is untested by this project.

Known limits: Windows is unsupported (the git backend uses `fcntl` file locks, and scheduling covers launchd and cron only), and there is no hosted vault backend yet.

[CONTRIBUTING.md](CONTRIBUTING.md) says how to report what you find without sharing any session data.

## Roadmap

- **Real-machine verification, tool by tool.** Run each collector format, hook and unattended command in the real tool and record what was confirmed.
- **Token data for more tools.** Today only Claude Code and Codex logs carry it.
- **A hosted vault backend** behind the same interface as the folder and git backends, for teams that do not want to run a repository.
- **Browser-chat capture**, for AI work that never touches a local agent.
- **Windows.**

## Development

| Document | What it holds |
| --- | --- |
| [docs/PLAN.md](docs/PLAN.md) | The design, the vault layout, the build phases and the known risks |
| [docs/SPEC.md](docs/SPEC.md) | The technical contract: every command, flag, output, exit code and record shape |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | What may live in each layer (repository, laptop, vault) and what enforces it |
| [docs/HOOKS.md](docs/HOOKS.md) | The session hook and unattended command for each tool, and how far each was verified |
| [AGENTS.md](AGENTS.md) | The guide coding agents follow in this repository |

**Requirements.** Python 3.9 or newer, standard library only. The tests also need `git` and the `age` binary (the package provides `age` and `age-keygen`).

**Run the tests.**

```bash
make test
```

**Conventions.** Skills carry the logic and scripts do deterministic work only: one script, one job, with tests under `tests/`. Fixtures are synthetic, always. Run commands with a throwaway `AGENTSCAN_HOME` so nothing touches your real `~/.agentscan`. Commit messages follow Conventional Commits. More in [CONTRIBUTING.md](CONTRIBUTING.md), and report privacy or security problems as [SECURITY.md](SECURITY.md) describes.

## Credits

- The skills-first structure follows [career-ops](https://github.com/santifer/career-ops) by santifer.
- The vault backends follow [sx](https://github.com/sleuth-io/sx) by Sleuth.
- The session-store formats for most tools were worked out from the parsers in [CodeBurn](https://github.com/getagentseal/codeburn).

## License

[Apache-2.0](LICENSE)
