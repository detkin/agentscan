# Data contract

Three layers. The boundary between them is the main rule of this project.

## 1. System layer (this repository)

`AGENTS.md`, `modes/`, `scripts/`, `schemas/`, `templates/`, `.agents/`, `.claude/` (a link to the skill in `.agents/`), `.claude-plugin/`, docs. Updated by pulling the repository. Contains no user data.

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
| `reports/` | Yes, except an optional `team.md`, which is refused when fewer than four people published in the period unless the reader accepts that | Cross-person analysis | Rankings of people |
| `memory/`, `trends/` | Yes | Durable facts, detected trends | Raw prompt text |
| `.agentscan/audit/` | No | Who published or generated what, when, and whether a publish was approved by hand or went out under standing consent | Content |

## Who can read

People do not encrypt to readers. They encrypt to **scope keys**: one age key pair for `all` and one per team. A person's files are encrypted to the `all` key and to the key of each of their teams that has one. Reports, facts and trends are encrypted to the `all` key (and to the author's own reader key when the author does not read `all`).

A scope's public key is in clear in `keys/scopes.json`. Its private key is never stored in clear. The vault holds one copy per reader of the scope, encrypted to that reader's personal public key, and for a team scope one more copy encrypted to the `all` key, so a reader of `all` holds every team key. A reader decrypts by unwrapping a scope key with `keys/reader.key` and opening the data with that.

What follows from this, and what is tested in `tests/test_scope_keys.py`:

- **Adding a reader is one command by someone who already reads that scope**, and works at once. They unwrap the scope key and wrap it to the new reader. The new reader opens everything ever encrypted to the scope, history included. Nothing is re-encrypted, no person does anything, and no person's publish is stopped. Each person is told once: in `share show`, and at their next session start when a session-start hook is installed (automatic mode, or `auto enable --notices-only`, which installs that hook and nothing else). The hook's command, `auto notice`, looks at the vault itself at most once an hour, whether automatic mode is on or off. A person with no hook is told at their next `share show`, publish, or run of any agentscan mode.
- **Only a holder can grant.** Someone who does not hold a scope's key cannot give it to anyone, themselves included, with the tool or by hand: an entry typed into `readers.json` opens nothing. Once a vault has an `all` key, the tool lets only its holders give a new team its first key. Each generation's list of holders is sealed with the scope key, and a rotation wraps the next key to that sealed list, so a typed-in entry gets nothing from a later rotation either.
- **A team's first reader is the exception to "at once".** Files published before a team had a key were encrypted to `all` only. The team's first reader sees a person from that person's next publish, which re-encrypts their whole history. An owner can give teams a key ahead of time (`readers add-scope`); a team reader added after that reads everything published since. The same holds for a scope that gets a key again after its last one was retired: the new key opens nothing published before, the command says so, and people's tools treat it as a rotation.
- **Removing a reader rotates** every key they held: a new key pair, wrapped to the readers who remain, published as the next generation. Each person's next publish re-encrypts all their files to it. What was published before stays encrypted to the old generation, in the vault's history at least: **a removed reader who kept a copy of the vault and their key can still read what they could read before.** They cannot read what is published after the rotation. `readers remove --no-rotate` skips the rotation for a reader who leaves on good terms; such a reader could keep reading new data for as long as they can fetch the vault. Removing the last holder of `all` (or of a scope with no `all` key above it) is refused unless `--retire-scope` is given, because it leaves what was published unreadable to any later reader.
- **A lost key is replaced only loudly.** When nobody can open a scope's current key, `readers recover` lets someone with push access start the next generation without it. The generation is marked `recovered`, the audit log records `readers.recover`, and every person's tool refuses to encrypt to it until that person has run `readers confirm`, under both policies. What was encrypted to the lost generation stays unreadable to readers until each person publishes again from the plaintext on their machine.
- **Team names have one spelling.** Wherever a team name is stored or compared (a person's profile, the roster, a reader's scopes, a scope's name) it is lowercase with hyphens for spaces, so a person who typed `Platform` is covered by the key for `platform`. Files written before this rule are read the same way.

### The trust boundary

A person's tool pins the scope keys it encrypts to. When one changes, the vault's `policy.readers_changes` decides:

- **`notify`** (the default). The tool accepts a new generation of a scope, or a first key for one of the person's teams, and carries on publishing. It records who made the change (the git author of the commit), when, and which readers hold the new key, and shows that once at the person's next session start, in `share show`, `auto status` and `vault status`. `doctor` and `vault status` show every generation ever made.
- **`confirm`**. The person's next publish stops until they have read the change and run `readers confirm`.

Under `notify`, **push access to `keys/` is what decides who can read future data.** Someone who can push to the vault and is not a reader can replace a scope's public key with one of their own, and people's tools will encrypt to it at their next publish. The tool cannot prevent this: anyone can encrypt to a public key, so nothing in the vault can prove to a non-reader that a new key came from the old key's holders. What the tool does:

- It makes the change loud. The person's notice names the commit's author and time. The real readers find out at their next `sync` or `doctor`: their copy of the "new key" does not open, and the people who published to it are unreadable.
- It refuses, under both policies, a key that changed without a new generation, a generation started with `readers recover` until the person has confirmed it, and a publish to a key no listed reader holds.
- A person's tool that has seen `confirm` keeps asking for confirmation even when the manifest later says `notify`, until the person confirms. The manifest cannot be protected on the git host, because everyone writes their roster entry to it.

So protect the two places only readers ever write: `readers.json` and `keys/`. On GitHub, use a push ruleset that restricts those paths to the vault's owners (`.github/CODEOWNERS` in a new vault has the steps). The git author named in a notice is what the commit says about itself; the host's push log is the authority on who pushed. Teams that want every person to approve a rotation set `vault policy --readers-changes confirm`.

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
- **Schemas are strict.** Every object level of every schema rejects unknown keys, apart from the free-form fields `docs/SPEC.md` lists (`report.sections`, `report.totals`, `trend.supporting_data`, `audit.data`) and a few typed maps. Tested in `tests/test_layers.py`.
- **The whole pipeline, end to end.** `tests/test_e2e.py` drives the real commands as several simulated users on synthetic session logs and asserts that planted secrets, prompt text, local-only keys, project names and the sensitive session reach neither a vault nor a reader's cache; that a colleague's clone holds only ciphertext it cannot open; that each publish commit touches only that person's folder and the audit log; that a team-scoped reader can open exactly their team; and that a second manager added later reads the full history at once while no engineer does anything.
- **One publish function, and it checks the consent it is given.** `scripts/publish.py` is the only code that writes a person's files to a vault. `standing` consent is refused unless `auto.enabled` and `auto.share` are both true in config; the scope-key check and the gate run for both kinds. An unattended tick that is stopped records a notice with rule names and counts and writes nothing. Tested in `tests/test_auto.py`.
- **Scope keys.** `tests/test_scope_keys.py` drives the commands against a git vault: a new reader opens everything at once with no re-encryption commit; nobody without a scope key can grant it, by the tool or by a hand-edited `readers.json`, before or after a rotation; a removed reader's kept key opens what was published before the rotation and nothing after; the replaced-key attack is stopped under `confirm` and produces the notice described above under `notify`; and no private key appears in clear in the vault tree or anywhere in its history.
- **Coding-agent config is edited, never replaced.** `scripts/hooks/` adds its own recognizable entries, keeps every other key, backs the file up before the first change and removes only what it added. Tested in `tests/test_hooks.py`.
- **`doctor`** reports at run time what the tests cannot know about a machine: a vault inside the data root, a repository inside the data root, a reader key readable by others, scope keys that are not the ones the person agreed to, a scope generation nobody holds, a wrapped key or a holder list that does not check out.

What is not enforced by code: a team's choice of who is a reader, protection of `readers.json` and `keys/` on the git host (see "The trust boundary"), and what a mode writes into an objective or summary beyond the patterns the gate knows. That last point matters more under automatic sharing, where no person reads the text before it is published. All of the above has run on synthetic data only.
