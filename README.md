# agentscan

agentscan shows how you and your team work with AI coding agents. It reads the session logs your agents already keep on your machine, analyzes them locally, and lets you publish a redacted summary to a shared vault that only named readers can decrypt. There is no server.

It is a set of agent skills plus small Python scripts. You run it from inside the coding agent you already use: you type a mode (`setup`, `collect`, `analyze`, ...), the agent follows that mode's instructions in `modes/`, and the scripts do the counting, redaction, validation and encryption.

## Privacy model

**What leaves your laptop.** Nothing, until you run `share` and say yes, or until you turn on automatic sharing yourself (see "Set it up once"). Collected sessions, prompt text and the full analysis stay under `~/.agentscan/` (or `AGENTSCAN_HOME`). When you share, the vault receives:

- episodes: a one-line objective and a short summary that the analysis wrote for a manager to read, plus counts (minutes, prompts, tool calls, tokens), the tool used, and the names of skills and MCP servers;
- a monthly summary of those counts and your habits;
- which tools were scanned over which dates, and the names of your installed skills, commands, agents and MCP servers.

It never receives prompt text, file paths, or episodes marked sensitive. Project and ticket names are left out unless you and the vault both turn them on. Before every publish a validator checks the files for secrets, email addresses and paths. You then read the exact plaintext and the list of readers and say yes, unless you have turned on automatic sharing: then the same validator still runs every time, and a finding or a change to the readers list stops the publish and waits for you.

**Who can read it.** The people listed in the vault's `readers.json`, each with a scope: everyone, or named teams. Your files are encrypted with [age](https://age-encryption.org) to the readers whose scope covers you. The list is pinned on your machine; if it changes, the next publish stops and shows you the difference.

**What teammates can still see.** A team vault is one private git repository, and git has no per-folder read permission. Everyone with access can see that you published, when, for which months, and roughly how much (file sizes and commit history). They hold your ciphertext but cannot open it. Two limits to know about: removing a reader protects new records only, and a leaked reader key exposes everything encrypted to it up to that point, to anyone with a clone.

The full boundary is in [DATA_CONTRACT.md](DATA_CONTRACT.md).

## Requirements

- Python 3.9 or newer. Standard library only; nothing to `pip install`.
- [age](https://github.com/FiloSottile/age) (the package provides `age` and `age-keygen`), needed to share or to read.
- git, needed for a team vault and for `update`.
- A coding agent that can read files and run shell commands.
- macOS or Linux. See [Status](#status).

## Install

Clone it somewhere outside your projects:

```bash
git clone https://github.com/detkin/agentscan.git
cd agentscan
python3 scripts/agentscan.py doctor
```

**Claude Code.** Open Claude Code in the clone. The skill is there as `/agentscan <mode>` with nothing to install: `.claude/skills/agentscan` is a link to the router in `.agents/skills/agentscan`, and Claude Code picks up project skills from `.claude/skills/`. This is also the session to use for the `update` and `schedule` modes, which act on the clone itself.

To have the skill in every project instead, add the clone as a plugin from inside Claude Code:

```text
/plugin marketplace add /absolute/path/to/agentscan
/plugin install agentscan@agentscan
```

The skill is then `/agentscan:agentscan <mode>`. Claude Code copies an installed plugin into its own cache, so a plugin session runs that copy, not your clone.

**Other agents** (Codex, Gemini CLI, Cursor, OpenCode and others). Open the agent in the clone. `AGENTS.md` is the entry point, and the router is `.agents/skills/agentscan/SKILL.md`. Agents that discover skills under `.agents/skills/` offer `agentscan` directly; with any other, ask it to follow that file with the mode you want.

In the rest of this file, "run the `x` mode" means `/agentscan x` in the clone (`/agentscan:agentscan x` with the plugin), or asking your agent for it.

## Five minutes, one person

1. **`setup`**. Asks for your email, name, role and teams, and creates a vault. For one person that is a local folder:

   ```bash
   python3 scripts/agentscan.py config set --email you@example.com --name "Your Name" --role engineer --team platform
   python3 scripts/agentscan.py vault init --type path --url /absolute/path/agentscan-vault --org Personal
   ```

2. **`collect`**. Reads the last 30 days of sessions, strips secrets and email addresses, and writes one file per session under `~/.agentscan/local/threads/`.

   ```bash
   python3 scripts/agentscan.py collect --days 30
   ```

3. **`analyze`**. This one is the agent's work, not a script: it reads the collected sessions in batches, splits them into episodes, marks anything personal as sensitive and writes a short narrative. Scripts then compute the numbers (`episodes build`, `summary build --period YYYY-MM`).

4. **`me`**. Your private report: what you worked on, how, which habits show up, and what to try next. It stays on your machine.

## Set it up once

Running those modes again every week gets old. The `setup` mode asks once whether agentscan should keep the data flowing by itself, and the `auto` mode changes the answer later. There are three choices: full automatic (collect, analyze, share), collect and analyze only (you still approve each publish), or off.

```bash
python3 scripts/agentscan.py auto enable --share off --analyze on --dry-run   # show every file it would touch
python3 scripts/agentscan.py auto enable --share off --analyze on
python3 scripts/agentscan.py auto status
python3 scripts/agentscan.py auto disable
```

What turning it on does:

- It adds a hook to each coding agent on the machine that has a documented user-level hook (Claude Code, Codex CLI, Gemini CLI, Cursor, GitHub Copilot CLI, Kiro, Qwen Code, Antigravity), so a tick starts when a session ends. It also turns the one scheduled entry (launchd or cron) into an hourly tick, which covers every other tool and any hook that did not fire. Existing settings are kept, a backup is made before the first change, and `auto disable` removes exactly what was added. [docs/HOOKS.md](docs/HOOKS.md) lists what was checked for each tool.
- A tick collects. With `--analyze on` it then runs your coding agent in the background on new sessions, which uses your model quota without you watching. With `--share on` it publishes to the vault's readers without asking each time.
- The privacy gate runs before every automatic publish. A gate finding or a changed readers list stops publishing until you have dealt with it, and you are told at the start of your next session. Sensitive episodes never leave. With `--share on` nobody reads the plaintext before it goes: the agent's judgment of what is sensitive ("when unsure, sensitive") is what you are trusting.
- `auto log --publishes 5` shows what the last automatic publishes sent, and `share show` everything that is shared.

Without automatic mode, the `schedule` mode can still install a weekly collect. That one only collects: the next time you open a session the agent mentions that new data is waiting, and analysis and sharing remain yours to start.

## A team

One or more people act as **readers** (whoever writes the team report). Everyone else publishes.

**The first reader sets up the vault.**

1. Create an empty private repository that the whole team can push to.
2. Generate a reader key. The private key stays in `~/.agentscan/keys/`; back it up, because nothing can recover it.

   ```bash
   python3 scripts/agentscan.py readers keygen
   ```

3. Initialize the vault and add yourself as a reader, using the public key that `keygen` printed:

   ```bash
   python3 scripts/agentscan.py vault init --type git --url git@github.com:your-org/agentscan-vault.git --org "Your Org"
   python3 scripts/agentscan.py readers add --name "Your Name" --email you@example.com --key age1yourpublickey --scope all
   python3 scripts/agentscan.py readers confirm
   ```

   `--scope` is `all` or a comma-separated list of teams. A team-scoped reader can open only people on those teams.

4. Protect `readers.json`. Whoever can change that file decides who can read everyone's records. On GitHub, add a push ruleset that restricts changes to the paths `readers.json` and `.github/CODEOWNERS` to the vault's owners, and fill in the `.github/CODEOWNERS` template that `vault init` wrote. Do not use a blanket "require a pull request" rule: each person publishes by pushing to their own folder, and that rule would block them. Each person's local pin is a second guard, not a replacement for this one.

**Each engineer publishes.**

1. `setup`, choosing "my team already has a vault":

   ```bash
   python3 scripts/agentscan.py vault join --type git --url git@github.com:your-org/agentscan-vault.git
   ```

   It shows who the readers are and which of them can open your records, and pins that list.

2. `collect`, then `analyze`, as above.
3. `share`. It builds the shareable copy, runs the validator, shows you the plaintext and the readers, and publishes only on your yes:

   ```bash
   python3 scripts/agentscan.py share build
   python3 scripts/agentscan.py validate
   python3 scripts/agentscan.py share show
   python3 scripts/agentscan.py share publish --yes
   ```

   A publish is one commit: the files under `people/<you>/` and one line in the vault's audit log.

**A reader reads.**

1. `sync` pulls the vault and decrypts what your key opens into `~/.agentscan/cache/reader/`. It reports who has published, who has not, and whose records your key cannot open.
2. `report` writes a period report (coverage first, then work, distribution, adoption, habits, recommendations and caveats) and stores it encrypted in the vault. `compare`, `ask` and `trends` work over the same cache.
3. `dashboard` builds one static HTML file to browse in your own browser:

   ```bash
   python3 scripts/agentscan.py sync
   python3 scripts/agentscan.py report inputs --period 2026-11
   python3 scripts/agentscan.py dashboard build
   ```

   The dashboard file contains decrypted content. It is as sensitive as the cache it is written into: do not commit it or send it to anyone who is not a reader.

Reports describe; they do not grade. People are listed alphabetically, and no output ranks them.

## Supported tools

The collector reads local session stores for: Claude Code, Claude Cowork (the desktop app's agent), OpenAI Codex CLI, Gemini CLI, Cursor (editor agent and CLI), GitHub Copilot (CLI and VS Code agent), Kiro, OpenCode, Cline, Roo Code and Kilo Code (extensions), Kilo CLI, Qwen Code, Google Antigravity, Amp, Factory Droid and Goose.

```bash
python3 scripts/agentscan.py collect --list-sources
```

Token counts are recorded for Claude Code and Codex only. Elsewhere a zero means "not recorded".

Not read:

- Windsurf's own Cascade history, which is encrypted on disk (Cline or Roo Code running inside Windsurf are read).
- Aider, Zed's agent, Warp, Crush and JetBrains AI.
- Cloud agents that run on a vendor's servers, and AI chat in a browser. Their history is not on your disk.

## Status

Early. Every mode in the router table is built, and the test suite passes, but all of it has run only against synthetic fixtures.

- Tested on Linux with Python 3.9 and 3.13.
- The collector formats for Claude Code, Codex and Claude's desktop agent are the best understood. The formats for every other tool were written from a third-party parser's source and have not yet been run against real machines. If one of them gives empty or odd counts, please open an issue describing the shape of the store, never its contents.
- macOS scheduling (launchd) is covered by tests with the operating-system calls stubbed. It has not been run on a real Mac.
- Automatic mode is tested end to end with a stand-in for the coding agent and with fake home folders. The hook entries and the unattended command lines were written from each vendor's documentation (docs/HOOKS.md) and have not been run inside the real tools.
- The git vault is tested against local bare repositories. It has not been run against a real GitHub remote, and the push-ruleset advice above is untested by this project.
- Windows is unsupported: the git backend uses `fcntl` file locks, and scheduling covers launchd and cron only.
- A hosted vault backend is planned, not built.

`docs/PLAN.md` has the design and `docs/SPEC.md` the technical contract. Run the tests with `make test`.

## Credits

The skills-first structure follows [career-ops](https://github.com/santifer/career-ops). The vault backends follow [sx](https://github.com/sleuth-io/sx).

## License

Apache-2.0
