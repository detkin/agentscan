# Data contract

Three layers. The boundary between them is the main rule of this project. The system layer can be on a disk in two places, a contributor's clone and the installed app, and neither holds user data.

## 1. System layer (this repository)

`AGENTS.md`, `modes/`, `scripts/`, `schemas/`, `templates/`, `.agents/`, `.claude/` (a link to the skill in `.agents/`), `.claude-plugin/`, `install.sh`, docs. Updated by pulling the repository. Contains no user data.

### The installed app

`install.sh` puts a copy of this repository, as a git checkout, at one fixed place in the home folder so that hooks and the scheduled job can record a path that stays the same. That is a fourth place on a person's disk, beside a clone, the data root and a vault, and it belongs to the system layer:

| Path | What it is |
| --- | --- |
| `~/.local/share/agentscan/app/` | The code. `XDG_DATA_HOME`, `AGENTSCAN_APP` or the installer's `--dir` move it |
| `~/.local/share/agentscan/install.json` | What the installer created: the app path, the branch, when, each skill link or copy, the launcher, a PATH line if one was added. Paths on this machine only; no session data, no identity, no vault address |
| `~/.local/bin/agentscan` | A launcher that runs the app's `scripts/agentscan.py` |
| `~/.agents/skills/agentscan` and per-agent skill folders | Links into the app (a copy for an agent that does not follow links) |

None of these holds user data, and none of them is ever published. The app directory and the data root never contain each other: the installer and `agentscan.py install` both refuse that. `install` and `uninstall` do not read or write the data root. The one exception is `uninstall --purge-data --yes-delete-my-data`, which deletes it and needs both flags. A copy of the repository inside a coding agent's plugin cache is system layer too, and hooks are never pointed at it, because that folder is replaced on every plugin update.

## 2. Local layer (never shared)

Lives under the data root, `~/.agentscan/` by default (`AGENTSCAN_HOME` overrides it).

| Path | Holds |
| --- | --- |
| `config.json` | Profiles: vault type and location, identity, the scope keys the person agreed to encrypt to (`pinned_scopes`) and the policy for key changes they last agreed to, and the automatic-mode choices (`auto`): whether it is on, whether it may analyze, whether it may publish (the standing consent) and when that was given |
| `local/threads/` | Normalized, redacted sessions, including prompt text |
| `local/coverage.jsonl`, `local/inventory.json`, `local/batches/` | Scan windows; names of installed skills, commands, agents and MCP servers; analysis input regenerated from threads |
| `local/analysis/` | The analyze mode's judgments: episodes, including sensitive ones, and the per-month narrative |
| `local/episodes.jsonl`, `local/summaries/` | Episodes with computed numbers, including sensitive ones; per-month summaries |
| `local/reports/` | The person's private reports |
| `local/shared/` | Plaintext of exactly what has been or will be published, kept so it can be re-encrypted |
| `local/publish-state.json` | Hashes of what the last publish wrote and the fingerprint of the scope keys it was encrypted to |
| `local/published/` | A plaintext copy of what the last publish sent, kept so `share show --since-last-publish` can say what changed |
| `local/auto.json`, `local/auto.log`, `local/auto-notice.json`, `local/auto.lock` | Automatic mode: what the last tick did step by step, a log line per step, and what needs the person (a stopped publish, a failing analysis) or what they have to be told (a reader added or removed, a key rotated; written whether or not automatic mode is on). Counts, rule names, reader names and times only; never prompt text, the text a gate rule matched or a key |
| `local/auto-analyze.json` | The work order for one unattended analysis run: thread hashes and paths |
| `local/auto-publishes.jsonl` | One line per automatic publish: what was sent (episode objectives and summaries included), so the person can see it afterwards with `auto log` |
| `local/schedule.log`, `local/schedule.json`, `local/pending.json` | The weekly scheduled collect: its output, the result of the last run, and a note that sessions were collected and not yet analyzed. Counts and dates only |
| `keys/` | A reader's private key, if this person is a reader. While one file is being decrypted, also the scope keys that key unwraps, in a 0600 file that is deleted straight after. Unwrapped scope keys are otherwise held in memory only and are never written to a vault |
| `cache/` | Clones of git vaults, the decrypted reader cache, the readers the person was last told about (`seen-readers.json`) |
| `cache/reader/dashboard.html` | A reader's static dashboard, built from the reader cache. Holds decrypted episode text and per-person numbers; the next sync removes it |

Nothing in this layer is ever written to a vault except the contents of `local/shared/`, and only after encryption. The one exception to encryption is a folder vault with no readers at all (single-person local use), where the files are written in the clear. A reader also writes reports, facts and trends to the vault; those never contain anything from the local layer of the people they describe.

## 3. Vault layer (shared)

A folder or a private git repository. See `docs/PLAN.md` for the full layout.

| Record | Encrypted | May contain | Must never contain |
| --- | --- | --- | --- |
| `agentscan.json` | No | Org name, roster, policy | Anything about a person's work |
| `readers.json` | No | Reader names, emails, personal public keys, the scopes each is meant to hold | Private keys |
| `keys/scopes.json` | No | Each scope's public key, generation by generation, with who created it and when | Private keys |
| `keys/{scope}/{generation}/{reader}.age`, `_all.age` | Yes, to one reader's personal key (or, for `_all.age`, to the `all` scope key) | That generation's private scope key | A private key in clear |
| `keys/{scope}/{generation}/holders.json` | No | The readers that generation was wrapped to, sealed with an HMAC only a holder of the key can compute | Private keys |
| `people/{person}/status.json` | No | Last published, months that have episodes or a summary | Counts or content |
| `people/{person}/coverage` | Yes | Source, window, session counts | Session content; any trace of a session that was sensitive throughout |
| `people/{person}/episodes` | Yes | Objective, summary, stats, tools, skills, MCP server names | Prompt text, file paths, secrets, sensitive episodes |
| `people/{person}/summaries` | Yes | Per-period summary document | The same exclusions |
| `people/{person}/inventory.json` | Yes | Names of installed skills, commands, agents, MCP servers | Their contents or configuration |
| `reports/` | Yes, except an optional `team.md`, which is refused when fewer than four people published in the period unless the reader accepts that | Cross-person analysis: shares of the work, ordered by share, with strengths and ideas to improve | Scores, tiers or leaderboards |
| `memory/`, `trends/` | Yes | Durable facts, detected trends | Raw prompt text |
| `.agentscan/audit/` | No | Who published or generated what, when, and whether a publish was approved by hand or went out under standing consent | Content |

## Who can read

People do not encrypt to readers. They encrypt to **scope keys**: one age key pair for `all` and one per team. A person's files are encrypted to the `all` key and to the key of each of their teams that has one. Reports, facts and trends are encrypted to the `all` key (and to the author's own reader key when the author does not read `all`).

A scope's public key is in clear in `keys/scopes.json`, and beside it the public half of the scope's signing key, which signs the scope's next key (see "The trust boundary"). Its private keys are never stored in clear. The vault holds one copy per reader of the scope, encrypted to that reader's personal public key, and for a team scope one more copy encrypted to the `all` key, so a reader of `all` holds every team key. A reader decrypts by unwrapping a scope key with `keys/reader.key` and opening the data with that.

What follows from this, and what is tested in `tests/test_scope_keys.py`:

- **Adding a reader is one command by someone who already reads that scope**, and works at once. They unwrap the scope key and wrap it to the new reader. The new reader opens everything ever encrypted to the scope, history included. Nothing is re-encrypted, no person does anything, and no person's publish is stopped. Each person is told once: in `share show`, and at their next session start when a session-start hook is installed (automatic mode, or `auto enable --notices-only`, which installs that hook and nothing else). The hook's command, `auto notice`, looks at the vault itself at most once an hour, whether automatic mode is on or off. A person with no hook is told at their next `share show`, publish, or run of any agentscan mode.
- **Only a holder can grant.** Someone who does not hold a scope's key cannot give it to anyone, themselves included, with the tool or by hand: an entry typed into `readers.json` opens nothing. Once a vault has an `all` key, the tool lets only its holders give a new team its first key. Each generation's list of holders is sealed with the scope key, and a rotation wraps the next key to that sealed list, so a typed-in entry gets nothing from a later rotation either.
- **A team's first reader is the exception to "at once".** Files published before a team had a key were encrypted to `all` only. The team's first reader sees a person from that person's next publish, which encrypts their whole history to the team key as well. An owner can give teams a key ahead of time (`readers add-scope`); a team reader added after that reads everything published since. The same holds for a scope that gets a key again after its last one was retired: the new key opens nothing published before, the command says so, and each person's next publish encrypts their whole history to it again. A reader of `all` signs such a team key; a new `all` key after a retired one can be signed by nobody, so each person confirms it.
- **Removing a reader rotates** every key they held: a new key pair, wrapped to the readers who remain, published as the next generation. What people publish from then on is encrypted to it. What was published before stays encrypted to the old generation: **a removed reader who kept a copy of the vault and their key can still read what they could read before.** They cannot read what is published after the rotation. `readers remove --no-rotate` skips the rotation for a reader who leaves on good terms; such a reader could keep reading new data for as long as they can fetch the vault. Removing the last holder of `all` (or of a scope with no `all` key above it) is refused unless `--retire-scope` is given, because it leaves what was published unreadable to any later reader.
- **A lost key is replaced only loudly.** When nobody can open a scope's current key, `readers recover` lets someone with push access start the next generation without it. The generation is marked `recovered`, the audit log records `readers.recover`, and every person's tool refuses to encrypt to it until that person has run `readers confirm`. What was encrypted to the lost generation stays unreadable to readers until each person publishes again from the plaintext on their machine.
- **Team names have one spelling.** Wherever a team name is stored or compared (a person's profile, the roster, a reader's scopes, a scope's name) it is lowercase with hyphens for spaces, so a person who typed `Platform` is covered by the key for `platform`. Files written before this rule are read the same way.

### The trust boundary

A person's tool pins the scope keys it encrypts to: for each scope the generation, the age public key and the public signing key. `vault join` and `readers confirm` set the pin. That first pin is trust on first use: the person is shown who holds the keys and takes them as they are.

From then on a new key is taken only when it is signed. Every scope generation has a signing key pair beside its encryption key pair. The private signing key is stored the same way as the private encryption key, wrapped to each holder (and, for a team scope, to the `all` key), so whoever can decrypt for a generation can sign for it and nobody else can. A rotation signs the new generation with the key of the generation it replaces. A team's first key is signed with the `all` key. The person's tool verifies each signature with `ssh-keygen`, starting from the key in its own pin and not from what the vault says the old key was.

When the signatures verify, the tool accepts the new key and carries on publishing. It records who made the change (the git author of the commit), when, which readers hold the new key, and that it was signed by the previous key, and shows that once at the person's next session start, in `share show`, `auto status` and `vault status`.

Files already published stay encrypted to the generation they were written with: the readers who remain hold that generation too, and a reader added later is given every generation. Only new or changed files go to the new key. Everything a person published is encrypted again only when no one could otherwise open it: after `readers recover`, after a scope was retired and started again, or when a scope is new to that person (a team's first key, a team they joined).

The tool refuses to encrypt, until the person has run `readers confirm`, when:

- a new key is not signed by the previous one, or its signature does not verify. The notice says so in capitals and names the commit's author and time;
- the person's machine cannot check the signature because `ssh-keygen` is missing or older than OpenSSH 8.1. A tool that cannot check does not accept;
- a generation the tool accepted is listed with a different key, or twice (a fork), or a key changed without a new generation;
- the generation was started with `readers recover`. The key that could have signed it is the one that was lost, so nothing signs it;
- no listed reader holds the key.

**So push access alone no longer decides who can read future data.** Someone who can push to the vault and holds no key can still add a generation with a key of their own. Nobody's tool encrypts to it without that person's own confirmation.

What remains, stated plainly:

- **A signature proves "a holder of the previous key", not "the vault's owner".** A reader who was just removed held the previous key. If they kept it and can still push, they can sign a competing next generation. A tool that has already accepted the real one sees two keys for one generation and stops. A tool that has not yet seen the real one cannot tell the two apart and takes whichever the vault shows it. The boundary is therefore a current holder of the previous key, or a just-removed one who still has push access, for as long as some people have not moved to the next generation. Removing a reader's push access when you remove the reader closes it, and so does restricting pushes to `readers.json` and `keys/`.
- **A current reader can rotate a key, and people accept it.** That is the design: readers manage readers. Someone who reads `all` holds every team key through it.
- **The first pin is trust on first use.** Someone who joins is shown the keys and their holders once. Someone who joined a vault before it had any key takes its first keys the same way, with a notice. A person who confirms a change they were told not to has accepted it.
- **A vault made before key changes were signed** has generations with no signing key. The first rotation of each scope after the upgrade cannot be signed, is marked as such, and is taken with a notice that signatures start now. Until that rotation such a scope has the older boundary: push access. `doctor` warns about it.
- **The manifest cannot be protected on the git host,** because everyone writes their roster entry to it. It therefore holds no setting that decides which keys a person's tool accepts: that rule is fixed in the tool, and a `readers_changes` field from an earlier version is ignored.

Restricting pushes to `readers.json` and `keys/` on the git host (`.github/CODEOWNERS` in a new vault has the steps) is still worth doing: it is a second lock, it stops the denial of service of a forged key that blocks everyone until they have asked the owner, and it covers the just-removed reader above. The git author named in a notice is what the commit says about itself; the host's push log is the authority on who pushed.

## Consent to publish

A publish needs the person's consent, in one of two forms:

- **Per publish.** They read `share show` and say yes; the mode passes `share publish --yes`.
- **Standing.** They turn on automatic sharing (`auto enable --share on`) after being told plainly what it means, and can withdraw it with `auto disable`. It is stored as `auto.share` in their own `config.json`, with the time it was given.

Both go through one function (`scripts/publish.py`), which takes the kind of consent as an argument and refuses `standing` unless config holds it. The vault's audit line for each publish says which it was. Under standing consent these are never skipped: the keys the files are encrypted to must be ones the person's tool accepts (see "The trust boundary" above), the privacy gate must find nothing, and sensitive episodes stay out. A stop is written to `local/auto-notice.json` and shown to the person at their next session start.

What standing consent gives up: nobody reads the plaintext before it goes. What is sensitive is decided by the agent that analyzes, with "when unsure, sensitive", and by the gate's patterns.

## Coverage and held-back sessions

A scan window says how many sessions a tool had. If that count included a session whose episodes are all sensitive, a reader could compare it with the sessions they can see and learn which tool the held-back session was in. `share build` therefore takes such sessions out of the session count of every scan window of that tool that their time span touches (never below the window's automated sessions). The local `coverage.jsonl` keeps the real counts. Tested in `tests/test_share.py`.

## Enforcement

What exists today, and the test that holds it in place:

- **The privacy gate.** `scripts/validate.py` (`agentscan.py validate`, and again inside `share publish`) rejects a publish when any file under `local/shared/` fails its schema, includes a sensitive episode or a local-only key, matches a secret, email, credential-URL or file-path pattern, or names a project or ticket while project sharing is off. The rule names are listed in `docs/SPEC.md`. Tested in `tests/test_validate.py` and `tests/test_share.py`.
- **The data root cannot be inside this repository.** `scripts/paths.py` refuses such a data root (including a relative `AGENTSCAN_HOME` that resolves into the checkout, or a symlink into it) before any command reads or writes. A folder vault inside this repository is refused the same way. Tested in `tests/test_layers.py`.
- **One module per layer builds paths.** `scripts/paths.py` is the only module that builds a path under the data root, and `scripts/vault/layout.py` is the only module that builds a vault-relative path. `tests/test_layers.py` reads every script's syntax tree and fails on a literal data-root or vault path, or on path arithmetic, anywhere else. It also checks that the repository's top level holds nothing named like a local-layer or vault-layer entry.
- **The app is its own place.** `scripts/apppaths.py` is the only module that builds an app-install path (the app directory, `install.json`, the launcher, the skill folders of each coding agent, a shell profile). `tests/test_layers.py` fails on such a path anywhere else, and `tests/test_install.py` runs the installer under a real shell in a throwaway home and checks that the app is outside the data root, that installing creates no data root, that uninstalling leaves it, and that nothing under the real home folder changes.
- **Hooks never record a plugin-cache path.** `auto enable`, `auto repair` and `schedule install` refuse when the script they would record lies inside a coding agent's plugin cache. Tested in `tests/test_install.py`.
- **Schemas are strict.** Every object level of every schema rejects unknown keys, apart from the free-form fields `docs/SPEC.md` lists (`report.sections`, `report.totals`, `trend.supporting_data`, `audit.data`) and a few typed maps. Tested in `tests/test_layers.py`.
- **The whole pipeline, end to end.** `tests/test_e2e.py` drives the real commands as several simulated users on synthetic session logs and asserts that planted secrets, prompt text, local-only keys, project names and the sensitive session reach neither a vault nor a reader's cache; that a colleague's clone holds only ciphertext it cannot open; that each publish commit touches only that person's folder and the audit log; that a team-scoped reader can open exactly their team; and that a second manager added later reads the full history at once while no engineer does anything.
- **One publish function, and it checks the consent it is given.** `scripts/publish.py` is the only code that writes a person's files to a vault. `standing` consent is refused unless `auto.enabled` and `auto.share` are both true in config; the scope-key check and the gate run for both kinds. An unattended tick that is stopped records a notice with rule names and counts and writes nothing. Tested in `tests/test_auto.py`.
- **Scope keys.** `tests/test_scope_keys.py` drives the commands against a git vault: a new reader opens everything at once with no re-encryption commit; nobody without a scope key can grant it, by the tool or by a hand-edited `readers.json`, before or after a rotation; a removed reader's kept key opens what was published before the rotation and nothing after; a generation added by someone who holds no key is stopped; and no private key appears in clear in the vault tree or anywhere in its history.
- **Signed key changes.** `tests/test_signed_rotations.py`: a rotation by a holder verifies and is accepted; a generation forged by someone with push access, with a made-up wrapped copy for a real reader, is blocked and no file in the vault or its history opens with the forger's key; a bogus, self-made, copied or replayed signature is rejected, because the signed message names the scope and both generations; a chain of several rotations verifies link by link and one bad link blocks; a team's first key is vouched for by `all`; a recovered key is blocked and says why it has no signature; two keys for one generation block; a vault from before signing takes its first signed generation once and requires signatures after; a machine without `ssh-keygen` blocks a key change and publishes normally when nothing changed; no private signing key is in the vault tree, its history or left on a machine.
- **Coding-agent config is edited, never replaced.** `scripts/hooks/` adds its own recognizable entries, keeps every other key, backs the file up before the first change and removes only what it added. Tested in `tests/test_hooks.py`.
- **`doctor`** reports at run time what the tests cannot know about a machine: a vault inside the data root, a repository inside the data root, a reader key readable by others, scope keys that are not the ones the person agreed to, a scope generation nobody holds, a wrapped key or a holder list that does not check out, a missing or too old `ssh-keygen`, and a pinned key that was made before key changes were signed.

What is not enforced by code: a team's choice of who is a reader, what a current reader or a just-removed one does with a key they hold, protection of `readers.json` and `keys/` on the git host (see "The trust boundary"), and what a mode writes into an objective or summary beyond the patterns the gate knows. That last point matters more under automatic sharing, where no person reads the text before it is published. All of the above has run on synthetic data only.
