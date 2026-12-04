# Install

Three ways to get agentscan onto a machine, where each one puts things, and how to update and remove it.

The installer is the route for people who use agentscan. The Claude Code plugin and a clone both still work, and both lead back to the installer once you want hooks or updates, for one reason: automatic mode and the scheduled job record the absolute path of the scripts, so the code has to live at a path that stays the same from one update to the next.

## Route 1: the installer

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
```

Then open your coding agent in any project and type `/agentscan setup` (or ask the agent to use the agentscan skill).

You need macOS or Linux, git, and Python 3.9 or newer. The script checks for both and stops with a message when one is missing. It never uses sudo. To read it before running it, download it first:

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh -o install.sh
less install.sh
sh install.sh
```

What it does, in order:

1. Clones the repository into the app directory, `~/.local/share/agentscan/app`. If a copy is already there, it fast-forwards it. A copy with local changes is left alone and the script stops.
2. Makes the skill visible, at user level, to every coding agent it finds on the machine (the table below). An agent whose folder does not exist is not installed, and nothing is written for it.
3. Writes a launcher, `~/.local/bin/agentscan`, so that `agentscan doctor` works from any folder.
4. Prints everything it created. The same list is kept in `~/.local/share/agentscan/install.json`.

It does not install `age` or `ssh-keygen`, but it checks for both and, when one is missing, prints the command that installs it on your machine (`brew install age`, `sudo dnf install age`, and so on). It needs age 1.3 or newer, which opens the post-quantum keys (`age1pq1...`) current age makes, and says so when the age it finds is older; Debian and Ubuntu ship an older age, so on those install a release from https://github.com/FiloSottile/age/releases. Both are needed only to publish to or read a vault; collecting and analysing work without them. `doctor` checks the version too (`age-version`).

Options, all of them optional:

| Option | What it does |
| --- | --- |
| `--dir PATH` | Put the code somewhere else. `AGENTSCAN_APP` does the same. `XDG_DATA_HOME` is respected when neither is given |
| `--ref REF` | Install a branch or a tag instead of `main`. A tag pins the version: `update apply` only moves a branch |
| `--dry-run` | Say what would happen and change nothing |
| `--no-path` | Do not install the launcher. The skill links are still made |
| `--add-to-path` | Append one marked line to your shell's profile (see below) |
| `--agents a,b` | Only these agents, by short name (`claude`, `codex`, `cursor` and so on) |
| `--copy` | Copy the skill into every location instead of linking it |
| `--from PATH` | Install from a local checkout instead of GitHub. For contributors and tests |

With options, the piped form is `curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh -s -- --add-to-path`.

Running the installer again is safe. It updates the code, leaves existing links alone, and links any agent you installed in the meantime.

## Route 2: the Claude Code plugin

From inside Claude Code:

```text
/plugin marketplace add detkin/agentscan
/plugin install agentscan@agentscan
```

The skill is then `/agentscan:agentscan <mode>`. Every mode works. Claude Code keeps an installed plugin in its own cache, in a folder that is replaced whenever the plugin updates, so that copy cannot be the home of hooks. When no installed copy exists, the skill says so in one line on its first run, and `auto enable` and `schedule install` refuse with a message that points here. Run the installer once. From then on a plugin session uses the installed copy for everything, and you can keep or remove the plugin as you like.

## Route 3: a clone, for contributors

```bash
git clone https://github.com/detkin/agentscan.git && cd agentscan
claude        # or codex, gemini, or any agent that reads files and runs commands
```

Inside the clone the skill is found at project level and every command is `python3 scripts/agentscan.py ...`. Nothing is installed and nothing outside the clone is written, apart from your data root. This is the route for working on agentscan itself. To try the installer with your checkout, uncommitted files included:

```bash
sh install.sh --from . --dry-run
sh install.sh --from .
```

A clone and an installed copy can sit side by side. A session opened in the clone uses the clone, and every other project uses the installed copy.

## Teams that distribute skills with sx

A team that already manages skills with [sx](https://github.com/sleuth-io/sx) can publish the `agentscan` skill folder (`.agents/skills/agentscan`) to its vault like any other skill. What sx delivers is the router file alone, with none of the scripts. On its first run the router looks for an installed copy (`agentscan root`, then `install.json`), and when there is none it tells the person to run the installer above. After that the sx copy and the installer's own entries all lead to the same app directory. There is no sx-specific code in agentscan, and this path has not been tried with a real sx vault.

## Where things go

| What | Where | Notes |
| --- | --- | --- |
| The code (the app) | `~/.local/share/agentscan/app` | A git checkout. Holds no user data |
| The install record | `~/.local/share/agentscan/install.json` | Beside the app, never inside it, so the checkout stays clean |
| The launcher | `~/.local/bin/agentscan` | A five-line shell script |
| The skill | `~/.agents/skills/agentscan` and the per-agent folders below | Links into the app, or a copy for Cursor |
| Your data | `~/.agentscan` | Not created or touched by the installer. [DATA_CONTRACT.md](../DATA_CONTRACT.md) |

The app directory and the data root never contain each other. The installer refuses a `--dir` that would break that.

## Where each agent finds the skill

Most agents read the shared location `~/.agents/skills`. The installer writes one entry there and adds an entry in an agent's own folder only where the agent needs it.

| Agent | What the installer writes | How that was established |
| --- | --- | --- |
| Claude Code | Link in `~/.claude/skills` | Vendor docs. Claude Code does not read `~/.agents/skills` |
| OpenAI Codex CLI | Shared entry | Vendor docs. `~/.agents/skills` is its only user location |
| Gemini CLI | Shared entry | Vendor docs |
| Cursor | Shared entry, and a copy in `~/.cursor/skills` | Vendor forum posts. The docs page could not be opened |
| GitHub Copilot | Shared entry | Vendor docs |
| Kiro | Shared entry, and a link in `~/.kiro/skills` | Vendor docs. The IDE reads its own folder only |
| OpenCode | Shared entry | Vendor docs |
| Cline | Link in `~/.cline/skills` | Vendor docs |
| Roo Code | Link in `~/.roo/skills` | A third-party table. The vendor page could not be opened |
| Kilo Code | Shared entry | Vendor docs |
| Qwen Code | Shared entry | Vendor docs |
| Google Antigravity | Link in `~/.gemini/config/skills` | Vendor docs |
| Amp | Shared entry | Vendor docs |
| Goose | Shared entry | Vendor docs |
| Factory Droid | Link in `~/.factory/skills` | A third-party table. The vendor page could not be opened |

[INSTALL-RESEARCH.md](INSTALL-RESEARCH.md) has the sources, the date, and what could not be verified. Three points from it matter in practice:

- **Links.** Claude Code, Codex and Qwen Code document that they follow a linked skill folder. The others do not say. If an agent does not show the skill, run `agentscan install --copy` to replace every link with a copy, and please open an issue.
- **Existing skills are never replaced.** If a folder already holds an `agentscan` skill the installer did not create, it is left alone and reported.
- **Seeing the skill twice.** Some agents read both `~/.agents/skills` and another agent's folder. They should treat the two entries as one skill, because both carry the same name. This was not checked in each agent.

`agentscan install status` shows the state for each agent: linked, copied, stale (a copy older than the app), missing, foreign, or agent not installed.

## The agentscan command and PATH

`~/.local/bin` is on PATH on most Linux desktops and on few Macs. When it is not, the installer prints the one line to add, for your shell, and changes nothing. If you want it added for you:

```bash
sh install.sh --add-to-path
```

That appends exactly one line, ending in the comment `# added by agentscan install`, to `~/.zshrc` for zsh, `~/.bashrc` for bash on Linux, `~/.bash_profile` for bash on macOS, `~/.config/fish/config.fish` for fish, and `~/.profile` for anything else. Uninstalling removes that line and nothing else in the file.

Without the launcher, every command in the guides works as `python3 ~/.local/share/agentscan/app/scripts/agentscan.py ...`. The launcher runs the same file with the Python that installed it, and falls back to `python3` on PATH when that interpreter is gone.

## Updating

```bash
agentscan update check
agentscan update apply
```

Run through the launcher, these act on the app directory. `update apply` fast-forwards it, refreshes any copied skill, links agents that became supported, and runs `doctor`. Running the installer again does the same. Hooks and the scheduled job keep working across an update because their recorded path does not change. In a contributor's clone, `python3 scripts/agentscan.py update apply` acts on the clone, as before.

## If you started from a clone

Hooks and a scheduled job installed from a clone keep running the clone. The installer notices and says so, and it does not change them. To move them to the installed copy, keeping your automatic-mode choices as they are:

```bash
agentscan auto repair --dry-run
agentscan auto repair
```

## Uninstalling

```bash
agentscan uninstall --dry-run
agentscan uninstall
```

This removes exactly what `install.json` lists: the skill links and copies, the launcher, and the PATH line if one was added. It stops when hooks or a scheduled job still run this copy. Run `agentscan auto disable` first, or pass `--with-auto` to have that done for you.

Two things are left in place on purpose:

- **The app directory.** The command runs from inside it, so it prints the path and the `rm -rf` line for you to run.
- **Your data.** `~/.agentscan` is not touched. `agentscan uninstall --purge-data --yes-delete-my-data` deletes it too, and needs both flags.

## What is untested

- No real coding agent has loaded the user-level skill in this project's testing. The locations come from vendor documentation, and the tests check only that the links and copies are where that documentation says to put them.
- The `curl ... | sh` route was exercised with the script piped into `sh` and a local git repository in place of GitHub. It has not been run against the published address.
- The installer was run on Linux only, under `dash`. macOS and its `/bin/sh` are untested, as are zsh, bash and fish as login shells picking up the PATH line.
- The plugin and sx routes were tested with a copy of the repository placed in a folder shaped like a plugin cache. No real plugin install and no real sx vault was used.
- Windows is unsupported.

Next: [Modes](modes.md), for what each `/agentscan` mode does.
