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
| `binary:ssh-keygen` | `fail`: OpenSSH's `ssh-keygen` is missing, or older than 8.1 and cannot sign and verify (`-Y`). Install OpenSSH (`openssh-client` on Debian and Ubuntu, `openssh` with Homebrew; current macOS and Windows ship it). A person needs it when a key of their vault changes: without it their tool cannot check that the new key is signed by the old one, and stops until they install it or confirm by hand. A reader needs it for every key they make. Publishing with unchanged keys works without it. |
| `identity` | Not set. Offer the `setup` mode. |
| `reader-key` | The key file is readable by other users. Tell the user to restrict it to themselves (`chmod 600`). Never open or print the file. |
| `vault` | `warn`: none configured, offer `setup`. `fail`: unreachable or not initialized, or a folder vault that sits inside this repository (refused). Show the message; common causes are no network, no access to the repository, or a moved folder. |
| `readers-pin` | `fail`: the keys the user's files are encrypted to changed and the user has to confirm. Offer the `readers` mode, section "Review a change that needs a confirmation". Do not confirm it from here. `warn`: they changed and the vault's policy lets the change through at the next publish; read the detail to the user, it names who made the change and says that the new key is signed by the previous one. `warn` with "made before key changes were signed": nothing changed, and the pinned key of that scope cannot sign its successor, so the scope's next rotation is taken unchecked, once. A reader of the scope closes that with `readers rotate`; tell the user to ask the vault's owner, and do not rotate from here. |
| `scope-keys` | `fail`: a scope's current key has no holder, the user's own wrapped key does not open, a holder list does not verify, or a key generation is not signed by the one before it ("NOT SIGNED by generation N", "CLAIMS a signature ... that DOES NOT VERIFY") or is listed twice. Someone other than a reader changed `keys/` in the vault. Show the detail in full and tell the user to raise it with the vault's owner before anyone publishes more. A vault in the earlier format fails here too: a reader runs `readers migrate`. `warn`: a key file with no readers entry, or a readers entry with no key; show it. The lines after the checks list every key generation ever made and who made it. |
| `scope-holders` | `warn`: a scope has exactly one holder and is not held through `all`. If that one key file is lost, nothing published to the scope can be opened. Tell a reader of the scope to add a second reader (`readers` mode) and to back up their key. Never `fail`. |
| `team-names` | `warn`, one of two things. One of the user's own teams has no key while other teams have one: they are readable only through `all`, and a reader of `all` can give the team a key with `readers add-scope`. Or a team name on the roster is one or two characters away from a scope's name (`platfrom` beside `platform`): probably a typo, fixed by that person with `config set --team` and `vault join`. Read the detail out; do not rename anything yourself. |
| `layers` | The data root and the vault overlap, or this repository sits inside the data root. Show the detail. The fix is to move the vault or set `AGENTSCAN_HOME` elsewhere; ask the user before moving anything. |

## Rules

- Report what the script says. Do not inspect the data root or the vault yourself to second-guess it.
- Do not fix anything without asking. Offer the mode that fixes it.
- If everything is `ok`, say so in one line.
