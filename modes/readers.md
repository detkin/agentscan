# Mode: readers

Who can decrypt what. For readers (generate a key), for people who already read a vault (add or remove a reader, rotate a key), and for anyone whose tool is waiting for them to confirm a change. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`.

Work out which of the sections below the user wants. If unclear, start with "Show".

## How it works, in the words to use with a user

- People do not encrypt to readers. They encrypt to the vault's scope keys: one for `all`, one per team.
- A reader is someone who holds a scope key. The vault stores a copy of the key locked to each reader's own key.
- Only someone who already holds a scope key can give it to someone else. Nobody can give it to themselves.
- A new reader can open everything already published to that scope. People are not asked first. They are told.
- A new key for a scope is signed with the key it replaces, so each person's tool can check that it came from someone who held the old key. A key that is not signed is never accepted on a person's behalf: their tool stops and asks.

## Show who can read what

- Run `readers list --json`.
- Show each reader: name, email, scopes (`all`, or teams). Show `scopes`: each scope's current generation and `holders`. `held_through_all` means every reader of `all` holds that team key too.
- Show `readers_who_can_read_you` as "these people can open what you publish".
- If `single_holder` is not empty, say so plainly: each scope named there depends on one key file, and if that file is lost nothing published to the scope can be opened. Tell a reader of that scope to add a second reader (`readers add`) and to back up `keys/reader.key`.
- If `listed_without_key` is not empty, say so plainly: that person is named in `readers.json` and holds no key, so they cannot read. If a scope has `unlisted_holders`, say that a key file exists for someone who is not in the list and that the vault owner should look at it.
- If `pending_changes` is not empty, read each change to the user. That is news, not a request.
- If `pin` is `blocked` or `unconfirmed`, go to "Review a change that needs a confirmation" before anything else.
- If `history` has more than one generation of a scope, a key was rotated. Offer to show who did it and when (`created_by`, `committed_by`, `created`) and what the vault says signed it (`signed`).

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

- Scope is `all` (every person, and reports, facts and trends) or a comma-separated list of teams (only people on one of those teams). Team names are stored lowercase with a hyphen for spaces, so `Platform` is the scope `platform`; when the output says a name was stored differently from how it was typed, tell the user.
- Before running anything, show the user exactly what will change: who is added, with which scope, and that this person will be able to decrypt those people's episodes, summaries, coverage and inventory **immediately, including everything already published**. Nobody in the vault is asked. Each person is told: at their next session start when they have a session-start hook (the hook looks at the vault at most once an hour), otherwise at their next `share show`, publish or run of an agentscan mode. Wait for a yes.
- Run `readers add --name N --email E --key age1... --scope all|team1,team2 --json`. The command wraps the key, writes the audit line, commits and pushes.
- Read `created` and `notes` to the user. `notes` says who holds a new key: the user themselves when they added their own key, or only the reader they named. A scope in `created` had no key before: the people it covers start encrypting to it at their next publish, and are told (or, under the `confirm` policy, asked). "Immediately, including everything already published" does not hold for a scope in `created`:
  - a team's first key: that reader sees each person from the person's next publish;
  - an entry with `previous_generation`: the scope's earlier key was retired, and nothing published before opens with the new one until each person publishes again. Say this before anyone expects to read history.
- If it stops with "only a current reader of ... can grant it" or "... can create one", that is the design, not a fault. The message names who to ask (someone who reads that scope, or for a team also a reader of `all`). `readers list` shows who they are.
- If it stops with "already a reader with a different key", the reader made a new key. Remove them first (that rotates), then add them again.
- If the push is refused because the path is protected, report git's message as is. Do not try another route.

To give teams a key before they have a reader of their own, so a team lead added later can read back to that day: `readers add-scope --scope team1,team2 --json`. Offer this when setting up a vault for a company with teams.

### When a change blocks people (`--yes`)

`readers add-scope`, `readers rotate` and `readers remove` change keys people encrypt to. The result carries `impact`: `policy`, `people` (the roster members who encrypt to those keys, the user left out) and `blocked`. Under `notify` nobody is blocked and the command runs: the new key is signed with the old one, and people's tools check that and carry on. Under `confirm` every one of those people is stopped at their next publish until they run `readers confirm`, so the command exits 1 without changing anything, with the count and the list, unless `--yes` is given.

- Read the count and the names to the user. Ask whether those people know.
- Run the command again with `--yes` only on a clear yes to blocking them. Never add `--yes` on the first attempt.

## Remove a reader

- Explain first, in these terms:
  - Their copies of the keys are deleted and every key they held is replaced by a new one (a rotation). A reader of `all` held every team key, so those are replaced too.
  - From each person's next publish on, their files are encrypted to the new keys, and the removed reader cannot open them.
  - What was published before the rotation stays readable to the removed reader if they kept a copy of the vault and their key. Removal cannot take that back.
  - Each person is told who rotated. Under the `confirm` policy their next publish waits until they confirm.
- Show who will be removed and wait for a yes.
- Run `readers remove --email E --json`. Show `rotated`. Under `confirm` see "When a change blocks people".
- If it stops with "is the last reader of", do not reach for `--retire-scope`. Removing the last holder retires the key: nobody could open what is published to it, and a reader added later could not either, until each person publishes again. Tell the user to add the successor first (`readers add`) and remove this reader afterwards. Use `--retire-scope` only when the user has heard that and still wants the scope retired.
- `--no-rotate` only when the user says the reader is leaving on good terms and they accept that this reader could go on reading new data for as long as they can fetch the vault. Say that sentence to them before using it.

## Rotate a key

`readers rotate --scope S --json` replaces one scope's key without removing anyone. Use it when a reader's machine or key may have been exposed. Rotating `all` also rotates the team keys. The same explanation as for a removal applies. The command needs `ssh-keygen` (OpenSSH 8.1 or newer) because it signs the new key with the old one; exit 1 naming `ssh-keygen` means it has to be installed first.

When the output says "Signatures start now", the old key was made before agentscan signed key changes and could not sign this one. People's tools take that one step under the vault's policy. Tell the owner that this is the last unsigned step for that scope, and that `doctor` warned about it until now.

## Recover a scope whose key is lost

Only for this case: nobody can open the scope's current key any more, typically because the only reader of `all` lost their key file. If any holder still has their key, they add a reader or rotate instead.

- Say all of this first, and wait for a clear yes:
  - `readers recover` starts a new key without the old one. It needs no key, only push access, so anyone on the team could run it.
  - Everything encrypted to the lost key stays unreadable to every reader, the new one included. A person's files become readable again after that person publishes again from their own machine. Reports, facts and trends encrypted to the lost key do not come back.
  - Every person is stopped until they run `readers confirm`, under both policies, and is shown who ran the recovery and when. The user should tell the team it was them.
  - Readers listed for the scope lose that listing and have to be added again.
- The new holder is the user (they need `readers keygen` first) or someone they name with `--name`, `--email` and `--key`.
- Run `readers recover --scope S --accept-lost-history --json`. Without `--accept-lost-history` it exits 1 and changes nothing; never add that flag before the user has agreed to the points above.
- Read `recovered`, `dropped` and `notes` to the user (a note names each team scope that kept its key and the `readers rotate` a reader of that team has to run so readers of `all` hold it again), and `impact.people`: the people who now have to confirm.
- Then have them add a second reader of the scope at once.

If the command says the reader key on this machine opens the current key, or that a reader of `all` can still open it, nothing is lost: use "Add a reader" or "Rotate a key".

## Remove a person from the roster

`vault remove-person --email E --json` takes someone who left off the roster. `--delete-data` also removes their folder from the vault's tree.

- A current reader is refused: run "Remove a reader" first.
- Say before `--delete-data`: readers stop seeing the person after their next sync, and the repository's git history still holds the encrypted files. Wait for a yes.
- It does not revoke access. The vault's owner removes the person's access to the repository.

## Set the vault's policy for key changes

`vault policy --json` shows `readers_changes`. It decides what each person's tool does when a key is rotated or a team gets its first key, and the new key is signed by the one before it:

- `notify` (the default): the tool accepts the new key, tells the person who changed it, when, who holds it and that it was signed by the previous key, and keeps publishing.
- `confirm`: the person's next publish stops until they have read the change and confirmed.

Adding a reader is never affected by this. Change it with `vault policy --readers-changes notify|confirm --json`, on the vault owner's say-so.

A new key that is not signed by the previous one stops every person under both settings, so push access alone gets nobody future data. When the owner asks which to choose, tell them what is left without softening it: under `notify`, whoever holds the current key decides the next one, and that includes a reader who was just removed, kept their key and can still push. Such a person can sign a competing next key, and people whose tools have not yet seen the real one would accept it. So remove a reader's push access when you remove the reader, restrict who can push to `readers.json` and `keys/` on the git host (`.github/CODEOWNERS` in the vault has the steps for GitHub), or use `confirm`, where each person looks at every key change.

## Review a change that needs a confirmation

When `pin` is `blocked` or `unconfirmed`, or a command stopped with exit code 2 and a message about keys:

- Run `readers list --json`. `pin_changes` lists what differs from what this user agreed to; `scopes` and `readers` are the vault now.
- Read each change to the user in full: which scope, from which generation to which, who made it (`by`, and that `by_source` `git author` is what the commit says about itself), when, who holds the new key, and what the signature check found (`signature`).
- `signature` `verified` means the new key is signed by the key the user's tool had pinned (or, for a team's first key, by `all`): it was made by someone who held the old key. The stop is then the vault's `confirm` policy doing its job.
- `signature` `not-signed` means the new key is NOT signed by the previous key. Say that in those words, and read `signature_reason`. Someone who holds the old key and uses agentscan always produces a signature, so this key was added by someone without the old key, or by hand; push access is all that takes. Tell the user not to confirm until the vault's owner has told them, outside the vault (in person, by chat, by phone), that the change was meant and why it could not be signed. The one ordinary cause is an `all` key made again after the scope was retired (`after_retired`): nobody held the old key, and the owner will have said so.
- A `created` change with `signature` `not-signed` is a team key this user's tool was not encrypting to before. Ask whether they have just changed their own team. If yes, this is expected when that team's key is older than the `all` key their tool holds: run `vault join --type T --url U --json` with the vault's own type and URL (from `config show --json`), which shows who reads the team and takes its key. If no, someone gave their team a key that `all` did not sign: treat it as the case above.
- `signature` `fork` means a generation the user's tool accepted now shows a different key, or is listed twice. Two keys claim one place in the history. Do not confirm; the vault's owner has to say which is right. A change of kind `forked` stays blocked even after a confirm, until the vault is repaired.
- `signature` `unverifiable` means this machine has no `ssh-keygen`, or one older than OpenSSH 8.1, so the signature could not be checked. Help the user install OpenSSH (`doctor --json`, check `binary:ssh-keygen`) and run `readers list --json` again; with it installed a signed change goes through on its own under `notify`. Only if they cannot install it: they ask the vault's owner whether the change is theirs, and then confirm.
- `signature` `starts` means the old key was made before agentscan signed key changes. It is accepted under the policy this once, and later changes of that key must be signed.
- A change of kind `replaced` means a public key changed without a new generation. The tool never does that. Say so, and say that someone edited the vault by hand.
- A change of kind `recovered` means someone ran `readers recover`: the old key was declared lost and a new one started without it. It has no signature, because the key that would have signed it is the one that was lost. It always needs a confirmation, under both policies, because anyone with push access can run it. Tell the user to check with the vault's owner, outside the tool, that the key was lost and who recovered it. After they confirm, their next publish re-encrypts everything, and only then can readers open their files again.
- A `rotated` change with `after_retired` means the scope had no key for a while: what the user published before is not readable with the new key until their next publish.
- Ask whether the change is expected. Only on a clear yes run `readers confirm --json`.
- On a no, do not confirm and do not publish. Suggest the user ask the vault owner; the vault's `.agentscan/audit/` log and its git history name who made each change.

## Do not

- Do not edit `readers.json` or anything under `keys/` by hand or with git.
- Do not run `readers confirm` to make an error go away. The stop exists so a person looks at the change.
- Do not suggest confirming a change that is `not-signed` or a `fork` because the name in it looks familiar. The name comes from the commit, and anyone can write any name on a commit. Only word from the vault's owner, outside the vault, settles it.
- Do not tell a user that nobody can be added without their approval. Readers can be added without it; say so.
- Do not describe a reader as able to see raw sessions or prompts. Those never leave each person's machine.
