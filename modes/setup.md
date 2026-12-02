# Mode: setup

For everyone, once per machine. Sets the profile and sharing preference, creates or joins a vault, and pins the readers list. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## 1. Check the machine

- Run `doctor --json`. If a `binary:*` check is `fail`, tell the user what to install (`age` ships `age-keygen`; `git` is only needed for a team vault) and stop until it passes.
- `warn` on `identity` and `vault` is expected before setup.

## 2. Profile

- Run `config show --json`. If `identity.email` is already set, show the identity and ask whether to keep it.
- Otherwise ask for: work email, name, role, and the teams they are on (team names decide which team-scoped readers can open their files, so use the names the rest of the team uses).
- Tell the user the email becomes their folder name in the vault (`ann.lee@example.com` becomes `ann-lee-example-com`) and cannot change after a vault is configured.
- Run `config set --email E --name N --role R --team T1 T2 --json`.

## 3. Sharing preference

- Project and ticket names are left out of everything shared unless the user turns them on here and the vault's policy allows it too.
- Ask once, default off. Run `config set --share-projects on` only on a clear yes.

## 4. Vault

Ask which of these applies. Do not guess.

| Situation | Command |
| --- | --- |
| Only me, on this machine | `vault init --type path --url /absolute/folder --org NAME --json` |
| I am starting a team vault | `vault init --type git --url REPO_URL --org NAME --json` |
| My team already has a vault | `vault join --type git --url REPO_URL --json` (or `--type path` for a shared folder) |

- A path vault must be an absolute folder outside this repository and outside the data root (`~/.agentscan`). A folder inside this repository is refused with exit code 1; a folder inside the data root is accepted and then failed by `doctor`.
- A git vault must be a private repository the user can push to. For `vault init` it may be empty. Never create the repository or change its settings yourself; ask the user to.
- After `vault init` on a git vault, tell the user:
  - `.github/CODEOWNERS` was written as a commented template. An owner has to put a GitHub username or team on the `/readers.json` line and add a rule protecting that file. Until then anyone who can push can change who reads the vault, and the only guard is each person's pin.
  - The vault has no readers yet, and a git vault refuses a publish with no reader. Offer the `readers` mode next.
- If `vault init` reports `"created": false`, the vault already existed. Show its `readers` and treat it like a join: the user confirms the list in the `readers` mode before sharing anything.

## 5. Show who can read

After `vault join`, show the user, from the command's JSON:

- every reader: name, email, scope (`all` or the team list);
- `readers_who_can_read_you`: the readers whose scope covers this user's teams.

`vault init` on a vault that already has readers returns `readers` but not `readers_who_can_read_you`, and it does not pin the list. Run `readers list --json` to get both lists, and go to the `readers` mode ("Review a changed list") for the confirmation.

After a join, say plainly that joining pinned this list, and that agentscan will stop and ask again if it ever changes. Ask whether the list is what they expected. If it is not, tell them not to run `share` and to raise it with the vault's owner.

## 6. Finish

- Run `vault status --json` and `doctor --json`. Show the org, the roster size, the readers, and that the pin matches. Every doctor check should be `ok`.
- Tell the user what comes next: `collect`, then `analyze`. Check the router table for which modes are built; do not promise one that is still planned.

## Do not

- Do not edit `config.json`, `readers.json`, `agentscan.json` or anything in the vault by hand. The CLI validates, writes the audit line and commits.
- Do not run `readers confirm` in this mode without the user having seen the list.
