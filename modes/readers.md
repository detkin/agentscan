# Mode: readers

Who can decrypt what. For readers (generate a key), for vault owners (add or remove a reader), and for anyone whose pinned readers list no longer matches the vault. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

Work out which of the sections below the user wants. If unclear, start with "Show".

## Show who can read what

- Run `readers list --json`.
- Show each reader: name, email, scope (`all`, or the teams). Show `readers_who_can_read_you` as "these people can open what you publish".
- If `pin_matches` is false, go to "Review a changed list" before anything else.

## Become a reader (generate a key)

- Run `readers keygen --json`. It creates `keys/reader.key` under the data root if absent and never overwrites one.
- Show the `public_key` (starts with `age1`). That is the only thing the user sends to the vault owner.
- Tell the user:
  - The private key stays on this machine. Never paste it into a chat, a commit or the vault. Never read or print the key file yourself.
  - Back it up somewhere private. Without it, nothing encrypted to it can be opened, and nobody can recover it.
  - They can read a person's records only after that person next publishes, because each person re-encrypts their own history.

## Add a reader

Needs push access to the vault. Ask for the reader's name, email, age public key and scope.

- Scope is `all` (every person) or a comma-separated list of teams (only people on one of those teams).
- Before running anything, show the user exactly what will change: who is added, with which scope, and that this person will be able to decrypt those people's episodes, summaries, coverage and inventory from their next publish on. A reader with scope `all` can also open reports, facts and trends. Wait for a yes.
- Run `readers add --name N --email E --key age1... --scope all|team1,team2 --json`. The command validates, writes the audit line, commits and pushes.
- An existing reader with the same email is replaced. Say so if that is what happened.
- Then show the resulting list and, on a yes, run `readers confirm --json` so this user's own pin matches.
- Tell the user that everyone else will be stopped at their next publish and shown the change. That is intended.
- If the push is refused because the file is protected, report git's message as is. Do not try another route.

## Remove a reader

- Explain first: removal protects new records only. Everything already in the repository history stays readable by the removed key, for anyone who holds a clone and that key.
- Show who will be removed and wait for a yes.
- Run `readers remove --email E --json`, then show the list and offer `readers confirm`.

## Review a changed list

When `pin_matches` is false, or a command stopped with exit code 2 and a readers message:

- Run `readers list --json`. `confirmed_readers` is the list this user last agreed to (null when it was never recorded on this machine); `readers` is the list in the vault now.
- Show the difference by email: added, removed, and changed scope or key. A changed key for the same email deserves the same attention as a new reader.
- Ask whether the change is expected. Only on a clear yes run `readers confirm --json`.
- On a no, do not confirm and do not publish. Suggest the user ask the vault owner; the vault's `.agentscan/audit/` log names who made each change.

## Do not

- Do not edit `readers.json` by hand or with git.
- Do not run `readers confirm` to make an error go away. The stop exists so a person looks at the list.
- Do not describe a reader as able to see raw sessions or prompts. Those never leave each person's machine.
