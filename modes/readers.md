# Mode: readers

Who can decrypt what. For readers (generate a key), for people who already read a vault (add or remove a reader, rotate a key), and for anyone whose tool is waiting for them to confirm a change. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

Work out which of the sections below the user wants. If unclear, start with "Show".

## How it works, in the words to use with a user

- People do not encrypt to readers. They encrypt to the vault's scope keys: one for `all`, one per team.
- A reader is someone who holds a scope key. The vault stores a copy of the key locked to each reader's own key.
- Only someone who already holds a scope key can give it to someone else. Nobody can give it to themselves.
- A new reader can open everything already published to that scope. People are not asked first. They are told.

## Show who can read what

- Run `readers list --json`.
- Show each reader: name, email, scopes (`all`, or teams). Show `scopes`: each scope's current generation and `holders`. `held_through_all` means every reader of `all` holds that team key too.
- Show `readers_who_can_read_you` as "these people can open what you publish".
- If `listed_without_key` is not empty, say so plainly: that person is named in `readers.json` and holds no key, so they cannot read. If a scope has `unlisted_holders`, say that a key file exists for someone who is not in the list and that the vault owner should look at it.
- If `pending_changes` is not empty, read each change to the user. That is news, not a request.
- If `pin` is `blocked` or `unconfirmed`, go to "Review a change that needs a confirmation" before anything else.
- If `history` has more than one generation of a scope, a key was rotated. Offer to show who did it and when (`created_by`, `committed_by`, `created`).

## Become a reader (generate a key)

- Run `readers keygen --json`. It creates `keys/reader.key` under the data root if absent and never overwrites one.
- Show the `public_key` (starts with `age1`). That is the only thing the user sends to someone who already reads the scope they need.
- Tell the user:
  - The private key stays on this machine. Never paste it into a chat, a commit or the vault. Never read or print the key file yourself.
  - Back it up somewhere private. Without it, nothing they were given can be opened, and nobody can recover it.
  - Once they are added they can read at once, history included. Run the sync mode.
  - The exception: if they are the first reader of a team that had no key before, each person on the team becomes readable at that person's next publish.

## Add a reader

The person running this must already read the scope they are giving: `all` to give `all` or any team, or that team. Giving a team its first key needs `all`. Ask for the new reader's name, email, age public key and scope.

- Scope is `all` (every person, and reports, facts and trends) or a comma-separated list of teams (only people on one of those teams).
- Before running anything, show the user exactly what will change: who is added, with which scope, and that this person will be able to decrypt those people's episodes, summaries, coverage and inventory **immediately, including everything already published**. Nobody in the vault is asked; each person is told at their next session. Wait for a yes.
- Run `readers add --name N --email E --key age1... --scope all|team1,team2 --json`. The command wraps the key, writes the audit line, commits and pushes.
- Read `created` and `notes` to the user. A scope in `created` had no key before: the people it covers start encrypting to it at their next publish, and are told (or, under the `confirm` policy, asked).
- If it stops with "only a current reader of ... can grant it" or "... can create one", that is the design, not a fault. Tell the user who holds the scope (`readers list`) and that one of them has to run the command.
- If it stops with "already a reader with a different key", the reader made a new key. Remove them first (that rotates), then add them again.
- If the push is refused because the path is protected, report git's message as is. Do not try another route.

To give teams a key before they have a reader of their own, so a team lead added later can read back to that day: `readers add-scope --scope team1,team2 --json`. Offer this when setting up a vault for a company with teams.

## Remove a reader

- Explain first, in these terms:
  - Their copies of the keys are deleted and every key they held is replaced by a new one (a rotation). A reader of `all` held every team key, so those are replaced too.
  - From each person's next publish on, their files are encrypted to the new keys, and the removed reader cannot open them.
  - What was published before the rotation stays readable to the removed reader if they kept a copy of the vault and their key. Removal cannot take that back.
  - Each person is told who rotated. Under the `confirm` policy their next publish waits until they confirm.
- Show who will be removed and wait for a yes.
- Run `readers remove --email E --json`. Show `rotated`.
- `--no-rotate` only when the user says the reader is leaving on good terms and they accept that this reader could go on reading new data for as long as they can fetch the vault. Say that sentence to them before using it.

## Rotate a key

`readers rotate --scope S --json` replaces one scope's key without removing anyone. Use it when a reader's machine or key may have been exposed. Rotating `all` also rotates the team keys. The same explanation as for a removal applies.

## Set the vault's policy for key changes

`vault policy --json` shows `readers_changes`. It decides what each person's tool does when a key is rotated or a team gets its first key:

- `notify` (the default): the tool accepts the new key, tells the person who changed it, when, and who holds it, and keeps publishing.
- `confirm`: the person's next publish stops until they have read the change and confirmed.

Adding a reader is never affected by this. Change it with `vault policy --readers-changes notify|confirm --json`, on the vault owner's say-so.

When the owner asks which to choose, tell them the trade without softening it: under `notify`, anyone who can push to the vault's `keys/` folder can make people encrypt future data to a key of their own. The tool makes that loud (a notice to every person, a failing `doctor` and unreadable people for the real readers) and cannot prevent it. So either restrict who can push to `readers.json` and `keys/` on the git host (`.github/CODEOWNERS` in the vault has the steps for GitHub), or use `confirm`.

## Review a change that needs a confirmation

When `pin` is `blocked` or `unconfirmed`, or a command stopped with exit code 2 and a message about keys:

- Run `readers list --json`. `pin_changes` lists what differs from what this user agreed to; `scopes` and `readers` are the vault now.
- Read each change to the user in full: which scope, from which generation to which, who made it (`by`, and that `by_source` `git author` is what the commit says about itself), when, and who holds the new key.
- A change of kind `replaced` means a public key changed without a new generation. The tool never does that. Say so, and say that someone edited the vault by hand.
- Ask whether the change is expected. Only on a clear yes run `readers confirm --json`.
- On a no, do not confirm and do not publish. Suggest the user ask the vault owner; the vault's `.agentscan/audit/` log and its git history name who made each change.

## Do not

- Do not edit `readers.json` or anything under `keys/` by hand or with git.
- Do not run `readers confirm` to make an error go away. The stop exists so a person looks at the change.
- Do not tell a user that nobody can be added without their approval. Readers can be added without it; say so.
- Do not describe a reader as able to see raw sessions or prompts. Those never leave each person's machine.
