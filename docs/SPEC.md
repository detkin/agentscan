# Technical spec

The contract every script, mode and test follows. `docs/PLAN.md` says what gets built and when; this file says how the pieces fit, as built. Change a shape here first, then in `schemas/`.

## Ground rules

- Python 3.9+, standard library only. External binaries: `git`, `age`, `age-keygen`, and OpenSSH's `ssh-keygen` (8.1 or newer, for `-Y sign` and `-Y verify`).
- No TOML: Python 3.9 cannot read it and no version can write it. Manifests are JSON.
- All timestamps are ISO 8601 UTC strings ending in `Z` (`2026-11-28T10:00:00Z`).
- JSON is written with `indent=1, sort_keys=True, ensure_ascii=False` and a trailing newline; JSONL one compact object per line, `sort_keys=True`. A JSONL record ends at `\n` and nowhere else: readers split on `\n`, never with `str.splitlines()`, because U+2028, U+2029 and U+0085 are written raw inside strings.
- A script never prints prompt text to stdout unless the command exists to show it to its owner.
- Scripts are deterministic. Anything that needs judgment is a mode (`modes/*.md`) and enters the pipeline as a file the mode writes.
- Rebuilding from unchanged inputs changes nothing: `episodes build`, `summary build` and `share build` write the same bytes, a second `share publish` makes no commit, and a second `sync` gives the same cache apart from `synced_at`.

## Code layout

```text
scripts/
  agentscan.py          CLI entry. Discovers scripts/commands/*.py; each exposes register(subparsers).
                        Registers itself as sys.modules["agentscan"], so `import agentscan` from a command
                        module returns the running module even when the file runs as `__main__`.
  errors.py             UserError, Blocked and VERSION. The canonical home; agentscan.py re-exports them.
  output.py             add_json_flag(parser), emit(args, doc, lines): one JSON document with --json.
  paths.py              Data root and every local path (the only place local paths are built).
  apppaths.py           The installed app: the app directory, install.json, the launcher, each coding agent's
                        user-level skills folder, the shell profile (the only place those paths are built).
  install.py            Link the skill, write the launcher, record and remove an install (commands/install.py).
  config.py             Read/write config.json.
  jsonio.py             read_json, write_json, read_jsonl, write_jsonl, append_jsonl, now_iso, canonical_json.
  schema.py             Minimal JSON Schema validator (type, required, properties, additionalProperties,
                        enum, items, pattern, minimum, maximum, minLength, maxLength) + load("episode").
  agecrypt.py           age wrappers: keygen, public_key, encrypt(bytes, recipients) -> bytes,
                        decrypt(bytes, identity_path) -> bytes. CryptError is a UserError.
                        (Not `crypt.py`: that name shadows a standard-library module on Python 3.9 to 3.12.)
  readers.py            readers.json, the directory of readers: load (reads the earlier `scope` format too), save,
                        parse_scopes, upsert, remove.
  scopekeys.py          Scope keys: keys/scopes.json, wrapped copies, the sealed holder list, and Keyring (what
                        this machine's reader key unwraps, held in memory).
  sigs.py               ssh-keygen wrappers: generate an ed25519 pair, sign, verify, check. The only module that
                        runs ssh-keygen. SigError and Unavailable are UserErrors.
  rotations.py          Signed key changes: the canonical message, endorse(), and Checker, which walks the
                        signatures from a new generation back to a key the tool accepted.
  teams.py              Team names in one spelling: normalize (strict, for what a person types), stored
                        (lenient, for what a file holds), and the edit distance `doctor` uses.
  grants.py             Change who holds which key: add, remove, rotate, add_scope, recover, migrate. Edits are
                        staged in memory and written together, or not at all; `dry_run=True` writes nothing.
  access.py             A person's side: who can read them, the pinned scope keys, which key changes are
                        accepted and which wait for `readers confirm`, the events that become a notice, and `watch()`, the hourly look at the vault
                        that `auto notice` makes.
  compact.py            `vault compact`: replace a git vault's history with one commit (the `all` key's holders).
  rosterteams.py        The roster against the scope keys: who a key change reaches, team names with no key.
  notices.py            local/auto-notice.json: what a person has to be told at their next session start.
  store.py              Write and read vault records with the right recipients (person files, shared records, status).
  audit.py              Append audit events.
  vault/
    __init__.py         open_vault(config) factory: "path" | "git" ("hosted" raises NotImplementedError).
    base.py             Vault base class.
    layout.py           The only place vault-relative paths are built (layout.join for the rest).
    path.py  git.py
  collect/              The collector: core.py (sessions, redaction), sources/ (one reader per tool),
                        run.py (threads, coverage, inventory), batches.py (analysis input).
  episodes.py  summary.py  stats.py       Phase 3: numbers for episodes, the period summary, the private report.
  share.py  validate.py                   Phase 4: the shareable copy and the privacy gate.
  publish.py  shareview.py                The one publish function (it takes the kind of consent), and what
                                          `share show` prints, including what changed since the last publish.
  reader.py  query.py  report.py  memory.py  trends.py    Phase 5: the reader cache and everything read from it.
  schedule.py  dashboard.py               Phase 6: the scheduled entry (weekly collect, or the hourly tick) and
                                          the reader's static dashboard. (`update` lives in commands/update.py.)
  auto.py  headless.py                    Phase 7: the automatic tick, its state, log and notices; the adapters
                                          that run a coding agent unattended.
  hooks/                                  One module per harness with a user-level lifecycle hook, behind the
                                          small interface in hooks/base.py (present, install, remove, status).
  commands/             One file per CLI command group.
schemas/*.json          One JSON Schema per record kind.
tests/test_*.py         unittest. Run: python3 -m unittest discover -s tests -t . -v   (or: make test)
tests/test_e2e.py       The whole pipeline through the CLI, as several simulated users.
tests/test_layers.py    The data contract as tests (see DATA_CONTRACT.md, Enforcement).
tests/test_scope_keys.py  Scope keys through the CLI on a git vault: adding, granting, removing, rotating, the pin.
tests/test_auto.py      Automatic mode against a git vault, with a stub coding agent on PATH and fake HOMEs.
tests/test_hooks.py     Every harness hook module: install, status, remove, in a fake HOME.
tests/fixtures/         Generators for synthetic data. Never real data.
templates/              dashboard.html (the page `dashboard build` fills) and report.md (the report mode's outline).
.agents/skills/agentscan/SKILL.md     The router skill.
.claude/skills/agentscan              A relative link to that directory: Claude Code finds project skills there.
.claude-plugin/         plugin.json and marketplace.json, for installing the repository as a Claude Code plugin.
install.sh              The installer (POSIX sh): clone or fast-forward the app directory, then `agentscan.py install`.
tests/test_install.py   install.sh under a real shell in a throwaway HOME: links, launcher, update, repair, uninstall.
```

Every script imports siblings by adding `scripts/` to `sys.path` (see `agentscan.py`). Tests do the same through `tests/helpers.py`. Handled failures are raised as `UserError` or `Blocked` from `errors.py`; `agentscan.main()` turns them into exit codes.

## CLI

`python3 scripts/agentscan.py <command> [<sub>] [options]`. Every command that does something accepts `--json` and then prints exactly one JSON document to stdout; without it the command prints plain lines for a person. `agentscan.py --version` prints the version.

### Exit codes

| Code | Means | Stdout |
| --- | --- | --- |
| 0 | Success. | The result. |
| 1 | A handled failure, with a message on stderr starting `agentscan: `. Also every usage error (unknown command or flag, a missing required flag): argparse's own exit 2 is remapped to 1 so that 2 keeps one meaning. | Empty, with the exceptions below. |
| 2 | A privacy or validation block, with a message on stderr starting `agentscan: blocked: `. Nothing was written. A mode never works around a 2. | Empty, except `validate`. |

Which commands return what beyond 0 and 1-for-a-handled-failure:

| Command | 1 | 2 |
| --- | --- | --- |
| `validate` | Nothing under `local/shared/`. | Findings. The findings document is still printed to stdout. |
| `share publish` | No `--yes`; nothing built; no reader holds a key that covers the person (git vault, or a path vault that has readers); a vault still in the earlier readers format. | The scope keys the files would be encrypted to are not the pinned ones and the change needs the person's confirmation (a new key that is not signed by the previous one or could not be checked, a `readers recover` generation, a key changed without a new generation, nothing confirmed yet); the privacy gate has findings. |
| `report save` | `report.json` or `report.md` missing or not JSON; not a folder. | `report.json` fails its schema or has no usable `period_end`; `report.md` is empty; `team.md` names a person; `--team-md` with fewer than four people published in the period and no `--allow-small-team`; scope keys not the pinned ones (as `share publish`). |
| `auto enable` | `--share on` without an identity, a vault, scope keys the person's tool accepts or a reader who covers the person; an unknown `--harness`; neither a hook nor the hourly fallback could be installed (nothing is turned on); `--notices-only` when no session-start hook could be installed (the result is still printed). A fallback that is `unavailable` while a hook was installed is exit 0 with a warning. | Never. |
| `auto tick`, `auto run`, `auto notice` | Never for something a step can record: a failed or blocked step is in the result document, the state file and the log, and the exit code is 0. | Never. A stopped publish is a notice, not an exit code, because nobody is there to read one. |
| `memory add`, `memory forget` | Unknown id; missing subject; the reader key cannot open the facts file. | The fact fails its schema (an empty fact); scope keys not the pinned ones (as `share publish`). |
| `trends add`, `trends set-status` | Unknown id; `--data` is not a JSON object; the key cannot open the file. | The trend fails its schema (confidence outside 0..1, a bad date); scope keys not the pinned ones (as `share publish`). |
| `episodes build` | The analysis file has problems. Nothing is written; with `--json` the document listing `problems` is still printed. An analysis file with no episode lines is exit 0 with `written` false, and an existing `local/episodes.jsonl` is left as it is. | Never. |
| `doctor` | Checks `python`, `config`, `binary:age`, `binary:age-keygen`, `binary:git`, `binary:ssh-keygen` (`fail` when it is missing or cannot make a key, sign and verify with `-Y`; the check does exactly that in a scratch folder), `identity`, `reader-key`, `vault`, `readers-pin` (the pinned scope keys: `ok` on a match, `warn` when they differ and every change verified, so it is taken at the next publish, `warn` on a match when a pinned key was made before key changes were signed; `fail` when a confirmation is needed), `scope-keys` (`fail` when a current generation has no holder in `readers.json`, when a wrapped copy filed under this machine's reader does not open or holds another key, when a holder list this machine can check does not verify, when a generation carries a signature that does not verify against the signer the file lists or lacks one although the generation before it could have signed, when one generation is listed twice, or when the vault is still in the earlier readers format; `warn` for a key file with no readers entry or an entry with no key; the check carries `history`, every generation ever made), `scope-holders` (`warn` when a scope has exactly one holder and is not held through `all`: "add a second reader so a lost key does not lock the vault"), `team-names` (`warn` when one of this person's teams has no scope key while other teams do, so they are readable only through `all`, or when a roster team name is one or two edits away from a scope name; the check carries `near_misses`), `layers`; each `ok`, `warn` or `fail`. |
| `update apply` | Doctor failed after the update (and the usual handled failures). | Never. |
| `schedule run` | The collect raised. The failure is recorded in `local/schedule.json` and the document is still printed. | Never. |
| `readers add`, `readers remove`, `readers rotate`, `readers add-scope`, `readers recover` | A reader key that is not post-quantum (`age1pq1...`); the caller does not hold the scope's current key, or does not hold `all` when creating a scope; a holder list that does not verify; a reader re-added with a different key; an unknown reader; a team name that cannot be one; removing the last holder of a scope without `--retire-scope`; `readers recover` without `--accept-lost-history`, or when the caller (or a reader of `all`) can still open the key. Nothing is written. | Never. |
| `vault remove-person` | The email belongs to a current reader; nobody on the roster has it (and there is no folder to delete). | Never. |
| everything else | Handled failures only. | Never. |

A group command with no sub-command (`episodes`, `summary`, `share`, `dashboard`) prints its help and exits 0. `config`, `vault`, `readers`, `report`, `memory`, `trends`, `schedule`, `auto` and `update` with no sub-command run their read-only default (`show`, `status`, `list`, `list`, `list`, `list`, `status`, `status`, `check`).

### Commands

Everyone:

| Command | Does |
| --- | --- |
| `config show` | Print the config, plus `person` (the slug), `path` and `team_renames` (team names this load found in an earlier spelling and rewrote). The `salt` stays in the file and is never printed. |
| `config set [--email E] [--name N] [--role R] [--team T ...] [--share-projects on\|off]` | Identity and preferences. `--team` replaces the list and may be repeated or comma-separated. Team names are normalized (see "Team names" under Readers): the output's `team_renames` lists each `{typed, stored}` pair that differs, and a name that cannot be a team is exit 1. The email cannot change once a vault is configured. |
| `vault init --type path\|git --url URL [--org NAME]` | Create the manifest and readers file if absent (`--org` required then), add self to the roster, record the vault in config. For git also write `.github/CODEOWNERS` and `.gitattributes`, and print the advice to protect `readers.json` and `keys/`. No scope key is made here: the first `readers add --scope all` makes the `all` key. Pins the (empty) set of scope keys when the vault has no readers; with existing readers nothing is pinned and the user confirms through `readers confirm`. Output includes `scopes`, `legacy_readers` and, for git, `default_branch_problem`: empty, or after the first push to an empty remote whose HEAD names a branch that does not exist (a repository created with `master`), the text that says which command to run on the server or that the host's default branch should be `main`. The remote's HEAD is never changed. |
| `vault join --type path\|git --url URL` | Record an existing vault in config, add self to the roster, pin the scope keys the person will encrypt to and record the readers as seen. Output includes `readers_who_can_read_you`, `pinned_scopes`, `teams` (as stored), `team_renames` and `team_notes` (a team of this person's with no key while other teams have one; a team name one or two edits from a scope's name). The last line says how this person hears about a change of readers: at session start when a session-start hook is installed, otherwise at their next `share show`, publish or mode run. On a remote whose HEAD names a missing branch the clone checks out `main` itself. |
| `vault status` | `policy` (as stored), `work_types` (the vault's shared labels, [] when none), roster, readers, `scopes` (each scope's current generation, `holders`, `unlisted_holders`, `held_through_all`), `key_history` (every generation: `created`, `created_by`, `committed_by`, `committed_at`, `retired`, `holders`), `listed_without_key`, `published` (person, last_published, periods), `not_published` (every roster member with no status file, readers included), `pin` (`match`, `accepted`, `blocked`, `unconfirmed`), `pin_matches`, `pin_changes`, `reader_changes` (changes recorded and not yet shown to this person). Reads only. |
| `vault work-types [--set "A,B,C"]` | With no flag, show the work-type labels the vault asks everyone to use. With `--set`, replace the list (`policy.work_types` in the manifest), audit, commit; `--set ""` clears it; setting what is already there writes nothing. At most 20 labels of at most 60 characters, no repeats; "Other" is always allowed beside them and is not stored. Output: `org`, `work_types`, `other`, `changed`, `written`. A change needs an identity. |
| `vault policy [--share-projects on\|off]` | With no flag, show the vault's policy, and how key changes are handled (fixed, see Readers). `--share-projects` sets `policy.share_projects`. Each change is audited and committed; setting a value to what it already is writes nothing. Output: `org`, `policy` (as stored), `changed`, `written`, `your_share_projects` (this person's own `share.projects`), `projects_shared` (true only when both are on). A change needs an identity. |
| `vault remove-person --email E [--delete-data]` | Take a person off the roster; with `--delete-data` also remove `people/{person}/` from the vault's tree (git history keeps the ciphertext, and the output says so). Refuses a current reader (`readers remove` first). Audit event `vault.remove_person` (`person`, `roster_entry`, `deleted_data`), one commit. Output: `org`, `email`, `person`, `removed_from_roster`, `deleted_data`, `data_left`, `folder`, `written`. Needs an identity; anyone with push access can run it. |
| `vault compact` | Git vault only, and only for someone who holds the vault's current `all` key (exit 1 otherwise). Appends a `vault.compact` audit event with `commits_before` and commits it, then replaces the remote branch's history with one commit holding every current file, pushed with a lease on the head this clone fetched: if anyone pushed meanwhile, nothing is replaced and it fails as a conflict. Output: `commits_before`, `commits_after` (1). Every other clone finds at its next sync that its history shares no commit with the remote and clones again; no clone holds anything unpublished. Clones made earlier still hold the old history, so this is housekeeping, not deletion. |
| `doctor` | Checks `python`, `config`, `binary:age`, `binary:age-keygen`, `binary:git`, `binary:ssh-keygen`, `identity`, `reader-key`, `vault`, `readers-pin`, `scope-keys`, `scope-holders`, `team-names`, `layers`; each `ok`, `warn` or `fail`. |
| `collect [--days N] [--sources a,b] [--list-sources]` | Run the collector into `local/` (default 30 days, all sources). `--list-sources` prints the source ids and whether each store is on this machine. |
| `batches [--since Nd]` | (Re)write `local/batches/NNN.json` from the human threads, optionally only those active in the last N days. Output also carries `work_types` (the vault's shared labels, read from the copy of the vault on this machine) and `work_types_from` (`vault` or `starter-list`). |
| `episodes build [--since Nd]` | Check `local/analysis/episodes.jsonl` and merge it with the threads into `local/episodes.jsonl`. `written` is false, and nothing is written or replaced, when the analysis file has no episode lines. Reports `unanalyzed` and `partial` sessions; `--since` limits those two lists to recently active threads (match `batches --since`). |
| `summary build --period YYYY-MM` | Write `local/summaries/{period}.json`. |
| `stats --period YYYY-MM` | Print `{period, person, summary, detail}`: the numbers the `me` report uses. Writes nothing. |
| `share build [--period YYYY-MM]` | Write the shareable plaintext to `local/shared/`. Output: `files`, `removed`, `episodes`, `sensitive_held_back`, `projects_shared`, `periods`, `summary_periods`, `episode_months`. |
| `validate` | Schema and privacy gate over `local/shared/`. Output: `ok`, `files_checked`, `findings`. |
| `share show [--period YYYY-MM] [--since-last-publish]` | The consent screen: what would be shared and which readers can open it. See "What `share show` prints" below. `--since-last-publish` prints only what changed since the last publish and adds `changes` to the JSON. It also names every reader added or removed and every key rotated since the person last looked (`reader_changes`), and then takes those off the list. |
| `share publish --yes` | Check the scope keys, run the gate, encrypt, write to the vault, commit, audit. Output: `written`, `removed`, `files_written`, `files_removed`, `reencrypted_all` (true when every file was encrypted again, see Encryption), `encrypted`, `committed`, `periods`, `last_published`, `readers` (`name`, `email`, `scopes`: the scopes each reads this person through), `scopes` (what the files were encrypted to), `reader_changes` (readers added or removed and keys rotated since the person was last told), `consent` (`interactive`). |
| `readers keygen` | Create `keys/reader.key` if absent (a post-quantum key, `age-keygen -pq`), print the public key. Never overwrites. Output: `public_key`, `path`, `created`, `post_quantum` (false for an older classical key, which `readers add` refuses). |
| `readers add --name N --email E --key age1pq1... --scope all\|team1,team2` | Add a reader (the key must be post-quantum; a classical `age1...` key is refused), or give an existing reader more scopes. A scope that has a key is wrapped to the new reader by the caller, who must hold it ("only a current reader of `S` can grant it"); every generation the caller holds is wrapped. A scope without a key gets one; once the vault has an `all` key the caller must hold `all` for that. One commit; nothing is re-encrypted. A reader cannot be re-added with a different key. `notes` says who holds a key the command created: the caller, when the new reader's key is the reader key on this machine, or only the reader named. A `created` entry with `previous_generation` is a scope whose last key was retired: the entry in `keys/scopes.json` is marked `follows_retired`, nothing published before opens with the new key, the output says so, and people's tools classify it as a rotation. Output: the `readers list` document plus `granted`, `created` (`scope`, `generation`, and `previous_generation` when there was one), `notes`, `migrated`, `written`, `impact`. |
| `readers remove --email E [--no-rotate] [--retire-scope]` | Remove a reader's entry and wrapped copies and rotate every key they held (for a reader of `all`, every team key wrapped to `all` too). The caller must hold those keys. `--no-rotate` skips the rotation. Removing the last holder of `all`, or of a scope with no `all` key above it, is refused unless `--retire-scope` is given: the scope is then retired (no new generation), and `--no-rotate` cannot be combined with it. Output adds `held`, `rotated` (`scope`, `from_generation`, `generation`, `retired`, `holders`), `rotate`, `retired` (scope names), `impact`. |
| `readers rotate --scope S` | Give one scope a new key, wrapped to the sealed holder list of the generation it replaces. Rotating `all` rotates every team key wrapped to it. The caller must hold the scope. Output adds `rotated`, `impact`. |
| `readers add-scope --scope T[,T]` | Give teams a key before they have a reader of their own, wrapped to the `all` key only. The caller must hold `all`. Output adds `created`, `existing`, `impact`. |
| `readers recover --scope S --accept-lost-history [--name N --email E --key age1pq1...]` | For a scope whose current key nobody can open: start the next generation without it, held by the caller (the reader key on this machine) or by the reader named. Needs push access and no key. Refused when the caller's reader key opens the current generation, and for a team scope that is wrapped to a current `all` key (a reader of `all` rotates it; when `all` itself is lost, recover `all`). Without `--accept-lost-history` it prints what is lost and exits 1. The lost generation is marked `retired` and `lost`, the new one `recovered`; recovering `all` does the same for every team scope that only readers of `all` held (new key wrapped to the new `all` key only), and leaves a team scope with a reader of its own as it is (`not_through_all`). Readers listed for a recovered scope lose that listing. Audit event `readers.recover` (`recovered`, `from_generations`, `holder`, `dropped`). Every person is blocked until `readers confirm`. Output adds `scope`, `holder`, `recovered` (`scope`, `from_generation`, `generation`), `dropped`, `holders_before`, `not_through_all`, `notes`, `impact` (`always` true). |
| `readers migrate` | For a vault in the earlier format (`scope` in `readers.json`, no `keys/`): make one key per scope named there, wrapped to the readers listed for it. `readers add` does this first when needed. |
| `readers list` | `readers`, `scopes` (each with `single_holder` and `recovered`), `history` (each with `lost`, `recovered`, and `signed` with `signature_state`: what the vault says signed that generation, checked against the keys the same file lists; `signed`, `bad`, `missing`, `unchecked` or empty when nothing could sign it. That is the vault's own consistency; whether those keys are the ones a person accepted is `pin_changes[].signature`), `listed_without_key`, `single_holder` (scopes with exactly one holder that are not held through `all`; the plain output warns "add a second reader so a lost key does not lock the vault"), `pinned_scopes`, `encrypt_to`, `pin`, `pin_matches`, `pin_changes`, `readers_who_can_read_you`, `pending_changes`. |
| `readers confirm` | Pin the scope keys this person encrypts to now, record the readers as seen, and clear the `readers` and `readers-changed` notices. Needed after a key change that is not accepted on its own (not signed by the previous key, not checkable, a `readers recover` generation, a key changed without a new generation), and after `vault init` on a vault that already had readers. Output adds `previous_pin`, `changed`, `confirmed_changes`, `shown`. |

Readers (all of these read `cache/reader/`, so `sync` comes first; `memory` and `trends` read the vault directly):

| Command | Does |
| --- | --- |
| `sync` | Pull the vault, unwrap the scope keys this reader holds, rebuild `cache/reader/` from what they open. Output: `counts` (`published`, `unreadable`, `missing`, `readers`), `people` (state `published`, `unreadable`, `missing` or `reader`), `shared`, `reader_key`, `scope_keys` (`scope`, `generation` of each key held), `files` (`decrypted`, `reused`), and a `note` when there is no key. The cache keeps `opened.json`: the sha256 of every ciphertext it opened and the keys held then. A file whose ciphertext is unchanged is copied from the previous cache instead of decrypted again, unless the reader no longer holds a key it held then. |
| `query people\|coverage\|episodes\|usage\|summaries\|augmentations\|habits` | JSON over the cache. `people` carries each person's `state` and `counts`; every other result carries `scope` (`published`, `unreadable`, `missing`, `readers`: lists of person slugs) and `filters`. |
| `report inputs (--since Nd \| --period YYYY-MM) [--person P]... [--team T] [--recent N] [--top N] [--summary]` | One document with every number the report mode uses: `period`, `coverage` (`published`, `missing`, `unreadable`, `readers`, `people`, `gaps`), `totals`, `usage`, `people`, `augmentations`, `habits`, `token_data`, `private`. `--summary` (for a large team) adds `view: "summary"` and `teams` (`[{team, people, published}]`), keeps `period`, `totals`, `usage`, `habits` and `token_data`, cuts `coverage` to the four lists plus `gap_counts` and `people_with_gaps`, `augmentations` to the 25 most widely used items (with `items_total`, no `people_list`), and each person to `totals`, `work_types` and `sources` as episode counts, three `top_augmentations` and `private`. |
| `report save --dir DIR [--team-md] [--allow-small-team]` | Validate `DIR/report.json`, fill `id`, `generated_at`, `generated_by`, render the report page from the reader cache (`scripts/reportdoc.py`, `templates/report.html`), encrypt the three files (`report.json`, `report.md`, `report.html`), store them, audit, commit. `--team-md` also stores `DIR/team.md` unencrypted. It refuses the file when it names a person, and is blocked when fewer than four people published data in the report's period (`coverage.published`), because counts over so few people identify them; `--allow-small-team` accepts that and is recorded in the audit line. Output includes `small_team_accepted`. |
| `report html` | Write each cached report's page (`cache/reader/reports/ID/report.html`, rendered from the cache when the vault holds none) and a paginated `cache/reader/reports/index.html`. Output: `index`, `reports`, `rendered`, `warning`. |
| `report me (--period YYYY-MM \| --since Nd)` | Write the person's private page over their own `ok` episodes, summaries and coverage to `local/reports/html/NAME.html`, with an `index.html` of every private page. Nothing is published. Output: `path`, `index`, `episodes`, `sessions`, `period_start`, `period_end`. |
| `report list` / `report show ID` | Reports in the cache; one report as `{report, markdown, team_markdown}`. `report list` also gives `team_md_only`: reports this key cannot open whose unencrypted `team.md` was cached; `report show` returns those with `report` null and `markdown` empty. |
| `memory add --subject-type org\|team\|person [--subject S] --fact TEXT [--source S]` | Append a fact (default source `chat`). |
| `memory list [--subject-type T] [--subject S] [--all]` / `memory forget ID` | Current facts (`--all` includes forgotten ones); mark one forgotten. |
| `trends add --title T --description D --category C --confidence X --period-start D --period-end D [--data JSON]` | Record a trend with status `detected`. |
| `trends list [--status S] [--min-confidence X]` / `trends set-status ID detected\|notified\|dismissed` | Current trends; change one's status. |

`query` flags:

| Flag | Applies to | Meaning |
| --- | --- | --- |
| `--since Nd` | all but it changes nothing for `people` | Episodes by `started`, coverage by window end, summaries by period. Not with `--period`. |
| `--period YYYY-MM` | same | One calendar month. `habits` without it uses the latest period that has a summary. |
| `--person P` (repeatable), `--team T` | all | Person slug or email; people on a team. |
| `--source S` | `episodes`, `usage`, `coverage` | Thread source name. |
| `--work-type LABEL`, `--activity A` | `episodes`, `usage` | Exact match. |
| `--by week\|month\|person\|source\|work_type\|activity\|team` | `usage` | Group key. A person on two teams counts in both teams. |
| `--limit N`, `--fields a,b` | `episodes` | Most recent N (default 200), newest first; only these episode fields. |

A flag used with a `query` it does not apply to is a handled failure (exit 1). Usage metrics are `episodes`, `sessions`, `tool_calls`, `tokens`, `active_minutes`, `people`. Lists of people are always sorted by person slug, never by a number.

Scheduling, the dashboard and updating (see `modes/schedule.md`, `modes/dashboard.md`, `modes/update.md`):

| Command | Does |
| --- | --- |
| `schedule install [--weekday mon\|tue\|wed\|thu\|fri\|sat\|sun] [--hour H] [--days N] [--dry-run]` | Schedule `schedule run --days N` once a week for this user: a LaunchAgent on macOS (`~/Library/LaunchAgents/io.agentscan.collect.plist`), one marked line in the user's crontab on Linux. Defaults: Monday, 09:00 local time, 8 days. Installing again replaces the entry; every other crontab line is kept as it was. When `AGENTSCAN_HOME` is set, the entry carries the data root as `paths.home()` gives it (absolute, and refused when inside this repository). `--dry-run` prints the entry and writes nothing. Any other platform is a handled failure that prints the command to schedule by hand. Output: `installed`, `dry_run`, `platform`, `mechanism` (`launchd` or `cron`), `weekday`, `hour`, `days`, `command`, `agentscan_home`, `target`, `entry`, `log`, `pending`, `rule`. |
| `schedule status` | Output: `installed`, `supported`, `platform`, `mechanism`, `unsupported_reason`, `schedule` (`weekday`, `hour`, `days`, `command`, `agentscan_home`, and `loaded` for launchd), `target`, `log`, `last_run`, `pending` (the content of `local/pending.json`, or null), `rule`. On Linux without the `crontab` command `supported` is false and `mechanism` is null, as on a platform with no scheduler, and `unsupported_reason` says why. |
| `schedule remove` | Remove the LaunchAgent or the marked crontab line. Output: `removed`, `mechanism`, `target`. |
| `schedule run [--days N]` | What the schedule runs: collect the last N days (default 8) from every source, record the run in `local/schedule.json`, and write `local/pending.json`. It never analyzes, builds, validates or publishes. |
| `schedule ack` | Delete `local/pending.json`. Output: `cleared`. |
| `dashboard build [--since Nd] [--period YYYY-MM] [--team T] [--out PATH] [--max-episodes N]` | Reader: write one self-contained HTML file from the reader cache. With neither `--since` nor `--period` the window is everything published so far. The default path is `cache/reader/dashboard.html`, mode 0600; `--out` may point elsewhere, but not inside this repository. `--max-episodes` caps the embedded episode list (default 5000, newest first); totals always count every episode. Output: `path`, `bytes`, `inside_reader_cache`, `generated_at`, `synced_at`, `org`, `window`, `team`, `people` (`published`, `missing`, `unreadable`, `readers`), `totals`, `episodes_embedded`, `episodes_total`, `episodes_truncated`, `warning`. |
| `update check` | Describe the tool's own checkout and compare it with `origin` after a fetch: `version`, `repo`, `branch`, `commit`, `clean`, `changed_files`, `untracked`, `remote`, `upstream`, `fetched`, `fetch_error`, `state`, `explain`, `behind`, `ahead`, `incoming`, `can_apply`. Offline or no remote is a state, not a failure. |
| `update apply` | `git pull --ff-only` when the tree is clean and origin is ahead, then, when this copy is an installed app, run the updated code's `install --refresh` (a copied skill is refreshed, a newly supported coding agent gets its entry), then run `doctor`. It never merges, rebases or discards local changes: uncommitted changes, a diverged or detached checkout, no remote and an unreachable origin are handled failures. Already up to date still runs `doctor`. Output: `updated`, `repo`, `branch`, `from`, `to`, `commits`, `version_before`, `version_after`, `install` (null for a plain checkout; else `ran`, `detail`, `links` = `[{path, method, action}]`), `doctor`. |
| `install [--dry-run] [--no-path] [--add-to-path] [--agents A,B] [--copy] [--here] [--ref REF] [--refresh]` | Make the copy this command runs from (the app) usable from everywhere; `install.sh` runs it after putting the code in place. For every coding agent found on the machine (its config folder exists) it puts the skill at user level: one entry in `~/.agents/skills` when an installed agent reads that location, and one in the agent's own skills folder where `apppaths.agents()` names one. An entry is an absolute symbolic link to `<app>/.agents/skills/agentscan`, or a copy where that table says so and everywhere with `--copy`. An existing `agentscan` entry this installer did not create is left alone and reported (`action` `skipped`, `state` `foreign`). It writes the launcher `~/.local/bin/agentscan` (not with `--no-path`; an existing file that is not the launcher is left alone), reports whether that folder is on PATH and prints the exact line for the person's shell, and edits a profile only with `--add-to-path` (one marked line; zsh, bash, fish, else `~/.profile`). It reports missing `age` and `ssh-keygen` and installs neither. It lists hooks and scheduled entries that record another copy's script and suggests `auto repair`; it does not change them. Everything created is recorded in `install.json` beside the app. Refused: a copy inside a plugin cache; an app inside the data root; a copy that is neither the default app directory nor recorded, unless `--here`. `--refresh` repeats the last install's choices and is what `update apply` runs. Output: `dry_run`, `app`, `ref`, `commit`, `state_file`, `links` (`id`, `path`, `method`, `action` = `create`, `update`, `unchanged`, `kept` or `skipped`, `state`, `serves`, `note`), `agents` (`agent`, `label`, `present`, `selected`, `via`), `launcher`, `path` (`folder`, `on_path`, `shell`, `profile`, `line`, `added`), `path_change`, `binaries`, `auto`, `notes`. It never reads or writes the data root. |
| `install status` | Read only. Output: `installed`, `app`, `stable`, `unstable_reason`, `ref`, `commit`, `state_file`, `installed_at`, `updated_at`, `launcher` (`path`, `state` = `ok`, `stale`, `missing` or `foreign`), `path`, `links` (per location, `state` = `linked`, `copied`, `stale`, `missing` or `foreign`), `agents` (per coding agent, `state` as for links, or `agent not installed`), `auto` (every script path a hook or the scheduled entry records: `where`, `path`, `script`, `here`), `hooks_point_here`, `notes`, `binaries`. |
| `uninstall [--dry-run] [--with-auto] [--purge-data --yes-delete-my-data]` | Remove exactly what `install.json` lists: links, unmodified copies, the launcher, the PATH line, folders the install created that are now empty, and the record. An entry that changed since it was installed is left and reported. It stops (exit 1) while a hook or scheduled entry records this copy, unless `--with-auto`, which runs `auto disable` and `schedule remove` first. The app directory is left in place and its path printed. The data root is not touched, unless `--purge-data` is given together with `--yes-delete-my-data`. Output: `dry_run`, `app`, `removed`, `left`, `path_line`, `auto`, `hooks_remaining`, `data` (`path`, `purged`), `state_file`, `app_note`. |
| `root` | What the router skill uses to find its project root. Prints the directory; with `--json`: `root` (this copy, or the installed app when this copy is in a plugin cache and an installed app exists), `running_from`, `installed`, `stable`, `stable_install`, `hint` (one line telling the person to run the installer, when this copy is in a plugin cache and no installed app exists; else empty). |

Every scheduling output carries `rule`. For the weekly collect: the schedule only collects, analysis happens when the person next runs the analyze mode, and nothing is published without their explicit yes. For the hourly tick it says that automatic mode owns the entry. Scheduled reports do not exist (see `docs/PLAN.md`).

There is one scheduled entry and it has two forms: the weekly collect (`schedule install`, `schedule.kind` = `weekly-collect`) and the hourly tick (`auto enable`, `auto-tick`: `auto tick --trigger schedule --quiet` at minute 7 of every hour, output appended to `local/auto.log`). Both use the same LaunchAgent label, and in a crontab each has its own marker comment and installing one replaces the other. `schedule install` is a handled failure while automatic mode is on. `schedule status` gives `schedule.kind` and, for the hourly tick, `schedule.minute` with `weekday`, `hour` and `days` null.

Automatic mode (see `modes/auto.md`, and "Automatic mode" below for what a tick does):

| Command | Does |
| --- | --- |
| `auto enable [--share on\|off] [--analyze on\|off] [--harness NAME] [--notices-only] [--dry-run]` | Install a hook in every coding agent present that has one (see `docs/HOOKS.md`), make the scheduled entry the hourly tick, and record the choices and the time in config `auto`. Defaults: `--analyze on`, `--share off`; a flag left out keeps its value when automatic mode is already on. `--share on` is the standing consent to publish; it needs an identity, a vault, scope keys the person's tool accepts (a pending confirmation refuses it) and a reader who covers the person. `--harness` names the adapter for the unattended analysis (`claude`, `codex`, `gemini`, `copilot`, `qwen`, `opencode`); without it the first one on PATH is used. `--dry-run` writes nothing. Output: `enabled`, `dry_run`, `share`, `analyze`, `harness`, `harness_used`, `harness_note`, `readers`, `changes` (per file: `harness`, `path`, `action` = `create`, `update`, `unchanged` or `refused`, `entries` = `[{event, command}]`, `backup`, `note`), `schedule` (as `schedule install`, with `kind`, `minute`, `changed`, `replaces_weekly_collect`, or `error`), `explain`, `consented_at`, and `hooked` (harness names left with an entry), `fallback` (`installed` or `unavailable`), `fallback_reason`, `warnings`. When the hourly entry cannot be installed (no `crontab` command, a platform without launchd or cron) and at least one hook was installed, automatic mode is still turned on, `fallback` is `unavailable` and `warnings` says that tools without a hook are not covered; when no hook was installed either, the command exits 1 and turns nothing on. `--notices-only` does not turn automatic mode on: it installs only the session-start entry (`auto notice`) in each harness that can show a hook's line (not Cursor or Antigravity), installs no session-end entry and no hourly entry, sets config `auto.notices_only`, and, when automatic mode was on, turns it off and removes the hourly entry. It does not go with `--share`, `--analyze` or `--harness`. Its output has `enabled` false, `notices_only`, `hooked`, `changes`, `warnings`, `explain`, `was_enabled`, and `fallback` `not-installed`. |
| `auto disable` | Remove our entries from every coding agent's config, remove the hourly entry (a weekly collect is left alone), set `auto.enabled`, `auto.share` and `auto.analyze` to false and clear `consented_at` and every notice except `readers-changed` (news about who can read stays until it has been shown). A `readers` notice that the session-start look at the vault recorded is kept too. Output: `enabled`, `was_enabled`, `was_notices_only`, `changes`, `schedule`, `note`, `notices_note` (every hook is gone, where a change of readers is seen from now on, and how to keep the session-start notice alone). Nothing in the vault changes. |
| `auto repair [--dry-run]` | Rewrite the hook entries and the scheduled entry that are installed so that they record this copy's script and this interpreter: for a person who enabled automatic mode from a clone and then ran the installer. It adds no entry where there was none, keeps `auto.*` in config as it is (a notices-only install stays notices-only, a weekly collect keeps its day, hour and days), and collects or publishes nothing. Refused from a plugin cache, and when the installed entries carry another `AGENTSCAN_HOME` than this run would write. Output: `dry_run`, `script`, `interpreter`, `changes` (as `auto enable`), `schedule`, `repaired`, `nothing_installed`. |
| `auto status` | Output: `enabled`, `notices_only`, `fallback` (`installed`, `unavailable`, or `not-installed` when automatic mode is off or the entry is missing), `fallback_reason`, `warnings`, `share`, `analyze`, `consented_at`, `harness`, `harness_used`, `harness_note`, `settings`, `harnesses` (one row per tool the collector reads: `harness`, `label`, `state` = `hooked`, `present`, `present, no hook mechanism` or `absent`, `path`, `events`, `note`), `schedule` (`installed`, `mechanism`, `kind`), `tick_running` (another process holds the tick lock), `last_tick`, `last_collect`, `last_analysis`, `last_build`, `last_publish`, `last_published`, `analysis_waiting`, `notices`, `waiting_for`, `log`. No network. |
| `auto tick [--detach] [--trigger NAME] [--quiet]` | Do whatever is due, at most once per `min_interval_minutes`. `--detach` starts the tick as a detached background process (new session, output to `local/auto.log`) and returns at once; hooks always use it. `--trigger` is recorded (`claude`, `codex`, ..., `schedule`, `manual`) and decides what a hook prints (`{}` for the harnesses whose hooks must print JSON, nothing otherwise). Output: `ran`, and when it did: `trigger`, `at`, `steps` (`collect`, `analyze`, `build`, `publish`, each with `status` = `ok`, `skipped`, `failed` or `blocked`, and `reason`), `notices`; when it did not: `reason`. |
| `auto run [--trigger NAME] [--quiet]` | A tick now, ignoring the minimum interval. Everything else is as `auto tick`. |
| `auto notice [--trigger NAME]` | Print at most one short line: who can read the person's data changed, a key needs their confirmation, automatic mode needs them, or the one-time note that it was turned on; otherwise nothing. Session-start hooks and the router's Session start step run it. Before printing, when a vault and an identity are configured and whether automatic mode is on or off, it looks at the vault for reader and key changes (`access.watch`): at most once an hour (`cache/readers-watch.json` holds the time of the last look), each git call limited to 5 seconds, and silent when the vault cannot be reached (the next look is an hour later). What it finds goes into the `readers-changed` notice, or into a `readers` notice when the change needs a confirmation; that one stays until `readers confirm`. With a harness as trigger the line is wrapped the way that harness shows a message to the user (`{"systemMessage": ...}` for Claude Code, Codex, Gemini CLI and Qwen Code; `{"additionalContext": ...}` for Copilot CLI; `{}` for Cursor and Antigravity, which have no documented way to show one). |
| `auto log [--lines N] [--publishes N]` | The last N lines of `local/auto.log` (default 40). `--publishes N` adds what each of the last N automatic publishes sent, in the form of `share show`. Output: `log`, `lines`, `publishes`. |

`auto notice` and `auto tick --detach` are answered before the other command modules are imported, so a hook costs one Python start. Once an hour at most, `auto notice` also syncs the vault (see "What a person is told").

The dashboard page makes no network request: styles, script and data are inline, a Content-Security-Policy meta tag forbids everything else, and the embedded JSON has `<`, `>`, `&`, U+2028 and U+2029 escaped. People are listed by person slug everywhere. The file holds decrypted episode text, so it is as sensitive as the reader cache; it sits inside that cache by default so the next `sync`, which rebuilds the cache, removes it.

## The installed app

A person who uses agentscan has one copy of this repository at a fixed place, the app directory, put there by `install.sh`. It is system layer: code only, no user data. `scripts/apppaths.py` builds every path below and `docs/install.md` is the user guide.

| Path | What |
| --- | --- |
| `<data home>/agentscan/app/` | The app: a git checkout. `<data home>` is `XDG_DATA_HOME` when absolute, else `~/.local/share`. `AGENTSCAN_APP` or the installer's `--dir` name another place |
| `<app>/../install.json` | The install record, beside the app and never inside it (a file inside would make the checkout dirty and stop `update apply`) |
| `~/.local/bin/agentscan` | The launcher: `exec <recorded python> <app>/scripts/agentscan.py "$@"`, falling back to `python3` on PATH when that interpreter is gone |
| `~/.agents/skills/agentscan`, `~/.claude/skills/agentscan`, ... | The skill at user level, per `apppaths.agents()` |

`install.json` (indent 1, sorted keys): `version` (1), `app`, `ref`, `installed_at`, `updated_at`, `python`, `copy`, `agents` (the `--agents` choice, or empty for all), `launcher` (`path`, `created_dirs`; null when not installed or not ours), `path_entry` (`file`, `line`, `created_file`; null when no line was added), `links` (per entry: `id`, `label`, `path`, `method` = `symlink` or `copy`, `target`, `sha256` for a copy, `created_dirs`). The app is the copy the command runs from, so `install.json` is read at `<that copy>/../install.json` and counts only when its `app` names that copy.

`install.sh [--dir PATH] [--ref REF] [--from PATH] [--dry-run]` plus every flag of `install`, which it passes on. It needs git and Python 3.9 or newer (`AGENTSCAN_PYTHON` names one), stops when either is missing, checks for `age`, `age-keygen` and an `ssh-keygen` with `-Y` and, when one is missing, prints the command that installs it on this machine (`brew`, `apt-get`, `dnf`, `pacman`, `apk`, `port` or `winget`, else the age project page) and carries on, since collecting and analysing work without them; it never runs sudo, clones `AGENTSCAN_REPO_URL` (default: this repository on GitHub) at `--ref` (default `main`), and fast-forwards an existing checkout or stops when that checkout has local changes. `--from PATH` clones a local checkout and lays that checkout's uncommitted files on top (listed in `<app>/.git/agentscan-overlay`, taken out again before the next update). It then runs `agentscan.py install --here --ref REF`.

Rules:

- The app directory and the data root never contain each other. `install.sh` and `install` both refuse.
- A script path inside a coding agent's plugin cache (a path containing `/.claude/plugins/`) is never recorded by a hook or a scheduled entry: `auto enable`, `auto repair`, `schedule install` and `install` exit 1 there with a message that names the installer. A temporary directory is not refused, because nothing distinguishes one reliably and the tests run from one.
- `update check` and `update apply` act on the copy they run from: the app through the launcher, a clone in a clone. `AGENTSCAN_REPO` overrides both.
- The router skill finds its root by resolving the real path of its own file and walking up; when that finds nothing (a copied skill), by `agentscan root`, then by `app` in `install.json` at the default place.

## Local layer (`AGENTSCAN_HOME`, default `~/.agentscan`)

`paths.home()` is the data root as an absolute path (`~` expanded, a relative value resolved against the working directory). A data root inside this repository is refused with a `UserError` before anything is read or written.

```text
config.json
keys/reader.key                       age identity, mode 0600, readers only
local/threads/{source}/{thread}.json  one normalized session (see Thread)
local/coverage.jsonl                  one line per collect run and source (see Coverage)
local/inventory.json                  names of installed skills, commands, agents, MCP servers
local/batches/NNN.json                analysis input, regenerated by `batches`
local/analysis/episodes.jsonl         written by the analyze mode (see AnalysisEpisode)
local/analysis/narrative/{period}.json  written by the analyze mode (see Narrative)
local/episodes.jsonl                  built by `episodes build` (see Episode, plus local-only fields)
local/summaries/{period}.json         built by `summary build`
local/reports/                        the person's private reports (Markdown), and report drafts
local/shared/                         plaintext mirror of what is or will be in the vault under people/{person}/
local/publish-state.json              what the last publish wrote: {version, vault, person, scopes_fingerprint,
                                      scopes: [{scope, generation, public_key}], last_published,
                                      files: {rel: sha256 of the plaintext}}
local/published/                      plaintext copy of what the last publish sent (same layout as local/shared/, no status.json)
local/auto.json                       automatic mode's state (see below)
local/auto.log                        one line per step of every tick; counts, names and times
local/auto.lock                       held (fcntl) while a tick runs
local/auto-notice.json                {schema_version, notices: [{kind, since, message, detail, once}]}; absent when empty
local/auto-analyze.json               the work order of the last unattended analysis: thread hashes and paths
local/auto-publishes.jsonl            one line per automatic publish: {at, consent, files_written, files_removed,
                                      reencrypted_all, periods, readers, changes}
local/schedule.log                    stdout and stderr of every scheduled run (the launchd or cron entry appends to it)
local/schedule.json                   {schema_version, last_run}: the last `schedule run`, whether it succeeded or failed
local/pending.json                    written by `schedule run`, deleted by `schedule ack`: collected, not yet analyzed
cache/vault-{hash}/                   git vault clone; cache/vault-{hash}.lock beside it
cache/seen-readers.json               who could read this person when they were last told: {vault, person, readers}
cache/readers-watch.json              when `auto notice` last looked at the vault: {vault, person, checked_at, ok, state}
cache/reader/                         decrypted view of the vault, same layout without `.age`
cache/reader/index.json               what the last sync found (see below); written last
cache/reader/dashboard.html           written by `dashboard build`; decrypted content, removed by the next sync
cache/reader.building-{pid}/          where a sync builds the next cache before swapping it in
```

`local/publish-state.json` is how a publish knows what changed: a file is written when its plaintext hash differs from the recorded one, when it is absent from the vault, or when every file has to be encrypted again (see Encryption: a scope new to the person, a broken chain, or a key replaced in place). `scopes` records the keys of the last publish; a state without it counts every key as new once. A state recorded for another vault or person is ignored.

`local/schedule.json`'s `last_run` is `{at, ok, days}` plus, on success, `sessions`, `human_sessions`, `automated_sessions`, `prompts`, `threads_written`, `secrets_redacted`, `sources` (source id to session count) and `notes`; on failure, `error`. `local/pending.json` holds the same counts with `schema_version`, `date` (local date of the latest run), `collected_at`, `days`, `captured_start`, `captured_end`, `sources`, `notes`, `first_collected_at` and `runs` (scheduled runs since the last `ack`). Neither file holds prompt text.

`local/auto.json`: `{schema_version, last_tick: {at, trigger, finished, steps: {collect, analyze, build, publish: status}}, collect: {last_ok, last_coverage, last}, analysis: {last_ok, last, failures, retry_after, threads}, build: {last_ok, last}, publish: {last_ok, last, failures}, hooks: {created: [paths of config files an install created]}}`. Each `last` is that step's record from the latest tick: `at`, `status`, `reason` and counts. Notice kinds, in the order `auto notice` picks from: `readers` (a publish is waiting for `readers confirm`), `readers-changed` (shown once; `detail.events` = readers added or removed and keys rotated, see Readers; written by any command that checks the scope keys, automatic mode or not, and kept by `auto disable`), `gate` (`detail.rules` = rule name to count), `conflict`, `publish`, `analysis`, `enabled` (shown once). None of these files holds prompt text, the text a gate rule matched, or a reader's key. `local/auto-publishes.jsonl` does hold episode objectives and summaries: it is the person's own record of what was sent.

`cache/reader/index.json`: `{schema_version, synced_at, vault: {type, url}, org, reader_key, scope_keys: [{scope, generation}], counts: {published, unreadable, missing, readers}, people: [{person, name, email, role, teams, state, periods, last_published, files}], shared: {reports, reports_unreadable, facts: "ok"|"absent"|"unreadable", trends, trends_unreadable}, note?}`.

`config.json`:

```json
{"version": 1,
 "identity": {"email": "a@x.com", "name": "A", "role": "engineer", "teams": ["platform"]},
 "vault": {"type": "path", "url": "/abs/path"},
 "pinned_scopes": [{"scope": "all", "generation": 1, "public_key": "age1...", "signing_key": "ssh-ed25519 AAAA..."}],
 "seen_scopes": [{"scope": "all", "generation": 1, "public_key": "age1...", "signing_key": "ssh-ed25519 AAAA..."}],
 "share": {"projects": false},
 "auto": {"enabled": false, "share": false, "analyze": false, "consented_at": "", "harness": "",
          "min_interval_minutes": 60, "publish_every_hours": 24, "analyze_min_new_sessions": 3, "analyze_max_age_hours": 24,
          "analyze_max_sessions": 25, "analyze_timeout_minutes": 20, "notices_only": false},
 "salt": "<32 hex, generated once>"}
```

`identity.teams` and the scope names in `pinned_scopes` are normalized team names (see "Team names" under Readers); a file written before that rule is rewritten in the one spelling the first time it is loaded. `auto.notices_only` is true when `auto enable --notices-only` installed the session-start notice alone. `salt` is never printed by `config show` or `config set`. `pinned_scopes` is null until the person joins a vault or confirms. A `readers_changes` key left by an earlier version is dropped on load. `auto` is written by `auto enable` and `auto disable` only. `share` true is the standing consent to publish; `consented_at` is when it (or the choice not to share) was last recorded. `harness` is the adapter the person chose for unattended analysis, "" for the first one found. The six numbers are defaults a person may change by hand: minutes between ticks, the hours between automatic publishes, how many sessions must be waiting before an analysis starts, the age at which one waiting session is enough, the most sessions one run analyzes, and the hard timeout of a run.

`person` everywhere is the slug of the identity email: lowercase, every character outside `[a-z0-9]` replaced by `-`, runs collapsed, trimmed (`Ann.Lee@x.com` -> `ann-lee-x-com`).

## Records

Every record has `"schema_version": 1`. Schemas live in `schemas/{name}.json` and are strict (`additionalProperties: false`) at every object level for everything that can enter a vault. The exceptions, enforced by `tests/test_layers.py`:

- free-form objects: `report.sections`, `report.totals`, `trend.supporting_data`, `audit.data`;
- typed maps from a free key to a checked value: `episode.work_mix`, `episode.signals`, `summary.work_mix` (name -> count), `inventory.skills`, `inventory.commands`, `inventory.mcp_servers` (tool -> list of names).

`report.coverage` is strict: three required lists of person slugs and one optional list, `readers`. Every top-level property of every schema is required.

**Thread** (`local/threads`, local only, no schema file). The collector's normalized session:

```json
{"schema_version": 1, "id": "<native session id>", "thread": "<sha256(salt + source + id)[:16]>",
 "source": "claude-code", "project": "billing-api", "started": "...Z", "ended": "...Z", "active_minutes": 42,
 "models": ["..."], "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0},
 "prompts": [{"n": 1, "ts": "...Z", "text": "<redacted, clipped>", "work": {"edit:code": 3, "bash:test": 1},
              "uses": {"skill:name": 1, "mcp:name": 2, "agent:Explore": 1}}],
 "subagents": [{"type": "", "goal": ""}], "tools": {"Edit": 3}, "skills": {"name": 1},
 "mcp_servers": {"name": 2}, "slash": {"/cmd": 1}, "signals": {"test": 1},
 "automated": false, "first_prompt_fingerprint": "<sha256>"}
```

A prompt's `uses` counts the skills, MCP servers and sub-agent types its calls used (`skill:`, `mcp:`, `agent:` and the name), so an episode lists only the names its own prompts used. An MCP server a log names only by a UUID (a connector added through claude.ai) is recorded under a label from `scripts/collect/connectors.py`: the service its tool names belong to, such as `Gmail (claude.ai connector)`, else `connector 1a2b3c4d (claude.ai connector)`. Model names in angle brackets (`<synthetic>`, Claude Code's placeholder for messages it wrote itself) are left out of `models`.

Work kinds: `edit:code|docs|config|data|other`, `bash`, `bash:test|build|commit|pr`, `read`, `skill`, `mcp`, `mcp:pr`, `subagent`, `plan`, `todo`, `other`; a `sub:` prefix means a sub-agent did it. `bash:pr` is a shell command with `gh pr create` or `gh pr merge`. `mcp:pr` is an MCP tool call whose tool name contains `create_pull_request` or `merge_pull_request` (the names GitHub's MCP server uses); it also counts in the thread's `mcp_servers` and adds one to its `pr` signal. In an episode's `work_mix` it is folded into `mcp`, so the kind stays local. A thread is `automated` when its first prompt appears five or more times across the collected threads, or when its first prompt starts with `[agentscan:auto]`, the marker line of the prompt agentscan's own unattended analysis uses (`modes/auto-analyze.md`). Automated threads are kept, counted in coverage and left out of batches and analysis.

**Coverage** (`coverage`): `{schema_version, person, source, captured_start, captured_end, sessions, automated_sessions, scanned_at}`. `source` is a thread source name (one collector source id can write several: `copilot` writes `copilot-cli`, `copilot-vscode`, `copilot-chat`).

In the shared copy, `sessions` leaves out every session whose episodes are all sensitive: `share build` subtracts each such session from every window of its source that its time span (first episode `started` to last `ended`) touches, never going below `automated_sessions`. A count that included it would tell a reader which tool the held-back session was in. A session with at least one `ok` episode is visible and stays counted. The local `coverage.jsonl` keeps the collector's counts. An automatic tick records a scan window once a day, not once per tick (`collector.collect(..., record_coverage=False)` in between), so the file does not grow by a line per tool per hour.

`collect` may run before an identity is set. The local `coverage.jsonl` and `inventory.json` then carry `"person": ""`; `share build` overwrites `person` with the configured slug in every coverage line, the inventory, every episode and every summary, so nothing shared depends on when the identity was set.

**AnalysisEpisode** (what the analyze mode writes, one per line):

```json
{"thread": "<thread hash>", "ordinal": 1, "first_prompt": 1, "last_prompt": 7,
 "objective": "Build the CSV export", "summary": "One or two manager-safe sentences.",
 "sensitivity": "ok", "work_type": "Feature work", "activity": "coding", "ticket": ""}
```

`sensitivity` is `ok` or `sensitive`. `activity` is one of `coding, debugging, review, testing, planning, research, writing, data, ops, config, other`. `ticket` is optional; no other keys are accepted. Episodes of one thread must not overlap and ordinals run 1, 2, 3 with no gap.

**Narrative** (what the analyze mode writes per period): `{workflows: [{title, description, episodes}], patterns: [{name, evidence}], try_next: [{title, why}]}`. Exactly these keys, no empty strings, at most three `try_next`.

**Episode** (`episode`, shareable form):

```json
{"schema_version": 1, "id": "<thread>:<ordinal>", "person": "ann-lee-x-com", "source": "claude-code",
 "thread": "<thread hash>", "ordinal": 1, "objective": "", "summary": "", "sensitivity": "ok",
 "work_type": "", "activity": "coding", "ticket": "", "project": "",
 "started": "...Z", "ended": "...Z", "active_minutes": 12, "prompts": 7, "tool_calls": 31, "tokens": 0,
 "models": [], "work_mix": {"edit:code": 20}, "skills": [], "mcp_servers": [], "subagents": 0,
 "signals": {"test": 2}}
```

The local file `local/episodes.jsonl` holds the same shape for every episode including sensitive ones, plus local-only keys `session_id`, `first_prompt`, `last_prompt`. Sharing drops those keys, drops sensitive episodes, and blanks `project` and `ticket` unless `share.projects` is true in config (`config set --share-projects on`, each person's own choice) and `policy.share_projects` is true in the manifest (`vault policy --share-projects on`, the vault owner's choice). The policy is `false` in every vault `vault init` creates. Turning either switch off blanks the names again at the person's next build and publish; earlier versions of the files stay in a git vault's history.

### How an episode's numbers are computed (`scripts/episodes.py`)

- **`tokens`** counts input plus output tokens only. Cache reads and cache writes are excluded: cache reads dominate the total and only some tools report them, which would make sources incomparable. The thread keeps all four counts. A thread's input + output total is split over its episodes by each episode's share of the thread's tool calls; by prompt share when the thread recorded no tool calls. 0 when the source has no token data.
- Every split is in whole units by largest remainder (ties to the earlier episode), so the episodes of a fully analysed thread sum to the thread total exactly. Prompts no episode covers keep their share: a partly analysed thread does not push its totals onto the covered part.
- **`active_minutes`** is the thread's `active_minutes` split in tenths of a minute by time weight. A prompt's weight is the gap to the next prompt (to the thread's end for the last), capped at 15 minutes, the collector's idle cap. Without usable timestamps the split is by prompt share.
- **`started`** is the timestamp of the episode's first prompt; **`ended`** is the first prompt of the thread's next episode, or the thread's `ended` for the last one.
- **`prompts`**, **`tool_calls`**, **`work_mix`** are counted from the prompts in `[first_prompt, last_prompt]`. `tool_calls` is the sum of every work count. `work_mix` folds `sub:` into the base kind.
- **`signals`**: `test`, `build`, `commit`, `pr`, `subagent`, `plan_mode`, `todo` are recounted from the episode's work kinds (`pr` from `bash:pr` plus `mcp:pr`, so `habits.prs` in a summary counts pull requests opened or merged through GitHub's MCP server as well as with `gh`); `clear` and `compact` from its own slash commands. `interrupt`, and any `clear` or `compact` the thread recorded outside a prompt, cannot be placed on a prompt and go to the thread's first episode.
- **`subagents`** is the number of sub-agent launches in the episode's work. **`models`** is the thread's list.
- **`skills`**, **`mcp_servers`**: the thread has names per thread, not per prompt. An episode gets the thread's names only when its own work includes that kind of call. When a sensitive episode of the same thread also made that kind of call the names cannot be told apart, so the `ok` episodes get an empty list.

**Summary** (`summary`), one per person and period (`YYYY-MM`):

```json
{"schema_version": 1, "person": "", "period": "2026-11", "generated_at": "...Z", "scanner_version": "0.1.0",
 "sources": [{"source": "", "sessions": 0, "episodes": 0, "tool_calls": 0, "tokens": 0, "has_token_data": false}],
 "totals": {"sessions": 0, "episodes": 0, "prompts": 0, "tool_calls": 0, "tokens": 0, "active_minutes": 0, "active_days": 0, "projects": 0},
 "work_mix": {"edit:code": 0},
 "work_types": [{"label": "", "episodes": 0, "tool_calls": 0, "active_minutes": 0}],
 "task_types": [{"activity": "", "episodes": 0, "tool_calls": 0, "active_minutes": 0}],
 "augmentations": [{"kind": "skill", "name": "", "calls": 0, "sessions": 0}],
 "habits": {"tool_calls_per_prompt": 0.0, "verified_edit_share": null, "plan_mode_uses": 0, "todo_uses": 0,
            "subagent_launches": 0, "peak_parallel_sessions": 0, "test_runs": 0, "build_runs": 0, "commits": 0,
            "prs": 0, "interrupts": 0, "clears": 0, "compactions": 0},
 "private": {"episodes": 0, "sessions": 0, "tool_calls": 0},
 "narrative": {"workflows": [{"title": "", "description": "", "episodes": 0}],
               "patterns": [{"name": "", "evidence": ""}], "try_next": [{"title": "", "why": ""}]}}
```

### How a summary's numbers are computed (`scripts/summary.py`)

- An episode belongs to the month of its `started`. Every number outside `private` counts `ok` episodes only; `private` counts the period's sensitive episodes, the sessions they are in and their tool calls.
- `tokens` are sums of episode `tokens`, so they are input + output as well. `sources[].has_token_data` is true when any counted thread of that source recorded input or output tokens; false means "not recorded", not "none used".
- `sessions` is the number of distinct threads with a counted episode in the period. `active_days` is the number of distinct UTC dates on which a prompt of a counted episode was sent.
- `habits.verified_edit_share`: of the prompts in counted episodes whose work includes an edit, the share whose work also includes a test or build run, to three decimals; null when no prompt has an edit.
- `habits.peak_parallel_sessions`: the largest number of counted threads whose `started..ended` intervals overlap; an interval ending at the instant another starts does not overlap it.
- `augmentations`: `kind` is `skill`, `mcp` or `agent`. Names come from the episodes, so the withholding rule above applies. `sessions` is the number of threads in the period with a counted episode listing the name. `calls` is the thread's own count, counted once, in the period of the thread's first counted episode listing the name. `agent` entries are sub-agent types, from threads with no sensitive episode that has sub-agent work.
- `narrative` comes from `local/analysis/narrative/{period}.json` when the mode wrote one, else empty lists. A malformed file is a handled failure and nothing is written.
- `generated_at` is the time the summary last changed. A rebuild that changes nothing else keeps the earlier value, so the file is byte-identical and the next publish has nothing to send for the period.

**Inventory** (`inventory`): `{schema_version, person, skills: {tool: [names]}, commands: {tool: [names]}, agents: [names], mcp_servers: {tool: [names]}}`.

**Status** (`status`, clear): `{schema_version, person, last_published, periods: ["2026-11"]}`. `periods` is every month that has shared episodes or a shared summary. A month with episodes and no summary yet is listed (the reader derives the same list from file names when a status file is absent); a month that only a scan window touches is not. Before the first publish the local copy carries `last_published: "1970-01-01T00:00:00Z"`.

**Manifest** (`manifest`, `agentscan.json`, clear): `{schema_version, org, created, roster: [{email, name, role, teams: [] (normalized team names)}], policy: {share_projects: false, work_types?: ["Feature work", ...]}}`. A `policy.readers_changes` field written by an earlier version is still accepted by the schema and ignored: there is no setting for key changes any more (see Readers). `policy.work_types` is optional (a vault made before it existed has none) and lives under `policy` because every top-level key of a schema is required. When it is set, the analyze mode uses exactly those labels plus "Other"; `vault work-types` is the only command that changes it. `vault init` and `vault join` add the acting person to the roster, readers included. A roster member with nothing in the vault is `missing` to a reader, unless their email is in `readers.json`: then their state is `reader` (see Reader cache). `vault policy` is the only command that changes `policy`. The manifest cannot be protected the way `readers.json` and `keys/` can, because everyone who joins writes their roster entry to it: anyone who can push can change the policy. For `readers_changes` a person's tool therefore remembers `confirm` once it has seen it and keeps asking until the person confirms a change back to `notify`. Each change is in the audit log, and each person's own `share.projects` stays the second switch.

**Readers** (`readers`, `readers.json`, clear): `{schema_version, readers: [{name, email, key: "age1...", scopes: ["all" | team, ...]}]}`. `key` is the reader's personal public key. The file is a directory: it grants nothing by itself. A file in the earlier format (`scope`: `"all"` or a list of teams) is read as `scopes`.

**Scopes** (`scopes`, `keys/scopes.json`, clear): `{schema_version, scopes: [{scope, generation, public_key, signing_key?, endorsement?, unsigned_predecessor?, created, created_by, retired?, lost?, recovered?, follows_retired?}]}`, one entry per generation of each scope. `signing_key` is the generation's public ed25519 signing key in OpenSSH form; `endorsement` is `null` or `{scope, generation, signature}`, the signature of the generation that vouches for this one; `unsigned_predecessor` marks the first signed generation after one that had no signing key (see "Signed key changes"). An entry with no `signing_key` was made before key changes were signed. `scope` is `all` or a normalized team name. `lost` and `recovered` are set by `readers recover` on the generation it gives up and the one it starts; `follows_retired` marks a generation made for a scope whose last one had been retired. A scope's current generation is its newest entry, unless that entry has `retired` (then the scope has no key and nobody encrypts to it).

**Holders** (`holders`, `keys/{scope}/{generation}/holders.json`, clear): `{schema_version, scope, generation, holders: [{reader: person slug, key}], mac}`. `mac` is HMAC-SHA256 over the canonical JSON of `{scope, generation, holders}` (holders sorted by `reader`) with the key `sha256("agentscan holders v1\n" + the scope's private key text)`. Only a holder of that generation's key can write a list that verifies or check one.

**Report** (`report`): `{schema_version, id, title, focus, period_start, period_end, generated_at, generated_by, people: [person], coverage: {published: [person], missing: [person], unreadable: [person], readers?: [person]}, totals: {...}, sections: {...}}`. `coverage.readers` is optional so that reports saved before it existed stay valid. `totals` and `sections` are free-form. `id` is `{period_end date}-{slug of title}` unless given. Stored with `report.md`.

**Fact** (`fact`): `{schema_version, id, subject_type: org|team|person, subject, fact, source, created, created_by, deleted: false}`. `id` is `f-` plus eight hex characters; a person subject is stored as the slug. Forgetting appends a line with the same id and `deleted: true`; the last line for an id wins.

**Trend** (`trend`): `{schema_version, id, title, description, category, confidence (0..1), period_start, period_end, supporting_data: {}, status: detected|notified|dismissed, created}`. `id` is `t-` plus eight hex characters. A status change appends a new line with the same id; the last line wins.

**Audit** (`audit`, clear): `{ts, actor, event, target, data: {}}`. `data` holds counts and names, never content.

| Event | Written by | Target | Data |
| --- | --- | --- | --- |
| `vault.init`, `vault.join` | `vault init`, `vault join` | org | `person` |
| `vault.policy` | `vault policy` (only when a value changed) | org | `share_projects` (the new value) |
| `vault.compact` | `vault compact` | (none) | `commits_before` (how many commits the history had) |
| `vault.work_types` | `vault work-types --set` (only when the list changed) | org | `work_types` (how many labels) |
| `vault.remove_person` | `vault remove-person` | the person's email | `person` (slug), `roster_entry` (an entry was removed), `deleted_data` (the folder was removed) |
| `readers.add` | `readers add` | reader email | `scopes` (granted), `created` (scopes that got their first key) |
| `readers.remove` | `readers remove` | reader email | `scopes` (held), `rotate`, `rotated` (scope names), `retired` (scopes left without a key by `--retire-scope`) |
| `readers.recover` | `readers recover` | scope name | `recovered` (scope names), `from_generations` (the lost generation of each), `holder` (email), `dropped` (readers taken off the recovered scopes) |
| `readers.rotate`, `readers.add_scope`, `readers.migrate` | `readers rotate`, `readers add-scope`, `readers migrate` | scope names, or `vault` | `rotated` or `created` (scope names) |
| `share.publish` | `share publish`, and an automatic tick | person | `files`, `periods`, `consent` (`interactive` for `share publish --yes`, `standing` for a tick) |
| `report.save` | `report save` | report id | `people` (count), `team_md`, and `small_team_accepted: true` when `--allow-small-team` was needed |
| `memory.add`, `memory.forget` | `memory add`, `memory forget` | fact id | `subject_type`, `lines` |
| `trend.add` | `trends add` | trend id | `category`, `confidence` |
| `trend.status` | `trends set-status` | trend id | `category`, `status` |

## Vault layer

```text
agentscan.json                       manifest                                   [clear]
readers.json                         readers: who they are, their personal public key, their scopes   [clear, protect it]
keys/scopes.json                     every generation of every scope's public keys and its signature  [clear, protect keys/]
keys/{scope}/{generation}/{reader}.age    that generation's private keys (age and signing), wrapped to one reader's personal key
keys/{scope}/{generation}/_all.age        a team scope's private keys, wrapped to the `all` scope key
keys/{scope}/{generation}/holders.json    who the generation was wrapped to, sealed with its key      [clear]
people/{person}/status.json                                                     [clear]
people/{person}/coverage/YYYY-MM.jsonl.age      month = the window's `captured_end`
people/{person}/episodes/YYYY-MM.jsonl.age      month = the episode's `started`
people/{person}/summaries/{period}.json.age
people/{person}/inventory.json.age
reports/{id}/report.json.age  report.md.age  report.html.age  [team.md clear, optional]
memory/facts.jsonl.age
trends/YYYY-MM.jsonl.age             month = the trend's `created`; its status changes go to the same file
.agentscan/audit/YYYY-MM.jsonl       month = the event's `ts`                   [clear]
.github/CODEOWNERS                   written by `vault init` for git vaults: how to protect readers.json and keys/, as comments
.gitattributes                       `.agentscan/audit/*.jsonl merge=union`
```

Every record under `people/` and `reports/`, and the facts and trends files, is gzipped before it is encrypted (`store.pack`): ciphertext does not compress, and git cannot delta one encrypted version against the next, so this is the only point where a record can get smaller. A reader gunzips after decrypting whenever the plaintext starts with the gzip magic bytes; a record written before packing is plain JSON or text and is read as it is. Key wraps under `keys/` are not packed. A git vault is a partial clone (git's blob:none filter): every commit, but file contents only for the version checked out, so a new reader or publisher does not download every month anyone ever republished; git fetches an old version on demand (`introduced` reads the history of `keys/scopes.json`). The server has to allow it (GitHub and GitLab do; a bare repository needs `uploadpack.allowFilter`), and without it the clone is a full one.

`{scope}` in a path is the scope's name with every run of characters outside `[a-z0-9]` as one dash; two scopes that would share a folder (`data_eng` and `data-eng`) are refused. An entry in `keys/scopes.json` may carry `retired` (a time), `lost` (declared lost by `readers recover`), `recovered` (started by `readers recover`, without the key before it) and `follows_retired` (made for a scope whose last generation had been retired, so it opens nothing published before). `{reader}` is the person slug of the reader's email.

A report's coverage lives inside `report.json`; there is no separate coverage file.

`vault/base.py`:

```python
class Vault:
    root: str                      # local directory holding the working copy
    kind: str                      # "path" or "git"
    def sync(self) -> None         # path: create the folder if absent. git: clone, or fetch and rebase (clone again when the remote's history was replaced).
    def read(self, rel) -> bytes   # FileNotFoundError when absent
    def write(self, rel, data: bytes) -> None
    def exists(self, rel) -> bool
    def list(self, rel_dir) -> list[str]          # names, sorted; [] when absent
    def remove(self, rel) -> None
    def commit(self, message, paths) -> None      # path: no-op. git: stage only `paths`, commit, push; on rejection fetch, rebase and push again, up to 8 attempts.
    def actor(self) -> str                         # config identity email, else `git config user.email`
    def introduced(self, rel, text) -> dict | None # who first committed `text` into `rel`: {commit, name, email, date}; None for a path vault
```

The git backend shells out to `git`, keeps its clone in `cache/vault-{sha256(url)[:12]}`, and holds an exclusive `fcntl` lock on `cache/vault-{hash}.lock` around clone, fetch, commit and push. An empty remote is valid: `vault init` makes the first commit and pushes `main`. When that remote's HEAD names another branch (a repository created with `master`), `GitVault.head_note` holds the text `vault init` prints: the command to run on the server, or that the host's default branch should be `main`; agentscan never changes the remote's HEAD. A clone of such a remote has no checked-out branch, and `sync` then checks out `main` when the remote has it. A clone is made beside its final folder and moved in. `GitVault.timeout`, when set, limits each git call (the session-start look at the vault sets 5 seconds). A push turned away because the remote moved on is retried up to 8 times (`PUSH_ATTEMPTS`): before each retry after the first it waits a random time up to 0.5 s doubled per attempt, capped at 15 s (full jitter), then fetches and rebases. When the remote branch shares no commit with the clone (after `vault compact`), `sync` replaces the clone with a fresh one instead of rebasing. A rebase that conflicts resets the clone and raises `vault.base.Conflict`; every command that writes runs its sync-edit-commit step once more on a `Conflict`. A path vault inside this repository is refused.

## Encryption

- `agecrypt.encrypt` runs `age -r KEY ... -o -` over stdin; `decrypt` runs `age -d -i IDENTITY`. Binary (non-armored) output. `agecrypt.generate()` makes a post-quantum key pair in memory (`age-keygen -pq` to stdout); `public_of(secret)` derives a public key.
- **People encrypt to scope keys, never to a reader.** A scope is `all` or a team name, and each has its own age key pair. Recipients for a person's files: the current public key of `all` and of each of the person's teams (config identity) that has one. Zero recipients is an error for a `git` vault and for a `path` vault that has any reader. So is a set of keys that no reader in `readers.json` holds.
- Recipients for reports, facts and trends: the current `all` key. An author who is not listed in `readers.json` as a reader of `all` (a team-scoped reader, or a vault with no `all` key) is added with their own reader key, so they can open what they wrote. A team-scoped reader therefore cannot open facts or trends others wrote, and cannot rewrite them: the command stops with exit 1.
- Clear files exist in exactly one case: a `path` vault whose readers list is empty. Files are then written unencrypted without the `.age` suffix (single-person local use). The same rule applies to reports, facts and trends. Writing one form of a file removes the other.
- **A scope's private key is never stored in clear.** The vault holds it once per reader of the scope, encrypted to that reader's personal public key (`keys/{scope}/{generation}/{reader}.age`), and for a team scope once more encrypted to the `all` key that was current when the generation was made (`_all.age`). Whoever holds `all` can so unwrap every team key.
- **Decrypting** (`scopekeys.Keyring`): unwrap, with `keys/reader.key`, every wrapped copy filed under a `readers.json` entry that has this key or under this machine's own identity; then, with the `all` keys found, every `_all.age`. A copy counts only when the key inside it has the public key `keys/scopes.json` lists. Data is then decrypted with the reader key and every unwrapped key. A file encrypted directly to the reader's own key (a vault from before scope keys, or a team reader's own report) opens the same way.
- **Unwrapped keys are held in memory, for one command.** `age` reads identities from a file only, so for each decryption they are written to a file `mkstemp` creates with mode 0600 under the data root's `keys/` folder, and the file is deleted when that one `age` call returns. There is no cache between commands, and nothing unwrapped is ever written to a vault.
- **Each generation also has a signing key**, wrapped in the same copies, and each new generation is signed by the one before it: see "Signed key changes" below.
- A publish rewrites whole files from `local/shared/`. It never appends to ciphertext. `memory` and `trends` likewise read, append a line and re-encrypt the whole file.
- A routine rotation does not re-encrypt what is already published. Files stay encrypted to the generation they were written with: the readers who remain hold it, and a reader added later is given every generation. Only new or changed files go to the new key. The next publish encrypts every file in `local/shared/` again (`reencrypted_all`) only when, for a key the person encrypts to (`publish._needs_reencrypting`, against `scopes` in `local/publish-state.json`): its scope is new to them (a team's first key, a team they joined), so its readers could not open their earlier files; a generation since their last publish was made by `readers recover` or after the scope was retired (`recovered` or `follows_retired`), so nobody holds a key that opens the old files; or the same generation shows a different public key. A reader being added changes no key and re-encrypts nothing.

### Signed key changes

`scripts/sigs.py` is the only module that runs `ssh-keygen`; `scripts/rotations.py` holds the message, the endorsement and the check.

- **Keys.** Every generation made by this version has an ed25519 signing key pair (`ssh-keygen -t ed25519 -N "" -C ""`). The public half is `signing_key` in the generation's entry in `keys/scopes.json` (`ssh-ed25519 AAAA...`, no comment). The private half is in every wrapped copy of the generation, after the age key: the plaintext of `{reader}.age` and `_all.age` is the `AGE-SECRET-KEY-...` line followed by the OpenSSH private key block. Whoever can unwrap a generation can therefore sign for it, and nobody else can. A copy counts for signing only when the public key read from the block equals `signing_key`.
- **Namespace.** `agentscan-scope-rotation`, passed as `-n` to both `-Y sign` and `-Y verify`.
- **Message.** The UTF-8 bytes of `jsonio.canonical_json` (keys sorted, separators `,` and `:`, no whitespace, no trailing newline) of:

```json
{"agentscan": "scope-rotation", "v": 1, "scope": "all", "generation": 2, "public_key": "age1...", "signing_key": "ssh-ed25519 AAAA...", "previous_generation": 1, "signed_by": {"scope": "all", "generation": 1}}
```

  `scope`, `generation`, `public_key` and `signing_key` are the new generation's; `previous_generation` is `generation - 1`, or `null` for generation 1; `signed_by` names the generation whose signing key signs. Because the scope and both generation numbers are inside the signed bytes, a signature made for one scope or one step does not verify for another.
- **Endorsement.** The new entry carries `endorsement: {scope, generation, signature}`: the `signed_by` pair and the armored output of `ssh-keygen -Y sign -f KEY -n agentscan-scope-rotation FILE`. `scopekeys.endorse()` picks the signer: the generation before it for a rotation; the current `all` generation for a team scope that has no previous generation able to sign (generation 1, or `follows_retired`). The signature is verified against the signer's `signing_key` before the entry is written. `endorsement` is `null` when nothing can sign: the first `all` key, a key made in a vault with no `all` key, an `all` key that `follows_retired`, and a `recovered` generation. When the signer exists and was made before signing (no `signing_key`), `endorsement` is `null` and the entry has `unsigned_predecessor: true`.
- **Verification rule** (`rotations.Checker`). The tool's anchors are config `seen_scopes`: per scope the newest `{scope, generation, public_key, signing_key}` it accepted. To accept generation G of scope S:
  1. `keys/scopes.json` lists (S, G) exactly once, else `fork`.
  2. If the anchor of S is generation G: the listed keys must equal the anchor's, else `fork`. Done, trusted.
  3. If the anchor of S is newer than G: `not-signed`. Signatures run forward, so a generation older than the accepted one cannot be checked. (This is why a person who joins a team whose key was last vouched for by an older `all` generation is stopped once, and `vault join` pins the team key as shown.)
  4. If the tool has no anchor for any scope: `first` (trust on first use).
  5. The entry must have a `signing_key`, else `not-signed`.
  6. With an `endorsement`: its `scope` must be S with `generation` G-1, or `all` when S is a team; the signer generation must itself be trusted by these same rules; then `ssh-keygen -Y verify -f ALLOWED -I agentscan-scope -n agentscan-scope-rotation -s SIGNATURE < MESSAGE` must succeed, where `ALLOWED` holds the one line `agentscan-scope namespaces="agentscan-scope-rotation" SIGNER_KEY`. `SIGNER_KEY` is the anchor's `signing_key` when the signer is the anchor's generation, otherwise the `signing_key` of the signer's entry, which the previous step has just verified. No revocation file is used. Anything else is `not-signed`.
  7. Without an `endorsement`: `starts` when the entry has `unsigned_predecessor`, and either the anchor of S is generation G-1 with no signing key, or S is a team with no anchor and the anchor of `all` is the current `all` generation and has no signing key. Otherwise `not-signed`.
  8. `ssh-keygen` missing or without `-Y` support: `unverifiable`.

  A chain from a pin at N to a current N+3 is three verified links (`signed_links`). `verified`, `starts` and `first` are accepted with a notice; `not-signed`, `fork` and `unverifiable` block until `readers confirm`, which pins what the vault shows.
- **Private signing keys on disk.** `ssh-keygen` reads keys from files only. For one call the key is written with mode 0600 into a folder `mkdtemp` creates with mode 0700 under the data root's `keys/` folder, and the folder is removed when the call returns. Verifying uses the same kind of folder for the `allowed_signers` line, the signature and nothing secret.
- **Without `ssh-keygen`.** Publishing with unchanged keys runs no `ssh-keygen`. A key change cannot be checked and blocks with the install hint; `readers confirm` remains possible after checking with the vault's owner. Commands that make a key (`readers add` for a new scope, `add-scope`, `rotate`, `remove`, `recover`, `migrate`) exit 1.
- **What a signature proves.** That someone who could unwrap the signing generation made the new one. That includes a reader removed by that very rotation, who held the previous key: see "What the signatures do not protect against" under Readers.

## Readers

`scripts/grants.py` changes who holds what; `scripts/access.py` is the person's side. Every grant edits a staged copy and writes all of it or nothing, then the command audits and commits once.

**Who can do what.**

| Action | Needs | Does |
| --- | --- | --- |
| Give a scope that has a key to a reader (`readers add`) | That scope's current private key: a personal wrapped copy, or `all` for a team scope | Wraps every generation the caller holds to the new reader, adds them to each sealed holder list, writes the `readers.json` entry. The reader opens the scope's whole history at once. |
| Create a scope (`readers add` for a scope with no key, `readers add-scope`) | The current `all` key, once the vault has one. Nothing in a vault with no `all` key yet (one being set up). | New key pairs (age and signing), generation 1 (or the next number after a retired one), wrapped to the reader being added and, for a team scope, to the `all` key and signed with the current `all` signing key. When `all` is created, team keys the caller holds are wrapped to it. |
| Remove a reader (`readers remove`) | The current key of every scope they held | Deletes their wrapped copies and their entry, takes them off the holder lists the caller can re-seal, then rotates unless `--no-rotate`. |
| Recover (`readers recover`) | Push access only, and no key: allowed only when the caller's reader key does not open the scope's current generation, and for a team scope only when it is not wrapped to a current `all` key | Marks the current generation `retired` and `lost`, makes the next one marked `recovered` and signed by nothing (`endorsement: null`), wraps it to the one holder given (and, for a team scope, to the current `all` key). Recovering `all` does the same for every team scope whose current generation was wrapped to the lost `all` key and has no reader of its own, wrapping each new team key to the new `all` key only. A team scope with a reader of its own keeps its key; its `_all.age` for the lost key is removed, and it is listed in `not_through_all` until a reader of that team runs `readers rotate`. Removes the recovered scopes from every other reader's entry. Nothing encrypted to a lost generation becomes readable. |
| Rotate (`readers rotate`, and inside `remove`) | The scope's current key | Verifies the sealed holder list of the current generation, marks it `retired`, makes the next generation, signs it with the signing key of the generation it replaces, and wraps it to that list and, for a team scope, to the current `all` key. Rotating `all` first rotates every team scope whose current generation is wrapped to `all`; each new team generation is signed with its own previous generation's key, which the caller unwraps through `all`. A scope with no holder left and no `all` key above it is retired and gets no new generation; `readers remove` does that only with `--retire-scope` and otherwise refuses to remove the last holder. Older generations and their wrapped copies stay, so history stays readable. |

Someone without a scope's key cannot grant it, to themselves or anyone else, and someone who does not read `all` cannot make a key for a team that has none and keep it: the commands stop with exit 1, and an entry typed into `readers.json` (with or without a made-up key file) opens nothing and receives nothing from a later rotation, because a rotation wraps to the sealed list only. A holder list that does not verify stops `add`, `remove` and `rotate`.

A team's first reader is the one case where "at once" does not hold: what a person published before their team had a key is encrypted to `all` only, so that reader sees the person from the person's next publish (which encrypts everything again, because the scope is new to them). `readers add-scope` lets an owner create team keys ahead of time.

A scope that gets a key after its last generation was retired is the other case: the new generation (`follows_retired`) is wrapped to its new holder only, who was never handed the retired key, so nothing published before opens with it. `readers add` says so in its output, and a person's tool reports the change as `rotated` with `after_retired`. Such a team key is signed by `all` and verifies. A new `all` key after a retired one is signed by nothing (nobody held the retired key), so every tool that had accepted the old one reports `not-signed` and stops until `readers confirm`; the command says so. Each person's next publish encrypts everything again, because nobody holds the retired key.

A removed reader who kept a copy of the vault and their key can still open what was published before the rotation. They cannot open what is published after it.

**Team names.** `scripts/teams.py` gives every team name one spelling: stripped, lowercased, each run of whitespace turned into one hyphen. `normalize()` is used for what a person types (`config set --team`, `--scope`) and refuses an empty name, `all`, and anything with characters outside `[a-z0-9-_]`. `stored()` is used by every loader (config identity teams and pinned scope names, roster teams, readers' scopes, scope names in `keys/scopes.json`, the `--team` filter of `query`, `report` and `dashboard`) and never refuses, so files written before the rule keep working; they are rewritten in the one spelling when next saved. A holder list sealed under an earlier spelling of its scope verifies under that spelling and is re-sealed under the normalized one at the next write. `config set`, `vault join`, `readers add` and `readers add-scope` say when a name was stored differently from how it was typed.

**Before people are blocked.** `readers add-scope`, `readers rotate`, `readers remove` and `readers recover` first run the grant with `dry_run=True` and collect the scopes whose key it changes. `access.affected_people()` lists the roster members who encrypt to those scopes (everyone for `all`, the team for a team scope), without the caller and without a reader who is being removed. The result is `impact`: `{scopes, people, blocked, always}`. For the first three `blocked` is 0 and they run without asking: what they make is signed, so people's tools accept it, and the output says how many people will be told. `readers recover` blocks everyone (`always`, `blocked` is the count), and its own `--accept-lost-history` is the confirmation. `readers add` reports `impact` for a scope it creates and never asks.

**What a person pins.** Config `pinned_scopes` holds the scope keys the person's tool encrypts to: `[{scope, generation, public_key, signing_key}]` (`signing_key` is absent for a generation made before key changes were signed). `vault join` and `readers confirm` set it. Config `seen_scopes` holds, in the same shape, the newest key of every scope the tool has accepted: the pin, plus scopes that were retired or that the person left, so a key that appears for one of them later is checked against the last one accepted. A config from before `seen_scopes` gets it from `pinned_scopes` on load; pointing config at another vault empties it. `access.review()` compares it with the current keys and classifies each difference: `rotated` (a higher generation with another key), `created` (a scope the pin did not have), `retired` (a pinned scope with no key now), `replaced` (the key, or its signing key, changed without a higher generation), `forked` (`keys/scopes.json` lists one generation of a pinned scope twice). `access.classify()` then reads `keys/scopes.json`: a `rotated` or `created` difference that passes any generation marked `recovered` becomes `recovered`, whatever was rotated after it; one that passes a generation marked `follows_retired` becomes `rotated` with `after_retired` and `retired_generation`. `access.verify()` then checks every `rotated` and `created` difference by the verification rule under "Signed key changes" and adds `signature` (`verified`, `starts`, `first`, `not-signed`, `fork`, `unverifiable`; `none` for `recovered`), `signature_reason`, `signed_by` and `signed_links`. The result is one of:

| State | When | A write that encrypts |
| --- | --- | --- |
| `match` | Nothing differs. | Goes ahead. |
| `accepted` | Differences, none `replaced`, `forked` or `recovered`, every new key `verified`, `starts` or `first`. | Goes ahead: the new keys become the pin and the person gets a `readers-changed` notice that says how each was checked. |
| `blocked` | Any `replaced`, `forked` or `recovered`; any new key that is `not-signed`, `fork` or `unverifiable`. | Exit 2 until `readers confirm` (a `forked` scope stays blocked until the vault is repaired). |
| `unconfirmed` | Nothing pinned yet in a vault that has keys. | Exit 2 until `readers confirm`. |

There is no setting for this: a vault's `policy.readers_changes` from an earlier version, and a config `readers_changes`, are ignored (the config key is dropped on load).

Adding a reader changes no key, so it is never one of these differences and never stops anything. `share publish`, an automatic tick, `report save`, `memory` and `trends` all run this check; `share show`, `vault status`, `readers list` and `doctor` show its result.

**What a person is told.** Every check that records (`share publish`, a tick, `share show`, the reader-side writes, and `access.watch()`, which `auto notice` runs at most once an hour whether automatic mode is on or off) also compares who holds the person's keys now with `cache/seen-readers.json` and produces events: `added` and `removed` (`name`, `email`, `scopes`), and for an accepted key change `rotated`, `created`, `retired` (`scope`, `from_generation`, `generation`, `by`, `at`, `by_source`, `holders`, and for the first two `signature`, `signature_reason`, `signed_by`, `signed_links`). The sentence for a verified rotation ends "verified: signed by the previous key"; a blocked one begins "NOT SIGNED BY THE PREVIOUS KEY" (a rotation), "NOT SIGNED BY A KEY YOUR TOOL ACCEPTED" (a scope the tool did not encrypt to before), "A FORK IN THE KEY HISTORY" or "NOT CHECKED". `by` and `at` are the author and time of the commit that first put the new public key into `keys/scopes.json` (`by_source` = `git author`); in a path vault they are `created_by` and `created` from that file. `holders` are the readers with a wrapped copy of the new generation. The events go into the one-time `readers-changed` notice, which `auto notice` prints, `auto status`, `vault status` and `readers list` show until then, and `share show` prints and clears. When `watch()` finds the state `blocked` it records a `readers` notice (detail `source: watch`) that names each change; it is printed at every `auto notice` until `readers confirm` clears it (or until a later check accepts the change, as after installing `ssh-keygen`), and `auto disable` keeps it. A person's own `readers` commands do not come back to them as a notice.

When `auto notice` runs decides when a person hears: at session start for someone with a session-start hook (installed by `auto enable`, or alone by `auto enable --notices-only`) in a harness that can show a hook's line; otherwise when they next run a mode, because the router's Session start step runs it, or at their next `share show` or publish. `vault join`, `vault init` and `share show` say which of the two applies on this machine (`hooks.notice_hooks()`).

**What the signatures do not protect against.** Someone who can push to the vault and holds no key can add a generation with their own public key, and a wrapped copy for a real reader that proves nothing. No tool encrypts to it: nothing they hold can sign it, so every person's tool reports `not-signed` and stops, the notice names the commit's author and time, every real reader's `doctor` fails (their wrapped copy does not open), and `vault status` lists the generation as not signed. What is left: (1) A signature proves that a holder of the previous generation made the new one, and a reader removed by a rotation held the previous generation. If they kept their key and can still push, they can put a competing generation N+1 in the vault, signed with generation N. A tool that already accepted the real N+1 reports `replaced` or `fork` and stops; a tool still pinned at N cannot tell the two apart and accepts the one it is shown. So the boundary is: a current holder of the previous key, or a just-removed holder who still has push access, until people have moved to the next generation. (2) A current reader can always rotate; that is the model. (3) The first pin is trust on first use, at `vault join` or `readers confirm`, and for a tool with no anchor at all (it joined a vault that had no key) at the vault's first keys. (4) A scope whose pinned generation has no signing key (a vault made before key changes were signed) accepts one `unsigned_predecessor` generation with a notice, and that step has the old boundary: push access to `keys/`. `doctor` warns (`readers-pin`) until the scope has been rotated once. (5) A person who runs `readers confirm` on a `not-signed` change has accepted it. `vault init` and `.github/CODEOWNERS` still tell the owner to restrict `keys/` and `readers.json` with a push ruleset: it covers (1) and (4), and stops a forged generation from blocking everyone. The commit author in a notice is self-declared; the host's push log says who pushed.

**Earlier vaults.** `readers.json` with `scope` and no `keys/` is the format before scope keys. Files in such a vault are encrypted to the readers directly and still open with their personal keys. `readers migrate` (or the first `readers add`) writes the new format from the list as it stands; publishing is refused until then, and each person's next publish re-encrypts.

## Publishing and consent

`scripts/publish.py` holds the one function that writes a person's files to a vault, `publish(consent)`. `consent` is `interactive` (`share publish --yes`: the person read `share show` and said yes) or `standing` (an automatic tick). `standing` raises `ConsentRefused` (a `Blocked`) unless config has `auto.enabled` and `auto.share` both true. After that the two are the same code: sync, the scope-key check (`access.check`; `ReadersChanged` when it blocks), privacy gate (`GateFindings`, carrying the findings), recipients, write what changed, status, audit line with `consent`, commit, then the local state and a plaintext copy of what was sent under `local/published/`.

### What `share show` prints

For a person, in this order: who can read it (each reader who holds a key the files are encrypted to, with what they read; that the vault's owners can add a reader without asking; anything that changed since the person last looked; a pending confirmation; and what everyone with vault access can see); what stays on the machine (the count of sensitive episodes held back, and for project and ticket names which of the two switches is off); totals; the episodes grouped by month and then by work type, two lines each (objective with date, activity, tool and compact numbers, then the summary); each month's summary including the narrative text; the scan windows as one line per tool with the range of dates; the inventory names. The JSON document keeps every key it had (`person`, `period`, `episodes`, `coverage`, `summaries`, `inventory`, `sensitive_held_back`, `projects_shared`, `readers`, `pin_matches`, `vault`, `files`) and adds `projects` (`shared`, `your_setting`, `vault_policy`), `totals`, `automatic_sharing`, `scopes`, `pin`, `pin_changes`, `reader_changes`, `unlisted_holders`, and `publish_problem`. `readers` entries are `{name, email, scopes}`; `pin_matches` is true for `match` and `accepted`.

`--since-last-publish` compares `local/shared/` with `local/published/` and adds `changes`: `last_published`, `never_published`, `nothing`, `files`, `episodes` (`new` and `changed` as brief episode records, `removed` as ids), `summaries` (periods), `scan_windows` (counts), `inventory_changed`, `compared_by_hash_only` (files published before the copy existed: when one differs, its records all count as new).

## Automatic mode

`auto tick` (`scripts/auto.py`). Returns at once when `auto.enabled` is false, when it runs inside its own unattended analysis (`AGENTSCAN_AUTO_CHILD` is set), when another tick holds `local/auto.lock`, or when the last tick started less than `min_interval_minutes` ago. Otherwise, in order, each step recording its outcome in `local/auto.json` and a line in `local/auto.log`:

1. **collect.** Every source, over a window that reaches back to the last successful collect plus a day (at least 2 days, at most 30; 30 the first time). When `auto.analyze` is off it also writes `local/pending.json`, so the session-start reminder still works.
2. **analyze**, when `auto.analyze` is on. Skipped (status `skipped`, with the reason) when: no identity; the last attempt failed and its retry time has not come; the analysis file already has problems; no human session is unanalyzed or partly analyzed; one of those was active in the last 30 minutes; fewer than `analyze_min_new_sessions` are waiting and none is older than `analyze_max_age_hours`; or no adapter's CLI is on PATH. Otherwise it writes batches for the oldest `analyze_max_sessions` waiting sessions only and a work order (`local/auto-analyze.json`), then runs the harness (`scripts/headless.py`) with cwd at the repository, `AGENTSCAN_HOME` and `AGENTSCAN_AUTO_CHILD=1` in its environment, its output discarded, and a hard timeout after which the whole process group is killed. Afterwards the tick, not the agent, decides: episode lines with problems are discarded and the file restored; so is any run that changed a session outside the work order; a malformed narrative file is put back as it was. Success is at least one session of the work order fully analyzed. A failure counts (`failures`), sets `retry_after` (60 minutes, doubled each time, at most a day) and from the third in a row leaves an `analysis` notice.
3. **build.** `episodes build`, `summary build` for the months of the sessions just analyzed and for any month without a summary, `share build`.
4. **publish**, when `auto.share` is on, step 3 succeeded and the last automatic publish that committed is at least `publish_every_hours` old (24 by default: every publish is a commit in a repository the whole team pulls, so a day's changes go up as one): `publish("standing")`. A reader who was added stops nothing: the step is `ok` and a `readers-changed` notice names them. A rotated key signed by the previous one does the same. `ReadersChanged` (a key that is not signed or could not be checked, a `readers recover` generation, a key replaced without a new generation) and `GateFindings` end the step as `blocked` and leave a `readers` or `gate` notice; the gate notice carries rule names and counts only. A second vault conflict leaves a `conflict` notice at once, any other handled failure a `publish` notice from the third in a row. A publish that committed is appended to `local/auto-publishes.jsonl` and clears those notices. When step 3 built nothing, the tick still syncs the vault and runs the scope-key check, so a new reader or a rotation reaches the person at their next session start.

The unattended agent's prompt is the fixed text of `modes/auto-analyze.md` plus the path of the work order. Its first line is the marker that makes the collector set the agent's own session aside.

Hooks (`scripts/hooks/`). `auto enable` installs, for each harness whose config folder exists, an entry that runs `auto notice --trigger NAME` at session start and `auto tick --detach --trigger NAME` at session end (or the closest event). `auto enable --notices-only` installs the first of the two alone (`hooks.install_all(verbs=("notice",))`), takes out a session-end entry that was there, and installs nothing in the harnesses that cannot show a hook's line (`hooks.base.CANNOT_SHOW`: Cursor, Antigravity). The command line is `[AGENTSCAN_HOME=...] <this interpreter> <absolute path>/scripts/agentscan.py auto ...`; the data root is written in only when `AGENTSCAN_HOME` was set. JSON config is parsed and rewritten with every other key kept in order; a file that is not plain JSON, or has something else where the entries go, is refused with the text to add by hand. Our entries are recognized by their command line, so nothing depends on an extra key, and removal takes out exactly those. A timestamped copy (`<file>.agentscan-backup-<time>`) is made before the first change to an existing file. Codex's `config.toml` is edited only as text and only by one block between two marker comments. `docs/HOOKS.md` has the per-harness detail and what was verified.

## Reader cache (`sync`)

- The cache is rebuilt from scratch on every sync, in a side folder that replaces the old cache at the end.
- **Unreadable is all-or-nothing per person.** If any one of a person's data files does not open with the reader key, the person's state is `unreadable` and none of their records enter the cache. Only the clear `status.json` is copied. This keeps every number in a query either complete for a person or absent.
- `published` means every file opened. A person with a status file and no data files is `published` too.
- `missing` is a roster member with no status file and no data files whose email is not in `readers.json`.
- `reader` is a roster member with no status file and no data files whose email is in `readers.json` (compared as person slugs, so case does not matter). Such a person is here to read. They are counted and listed under `readers`, never under `missing`, in `sync` counts, `query people` counts, every `scope`, `report inputs` coverage and the dashboard, and they are never a coverage gap. A reader who publishes is `published` or `unreadable` like anyone else, and someone removed from `readers.json` is `missing` again at the next sync.
- Without a reader key only unencrypted files are read, and the index carries a `note`.
- A report is cached only when `report.json` opens; otherwise its id is listed under `shared.reports_unreadable`.

`report inputs` lists `coverage.people` (one row per person in scope, with `state`) and `coverage.gaps` as `{person, kind, detail}`. A `reader` has a row and no gap. Kinds: `missing`, `unreadable`, `months_not_published` (a month of the window that is not in the person's status `periods` and that none of their scan windows reaches into), `no_coverage_in_window`, `coverage_ends_before_period_end` (per source).

## Memory and trends

- Forgetting a fact appends a tombstone. `memory list` leaves it out and `--all` shows it, but the earlier lines stay in the encrypted file and earlier versions of that file stay in the repository history, readable by readers. Forgetting is not erasure.
- A trend lives in the month file of its `created` timestamp, whatever period it describes. `trends set-status` appends to that same file.
- Both commands sync, edit, audit and commit in one step, and write the audit line listed above.

## Privacy gate (`validate`)

Runs over every file under `local/shared/`, and again inside `share publish`. Each finding is `{file, line, rule, excerpt}`; the excerpt shows at most the first four characters of the offending text. Rules:

| Rule | Fires when |
| --- | --- |
| `schema` | A record fails its schema, is not valid JSON or is not UTF-8. |
| `unexpected-file` | A file under `local/shared/` is not at a path a record kind is stored at. |
| `sensitive-episode` | A shared episode's id is `sensitive` in `local/episodes.jsonl` (or that file cannot be read). |
| `sensitivity` | A shared episode's `sensitivity` is anything other than `ok`. |
| `local-only-key` | A key named `session_id`, `first_prompt`, `last_prompt` or `text` appears at any depth. |
| `secret:<name>` | A string matches one of the collector's redaction patterns: `private-key-block`, `sk-key`, `github-token`, `aws-access-key-id`, `slack-token`, `google-api-key`, `jwt`, `bearer-token`, `secret-assignment-json`, `secret-assignment-env`. Token patterns count only when they do not continue a longer word. |
| `url-credentials` | A URL with a user and password. |
| `email` | Any email address, the person's own included. |
| `absolute-path` | A path starting `/Users/`, `/home/` or a drive letter. |
| `project`, `ticket` | A non-empty `project` or `ticket` while project sharing is off. |

Text rules scan every string in a record, dictionary keys included.
