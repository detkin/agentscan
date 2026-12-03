# Status and roadmap

What has been tested, what has not, the known limits, and what comes next.

## Where things stand

agentscan is early. Every mode is built and the suite of over 600 tests passes, on Linux with Python 3.9 and 3.13. All of it has run only against synthetic fixtures, stand-in coding agents and local bare git repositories. Nothing on this list has been confirmed on a real team's machines yet.

## Where an early user can help most

- **Run it on your machine.** The collector formats for Claude Code, Codex and Claude's desktop agent are the best understood. The formats for every other tool came from a third-party parser's source and have not yet been run against real machines. If one gives empty or odd counts, please open an issue describing the shape of the store, never its contents.
- **Try automatic mode in a real tool.** It is tested end to end with a stand-in for the coding agent and with fake home folders. The hook entries and the unattended command lines were written from each vendor's documentation and have not been run inside the real tools.
- **Try it on a Mac.** macOS scheduling (launchd) is covered by tests with the operating-system calls stubbed. It has not been run on a real Mac.
- **Try the installer.** [The installer](install.md) was run on Linux under `dash`, from a local checkout and from a local git repository standing in for GitHub. It has not been run on a Mac or against the published address, and no real coding agent has loaded the skill from the user-level locations it writes. Those locations come from each vendor's documentation ([INSTALL-RESEARCH.md](INSTALL-RESEARCH.md)).
- **Try a real GitHub vault.** The git vault is tested against local bare repositories. It has not been run against a real GitHub remote, and the push ruleset advice in [the admin guide](admin.md#protect-the-vault-on-github) is untested by this project.

[CONTRIBUTING.md](../CONTRIBUTING.md) says how to report what you find without sharing any session data.

## Known limits

- Windows is unsupported: the git backend uses `fcntl` file locks, scheduling covers launchd and cron only, and the installer is a POSIX shell script that makes symbolic links.
- A coding agent that does not follow a linked skill folder will not show the skill until you run `agentscan install --copy`. Only Claude Code, Codex and Qwen Code document that they follow links.
- There is no hosted vault backend yet. A team vault is a git repository you host.
- Token counts exist for Claude Code and Codex only.
- When the only holder of a key loses it, `readers recover` keeps the vault usable, but what was encrypted to the lost key is unreadable until each person publishes again, and readers' own reports, facts and trends under that key are gone. [The admin guide](admin.md#recover-a-scope-whose-key-is-lost) has the steps. Keep two readers of `all`.
- A removed reader who kept a copy of the vault and their key can still read what was published before their removal. [The admin guide](admin.md#remove-a-reader) explains why.
- Under the default policy, whoever can push to the vault's `keys/` folder decides who can read future data. [Privacy](privacy.md#who-can-become-a-reader) and the admin guide say what to do about it.
- Under automatic sharing, nobody reads a summary before it is published. The privacy gate catches patterns, not meaning.

[DATA_CONTRACT.md](../DATA_CONTRACT.md) and [SECURITY.md](../SECURITY.md) list the accepted limits in full.

## Roadmap

- **Real-machine verification, tool by tool.** Run each collector format, hook and unattended command in the real tool and record what was confirmed.
- **Token data for more tools.** Today only Claude Code and Codex logs carry it.
- **A hosted vault backend** behind the same interface as the folder and git backends, for teams that do not want to run a repository.
- **Browser-chat capture**, for AI work that never touches a local agent.
- **Windows.**

[docs/PLAN.md](PLAN.md) has the design, the build phases and the open decisions.

Next: [CONTRIBUTING.md](../CONTRIBUTING.md), for how to help and how to run the tests.
