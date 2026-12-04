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

⭐ [Star this repo](https://github.com/detkin/agentscan) · [Quickstart](#quickstart) · [How it works](#how-it-works) · [Privacy](#privacy-in-one-minute) · [License](LICENSE)

</div>

agentscan shows you, and your team, how you really work with AI coding agents. Claude Code, Codex, Cursor and a dozen other tools already keep a log of every session on your disk. agentscan reads those logs, has the coding agent you already use turn them into a plain account of what you worked on and how, and keeps all of that on your laptop. If you choose to share, a redacted summary goes to a private git repository, encrypted so that only the readers you can see by name (a manager, for example) can open it. They get team reports and a dashboard. Your prompts never leave your machine.

<p align="center"><img src="docs/images/report-summary.png" alt="The top of a team report, built from synthetic data: totals, each person's share of the work, a breakdown by workflow, and per-person summaries" width="720"></p>

*The top of a team report, here built from made-up data. It is a static HTML page on the reader's own machine. [The team guide](docs/team-guide.md#3-write-a-report) shows how a reader writes one.*

## The 2-minute version

Two minutes of typing. The analysis takes as long as your agent needs to read a month of sessions.

1. **Run the installer.** One command puts the code in your home folder, makes the skill visible to every coding agent on the machine, and adds an `agentscan` command. It needs git and Python 3.9, and it never uses sudo.
2. **Open your coding agent in any project and ask it to set you up.** In Claude Code that is `/agentscan setup`. It asks for your email, name and team, and creates a vault, which for one person is a folder on your disk.
3. **Ask for your report.** `/agentscan collect` reads your sessions, `/agentscan analyze` makes sense of them, and `/agentscan me` writes a private report that stays on your machine.

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
```

```text
/agentscan setup
/agentscan collect
/agentscan analyze
/agentscan me
```

Every mode is `/agentscan <mode>` and is backed by a plain command, `agentscan ...`, so you can see and run each step yourself. [Modes](docs/modes.md) lists them all. [Install](docs/install.md) says where everything goes, how to update and uninstall, and covers the Claude Code plugin. Contributors can skip the installer: clone the repository, open an agent in the clone, and use `python3 scripts/agentscan.py ...` for every command below.

## Why agentscan?

Most teams know how much they spend on AI coding agents and very little about how the work gets done with them. The evidence exists, in session logs on each person's laptop, but those logs hold prompts that nobody should have to hand over. agentscan is built around that constraint:

- **No server.** A team vault is a private git repository you already know how to host. There is no service to deploy, no account to create and nothing that phones home.
- **Raw prompts stay local.** Sessions and prompt text are read and analyzed on your laptop and are never written to a vault. A validator checks every publish for secrets, email addresses and file paths.
- **Encrypted, and only named readers hold the key.** What you share is encrypted with [age](https://age-encryption.org) to the vault's keys, which only its readers hold. Teammates with access to the repository hold your files and cannot open them. A reader can only be added by someone who already is one, and you are told when that happens. A replaced key has to be signed by the one before it, or your tool stops and asks you.
- **Works across 15+ agent tools.** One collector reads Claude Code, Codex, Gemini CLI, Cursor, GitHub Copilot, Kiro, OpenCode, Cline and more, so a person who uses three tools gets one picture.
- **Set up once.** Session hooks in your agents keep the data current after that. You choose whether that includes sharing, and you can turn it off with one command.
- **Compares on counted work only.** The team report shows each person's share of the work, ordered by share, with strengths and ideas to improve grounded in the numbers. No output invents a score or tier, and the other modes only describe.

## Quickstart

### For yourself

You need git, Python 3.9 or newer (standard library only, nothing to `pip install`), a coding agent that can read files and run shell commands, and macOS or Linux. Install once, then run the four modes above in any project:

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
agentscan install status                              # where the code is and which agents have the skill
agentscan update apply                                # later: bring that one copy up to date
```

If `agentscan` is not found, the installer printed the one PATH line to add. These are the commands underneath the modes:

```bash
agentscan doctor                   # check the machine
agentscan config set --email you@example.com --name "Your Name" --role engineer --team platform
agentscan vault init --type path --url /absolute/path/agentscan-vault --org Personal
agentscan collect --days 30        # read and redact your sessions; nothing leaves the laptop
agentscan episodes build           # after /agentscan analyze, which is the agent's own work
agentscan summary build --period 2026-11
agentscan stats --period 2026-11   # the numbers behind your private report
```

### Set it up once

`/agentscan setup` asks one more question: should agentscan keep the data flowing by itself? If yes, session hooks in your coding agents and one hourly scheduled entry collect new sessions, analyze them with your own agent in the background (that uses your model quota), and, only if you choose it, publish.

```bash
agentscan auto enable --share off --analyze on --dry-run   # see every file it would touch
agentscan auto enable --share off --analyze on             # collect and analyze; you approve each publish
agentscan auto status
agentscan auto disable                                     # removes exactly what was added
```

[Automatic mode](docs/automatic-mode.md) covers the four choices, every safeguard and what a notice means. One of the four is "off, but tell me": `auto enable --notices-only` installs a session-start hook that says when the people who can read your data change, and nothing else.

### For a team

One or more people act as **readers**: whoever writes the team report. Everyone else publishes. git, [age](https://github.com/FiloSottile/age) and OpenSSH's `ssh-keygen` (8.1 or newer, already on most machines) are needed from here on.

**The first reader creates the vault and their key.** Start from an empty private repository that the whole team can push to.

```bash
agentscan readers keygen           # prints your public key; back up the private one
agentscan vault init --type git --url git@github.com:your-org/agentscan-vault.git --org "Your Org"
agentscan readers add --name "Your Name" --email you@example.com --key age1yourpublickey --scope all
```

That creates the vault's `all` key and gives you a copy locked to your own key. `--scope` is `all` or a comma-separated list of teams, for a lead who should read one team only.

**Adding another manager later is one command, and it works immediately.** The new reader runs `readers keygen` and sends you the public key. You, or anyone who already reads the vault, run:

```bash
agentscan readers add --name "Mia Wu" --email mia@example.com --key age1miaspublickey --scope all
```

Mia can open everything at once, including what was published before she was added. Nobody on the team has to approve or publish again, and each person is told who was added. Removing a reader replaces the keys for what is published afterwards.

**Each engineer joins and shares.** `/agentscan setup`, then collect and analyze as above, then `/agentscan share`, which shows the plaintext and the readers and publishes only on a yes:

```bash
agentscan vault join --type git --url git@github.com:your-org/agentscan-vault.git
agentscan share build
agentscan share show               # exactly what would leave the machine, and who can open it
agentscan share publish --yes
```

**Readers read** with `/agentscan sync`, `/agentscan report` and `/agentscan dashboard`.

If you own the vault, read [the admin guide](docs/admin.md) before inviting people: it covers team scopes, removing a reader, signed key changes and how to protect the repository. [The team guide](docs/team-guide.md) walks an engineer and a reader through their first run, with example output.

## Privacy in one minute

- **Stays on your laptop:** your sessions, prompt text, file paths, your private reports, and any episode marked sensitive.
- **Goes to the vault, encrypted:** per piece of work, a one-line objective, a short summary and counts (minutes, prompts, tool calls, tokens), plus a monthly summary and the names of the tools, skills and MCP servers you use.
- **Visible to everyone with access to the repository:** the roster, the readers list, and that you published, when and roughly how much.
- **Who can read:** the readers who hold the vault's keys. `share show` lists them by name before every publish. The vault's owners can add a reader without asking you, that reader can open what you already published, and you are told.
- **When a key is replaced:** the new key must be signed by the old one, which only its holders can do. Your tool checks that and tells you. A key that is not signed, such as one pushed by someone who holds no key, is never used for you until you confirm it yourself.
- **The automatic-mode trade:** with automatic sharing on, the privacy gate still checks every publish, but nobody reads the text before it goes.

[Privacy](docs/privacy.md) has the full page: every field, the gate's rules and the limits.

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

agentscan is a set of agent skills plus small Python scripts. You type a mode, your coding agent follows that mode's instructions in `modes/`, and the scripts do the counting, redaction, validation and encryption. Judgment (what an episode was about, what is sensitive) belongs to the agent, and arithmetic belongs to the scripts, so every number in a report comes from script output. The vault is plain JSON files in a folder or a git repository, where each person writes only their own folder, `people/<you>/`, and a publish is one commit. Readers pull the repository, decrypt what their key opens into a local cache, and build reports and the dashboard from that.

## Supported tools

The collector reads Claude Code, Claude Cowork, OpenAI Codex CLI, Gemini CLI, Cursor, GitHub Copilot, Kiro, OpenCode, Cline, Roo Code, Kilo Code, Kilo CLI, Qwen Code, Google Antigravity, Amp, Factory Droid and Goose. [Supported tools](docs/supported-tools.md) has the full table: what is read, which tools automatic mode can hook, and how far each was verified.

## Status

Early, and honest about it. Every mode is built and the suite of over 600 tests passes on Python 3.9 and 3.13. All of it has run only against synthetic fixtures, stand-in coding agents and local git repositories: no collector format, session hook or GitHub vault has been confirmed on a real team's machines yet. Windows is unsupported. [Status and roadmap](docs/status.md) has the details and the places where an early user can help most.

## Documentation

| Guide | What it covers |
| --- | --- |
| [Team guide](docs/team-guide.md) | An engineer's first share and a reader's first sync, report and dashboard, with example output |
| [Admin guide](docs/admin.md) | Owning a vault: readers and scopes, adding and removing readers, key rotation, signed key changes, protecting the repository, the audit log, compacting the history |
| [Privacy](docs/privacy.md) | What stays local, every field that is shared, who can read, the privacy gate, team reports |
| [Automatic mode](docs/automatic-mode.md) | Set it up once: what runs when, what it costs, the safeguards, notices, turning it off |
| [Supported tools](docs/supported-tools.md) | Every tool the collector reads, which have hooks, and what is not read |
| [Install](docs/install.md) | The installer, the plugin and the clone route, where each agent finds the skill, updating and uninstalling |
| [Modes](docs/modes.md) | Every `/agentscan` mode and how to run one in each agent |
| [Status and roadmap](docs/status.md) | What is tested, the known limits, and what comes next |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to help, how to run the tests, the development rules |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | What may live in each layer (repository, laptop, vault) and what enforces it |
| [SECURITY.md](SECURITY.md) | How to report a privacy or security problem |
| [docs/SPEC.md](docs/SPEC.md) | The technical contract: every command, flag, output, exit code and record shape |
| [docs/HOOKS.md](docs/HOOKS.md) | The session hook and unattended command for each tool, with sources |
| [docs/PLAN.md](docs/PLAN.md) | The design, the vault layout and the build phases |

## Credits

- The skills-first structure follows [career-ops](https://github.com/santifer/career-ops) by santifer.
- The vault backends follow [sx](https://github.com/sleuth-io/sx) by Sleuth.
- The session-store formats for most tools were worked out from the parsers in [CodeBurn](https://github.com/getagentseal/codeburn).

## License

[Apache-2.0](LICENSE)
