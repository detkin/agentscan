# Mode: doctor

Checks that this machine is set up correctly. Changes nothing except creating the config file on first run. Run from `PROJECT_ROOT`.

## Run

- `python3 scripts/agentscan.py doctor --json`. Exit code 1 means at least one check failed; the JSON is still complete.
- Show every check as a row: name, status (`ok`, `warn`, `fail`), detail. Lead with the failures.

## What each check means and what to suggest

| Check | When it is not `ok` |
| --- | --- |
| `python` | Needs Python 3.9 or newer. |
| `config` | `config.json` is unreadable, or the data root is inside this repository (the message says which). Show the message. Do not rewrite the file; ask the user. For a data root inside the repository the fix is to point `AGENTSCAN_HOME` at a folder outside it; every other command refuses to run until then. |
| `binary:age`, `binary:age-keygen` | Install `age` (one package provides both). Needed to share or to read. |
| `binary:git` | Needed only for a git vault. A warning is fine for a path vault. |
| `identity` | Not set. Offer the `setup` mode. |
| `reader-key` | The key file is readable by other users. Tell the user to restrict it to themselves (`chmod 600`). Never open or print the file. |
| `vault` | `warn`: none configured, offer `setup`. `fail`: unreachable or not initialized, or a folder vault that sits inside this repository (refused). Show the message; common causes are no network, no access to the repository, or a moved folder. |
| `readers-pin` | The vault's readers list is not the one the user confirmed. Offer the `readers` mode, section "Review a changed list". Do not confirm it from here. |
| `layers` | The data root and the vault overlap, or this repository sits inside the data root. Show the detail. The fix is to move the vault or set `AGENTSCAN_HOME` elsewhere; ask the user before moving anything. |

## Rules

- Report what the script says. Do not inspect the data root or the vault yourself to second-guess it.
- Do not fix anything without asking. Offer the mode that fixes it.
- If everything is `ok`, say so in one line.
