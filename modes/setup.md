# Mode: setup

For everyone, once per machine. Sets the profile and sharing preference, creates or joins a vault, shows who can read it, and asks once whether the data should keep flowing on its own from here on. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## 1. Check the machine

- Run `doctor --json`. If a `binary:*` check is `fail`, tell the user what to install (`age` ships `age-keygen`; `git` is only needed for a team vault; `binary:ssh-keygen` needs OpenSSH 8.1 or newer, which checks that a new vault key is signed by the old one) and stop until it passes.
- `warn` on `identity` and `vault` is expected before setup.

## 2. Profile

- Run `config show --json`. If `identity.email` is already set, show the identity and ask whether to keep it.
- Otherwise ask for: work email, name, role, and the teams they are on (team names decide which team keys their files are encrypted to, and so which team-scoped readers can open them: use the names the rest of the team uses).
- Team names are stored in one spelling: lowercase, with a hyphen for each run of spaces. `Platform` and `platform` are one team; `Data Platform` is stored as `data-platform`. When `team_renames` in the output is not empty, tell the user how each name was stored. A name with other characters than letters, digits, `-` and `_`, and the name `all`, are refused with exit 1: ask for another.
- Tell the user the email becomes their folder name in the vault (`ann.lee@example.com` becomes `ann-lee-example-com`) and cannot change after a vault is configured.
- Run `config set --email E --name N --role R --team T1 T2 --json`.

## 3. Sharing preference

Project and ticket names are left out of everything shared unless two switches are both on:

| Switch | Command | Whose decision |
| --- | --- | --- |
| The vault's policy | `vault policy --share-projects on --json` | Whoever owns the vault, for everyone in it. Off in every new vault. |
| The person's own setting | `config set --share-projects on --json` | Each person, for their own records. Off by default. |

- Ask the user once about their own setting, default off. Run `config set --share-projects on` only on a clear yes.
- Do not run `vault policy --share-projects on` for someone who is joining a vault. It changes what the whole team may share, it is recorded in the vault's audit log under their name, and it is the owner's call. Run it only when the user is the vault's owner and asks for it.
- The vault does not exist yet at this step. After step 4, `vault policy --json` shows both switches and `projects_shared`, which is true only when both are on. If the user turned their own setting on and the policy is off, say so: their names stay out until the owner turns the policy on.
- Turning either switch off takes the names out of the person's files at their next publish. Earlier versions stay in a git vault's history.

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
  - Read them the `Protect readers.json and keys/` line the command printed, and say why: only readers ever write to those two places, and under the vault's default policy whoever can push a change to `keys/` decides who can read what people publish from then on. `.github/CODEOWNERS` in the vault has the steps for a GitHub push ruleset. Never change repository settings yourself.
  - If `default_branch_problem` in the output is not empty, read it to the user as it is. The repository was created with a default branch other than `main`; the text has the command for a server they manage, or says to set the default branch to `main` at their hosting service. Do not run it for them and do not change the repository.
  - The vault has no readers yet, and a git vault refuses a publish with no reader. The first reader creates the vault's `all` key: `readers keygen`, then `readers add --scope all` for themselves (the `readers` mode). If the first reader is someone else, only that person can add further readers afterwards. Say so.
  - A vault with one reader of `all` depends on one key file. Tell the owner to add a second reader of `all` soon and to back up `keys/reader.key`; `doctor` and `readers list` warn until they do.
  - If the company has teams whose leads will read later, offer `readers add-scope --scope team1,team2` once the `all` key exists, so those leads can read back to this day when they are added.
  - Ask the owner once how key changes should reach people: `notify` (the default: a rotated key is accepted and every person is told who rotated it) or `confirm` (every person's next publish waits until they confirm). Set it with `vault policy --readers-changes notify|confirm`. `modes/readers.md` has the trade to explain. Adding a reader never asks anyone under either.
- If `vault init` reports `"created": false`, the vault already existed. Show its `readers` and treat it like a join: the user confirms in the `readers` mode before sharing anything. If it reports `"legacy_readers": true`, a reader has to run `readers migrate` first.

## 5. Show who can read

After `vault join`, show the user, from the command's JSON:

- every reader: name, email, scopes (`all` or team names);
- `readers_who_can_read_you`: the readers who hold a key this user's files are encrypted to;
- `readers_changes`: the vault's policy for key changes.

`vault init` on a vault that already has readers returns `readers` but not `readers_who_can_read_you`, and it pins nothing. Run `readers list --json` to get both, and go to the `readers` mode ("Review a change that needs a confirmation").

After a join, say these things plainly, in this order:

- These are the people who can open what you publish today.
- The vault's owners can add a reader later without asking you. A new reader can open everything you have published, not only what comes after. `share show` always lists who can read. How soon you hear about a change depends on step 6: with a session-start hook, at the start of your next coding-agent session; with no hook, at your next `share show`, publish, or run of any agentscan mode.
- If a reader is removed, the keys are replaced. Your tool checks that the new key is signed with the old one, which only someone who held the old key can do, and tells you who did it. With `readers_changes` `confirm`, your next publish waits until you have looked.
- A new key that is not signed by the old one is never accepted for you. Your tool stops, says so, and waits for your confirmation, whatever the policy. Do not confirm such a change until the vault's owner has told you it was meant.
- The keys you are shown now are the starting point: your tool takes them as they are, and checks every later change against them.
- If a key is ever lost and replaced without the old one (`readers recover`), your tool always waits for your confirmation, whatever the policy, and tells you who did it.

Also from the join output:

- `teams` is how the user's team names were stored. If `team_renames` is not empty, say how each name was stored.
- Read out each line of `team_notes`. One says a team of theirs has no key while other teams do: they are then readable only through `all`, and a reader of that team would not see them. Another says their team's name is one or two characters away from a team that has a key: ask whether it is a misspelling, and if so fix it with `config set --team ...` and run `vault join` again.

Ask whether the readers are who they expected. If not, tell them not to run `share` and to raise it with the vault's owner.

## 6. Automatic mode: ask once

A user should only have to set this up once. Ask now, after the vault is joined and the readers are confirmed, whether agentscan should keep their data flowing without them running anything. `modes/auto.md` has the detail; this step is the question.

Explain in plain words, all of it, before asking:

- **It collects** after a coding-agent session ends and once an hour. Raw sessions and prompt text stay on this machine.
- **It analyzes** new sessions by running their coding agent in the background. That uses their model quota or tokens without them watching.
- **It publishes on its own** to the named readers, after the same privacy gate. List the readers by name and email, from `readers_who_can_read_you` in `readers list --json`.
- **Readers can be added without asking them.** A new reader can open what they already published. They are told at their next session start, by the hook this installs.
- **What gets stopped waits for them.** Anything the gate finds stops publishing. So does a replaced key when the vault's policy is `confirm`. A stop is shown to them at their next session.
- **Sensitive sessions are held back by the agent's judgment**, with "when unsure, sensitive". Nobody reviews each publish, so they are trusting that judgment.
- **Teammates can see that they publish, and when.** Not what.
- **How to turn it off:** `auto disable`. **How to see what was sent:** `share show`, `auto log`.

Then offer four choices and record the answer with the command:

| Choice | Command |
| --- | --- |
| Full automatic: collect, analyze, share | `auto enable --share on --analyze on --json` |
| Collect and analyze only: they still read `share show` and approve each publish | `auto enable --share off --analyze on --json` |
| Off, but tell me at session start when who can read my data changes. This is what "off" means unless they say otherwise | `auto enable --notices-only --json` |
| Off, with no hooks at all | nothing (`auto disable --json` if anything was installed) |

What "off, but tell me" installs, to say before running it: one session-start entry in the settings of each coding agent that can show a hook's line. It runs `auto notice`, which looks at the vault at most once an hour, takes a few seconds at most, stays silent when offline, and prints one line when a reader was added or removed or a key changed. It installs no session-end entry and no hourly job. Nothing is collected, analyzed or published. `auto disable` removes it.

When the user says "off", install the third choice after telling them what it adds, unless they decline hooks. If they decline, install nothing and say truthfully where they will hear about a change of readers: at their next `share show`, their next publish, or the next time they run any agentscan mode, because the router's Session start step runs `auto notice`. Not at session start.

- Before any `auto enable`, run the same command with `--dry-run` and show `changes` and, for the first two choices, `schedule.entry`: the exact entries it would add to their coding agents' settings and to their crontab or LaunchAgents folder. Then run it for real on a clear yes.
- `auto enable --notices-only` exits 1 when no session-start hook could be installed (no coding agent with a hook mechanism that can show a line, such as a machine with only Cursor). Read out the `warnings` and say the same thing as for "no hooks at all".
- After either of the first two, read `fallback` in the result. `unavailable` means the hourly job could not be installed (`fallback_reason` says why, for example no `crontab` command). Read out each line of `warnings`: sessions in tools without a hook are then not collected until the user runs `auto run` or `collect`. The command exits 1, and turns nothing on, only when no hook could be installed either.
- "Full automatic" needs keys the user's tool accepts (nothing waiting for `readers confirm`) and at least one reader who covers them. If the vault has no reader yet (a new team vault), offer "collect and analyze only" now and say sharing can be turned on later in the `auto` mode.
- `--share on` is the user's standing consent to publish without review. Pass it only on an explicit choice of "full automatic", never on "sure, set it up".
- Relay each `note` in `changes`. Codex runs the new hook only after the user has trusted it with `/hooks` inside Codex. A change with `"action": "refused"` was not made; the note has the text to add by hand.
- If `harness_used` is null, no coding agent with an unattended mode was found on PATH: collecting works, analysis is skipped until one is installed. Say so.

## 7. Finish

- Run `vault status --json` and `doctor --json`. Show the org, the roster size, the readers, the scope keys with who holds each, and that `pin` is `match`. `not_published` in `vault status` lists every roster member with nothing in the vault, readers included: do not present a reader, or the user who has just joined, as a gap. Every doctor check should be `ok`.
- Tell the user what comes next. With automatic mode on: nothing; the first tick runs after their next session or within the hour, and `auto status` shows it. With it off: `collect`, then `analyze`. Check the router table for which modes are built; do not promise one that is still planned.
- If the user owns the vault and wants the whole team's episodes to group under the same names, offer `vault work-types --set "A,B,C" --json`: the analysis then uses exactly those labels plus "Other". `vault work-types --json` shows the list.

## Do not

- Do not edit `config.json`, `readers.json`, `agentscan.json` or anything in the vault by hand. The CLI validates, writes the audit line and commits.
- Do not run `readers confirm` in this mode without the user having seen the readers and what changed.
- Do not tell a user that readers cannot be added without their approval. They can; the user is told.
- Do not turn automatic mode on without the explanation in step 6 and a clear choice. Skipping the question is fine; answering it for the user is not.
