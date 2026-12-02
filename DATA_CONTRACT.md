# Data contract

Three layers. The boundary between them is the main rule of this project.

## 1. System layer (this repository)

`AGENTS.md`, `modes/`, `scripts/`, `schemas/`, `templates/`, `.agents/`, `.claude/` (a link to the skill in `.agents/`), `.claude-plugin/`, docs. Updated by pulling the repository. Contains no user data.

## 2. Local layer (never shared)

Lives under the data root, `~/.agentscan/` by default (`AGENTSCAN_HOME` overrides it).

| Path | Holds |
| --- | --- |
| `config.json` | Profiles: vault type and location, identity, pinned readers fingerprint, and the automatic-mode choices (`auto`): whether it is on, whether it may analyze, whether it may publish (the standing consent) and when that was given |
| `local/threads/` | Normalized, redacted sessions, including prompt text |
| `local/coverage.jsonl`, `local/inventory.json`, `local/batches/` | Scan windows; names of installed skills, commands, agents and MCP servers; analysis input regenerated from threads |
| `local/analysis/` | The analyze mode's judgments: episodes, including sensitive ones, and the per-month narrative |
| `local/episodes.jsonl`, `local/summaries/` | Episodes with computed numbers, including sensitive ones; per-month summaries |
| `local/reports/` | The person's private reports |
| `local/shared/` | Plaintext of exactly what has been or will be published, kept so it can be re-encrypted |
| `local/publish-state.json` | Hashes of what the last publish wrote and the readers fingerprint it was encrypted for |
| `local/published/` | A plaintext copy of what the last publish sent, kept so `share show --since-last-publish` can say what changed |
| `local/auto.json`, `local/auto.log`, `local/auto-notice.json`, `local/auto.lock` | Automatic mode: what the last tick did step by step, a log line per step, and what needs the person (a stopped publish, a failing analysis). Counts, rule names and times only; never prompt text or the text a gate rule matched |
| `local/auto-analyze.json` | The work order for one unattended analysis run: thread hashes and paths |
| `local/auto-publishes.jsonl` | One line per automatic publish: what was sent (episode objectives and summaries included), so the person can see it afterwards with `auto log` |
| `local/schedule.log`, `local/schedule.json`, `local/pending.json` | The weekly scheduled collect: its output, the result of the last run, and a note that sessions were collected and not yet analyzed. Counts and dates only |
| `keys/` | A reader's private key, if this person is a reader |
| `cache/` | Clones of git vaults, the decrypted reader cache, the last confirmed readers list |
| `cache/reader/dashboard.html` | A reader's static dashboard, built from the reader cache. Holds decrypted episode text and per-person numbers; the next sync removes it |

Nothing in this layer is ever written to a vault except the contents of `local/shared/`, and only after encryption. The one exception to encryption is a folder vault with no readers at all (single-person local use), where the files are written in the clear. A reader also writes reports, facts and trends to the vault; those never contain anything from the local layer of the people they describe.

## 3. Vault layer (shared)

A folder or a private git repository. See `docs/PLAN.md` for the full layout.

| Record | Encrypted | May contain | Must never contain |
| --- | --- | --- | --- |
| `agentscan.json` | No | Org name, roster, policy | Anything about a person's work |
| `readers.json` | No | Reader names, emails, public keys, scope | Private keys |
| `people/{person}/status.json` | No | Last published, months that have episodes or a summary | Counts or content |
| `people/{person}/coverage` | Yes | Source, window, session counts | Session content; any trace of a session that was sensitive throughout |
| `people/{person}/episodes` | Yes | Objective, summary, stats, tools, skills, MCP server names | Prompt text, file paths, secrets, sensitive episodes |
| `people/{person}/summaries` | Yes | Per-period summary document | The same exclusions |
| `people/{person}/inventory.json` | Yes | Names of installed skills, commands, agents, MCP servers | Their contents or configuration |
| `reports/` | Yes, except an optional `team.md`, which is refused when fewer than four people published in the period unless the reader accepts that | Cross-person analysis | Rankings of people |
| `memory/`, `trends/` | Yes | Durable facts, detected trends | Raw prompt text |
| `.agentscan/audit/` | No | Who published or generated what, when, and whether a publish was approved by hand or went out under standing consent | Content |

## Consent to publish

A publish needs the person's consent, in one of two forms:

- **Per publish.** They read `share show` and say yes; the mode passes `share publish --yes`.
- **Standing.** They turn on automatic sharing (`auto enable --share on`) after being told plainly what it means, and can withdraw it with `auto disable`. It is stored as `auto.share` in their own `config.json`, with the time it was given.

Both go through one function (`scripts/publish.py`), which takes the kind of consent as an argument and refuses `standing` unless config holds it. The vault's audit line for each publish says which it was. Under standing consent these are never skipped: the readers list must be the confirmed one, the privacy gate must find nothing, and sensitive episodes stay out. A stop is written to `local/auto-notice.json` and shown to the person at their next session start.

What standing consent gives up: nobody reads the plaintext before it goes. What is sensitive is decided by the agent that analyzes, with "when unsure, sensitive", and by the gate's patterns.

## Coverage and held-back sessions

A scan window says how many sessions a tool had. If that count included a session whose episodes are all sensitive, a reader could compare it with the sessions they can see and learn which tool the held-back session was in. `share build` therefore takes such sessions out of the session count of every scan window of that tool that their time span touches (never below the window's automated sessions). The local `coverage.jsonl` keeps the real counts. Tested in `tests/test_share.py`.

## Enforcement

What exists today, and the test that holds it in place:

- **The privacy gate.** `scripts/validate.py` (`agentscan.py validate`, and again inside `share publish`) rejects a publish when any file under `local/shared/` fails its schema, includes a sensitive episode or a local-only key, matches a secret, email, credential-URL or file-path pattern, or names a project or ticket while project sharing is off. The rule names are listed in `docs/SPEC.md`. Tested in `tests/test_validate.py` and `tests/test_share.py`.
- **The data root cannot be inside this repository.** `scripts/paths.py` refuses such a data root (including a relative `AGENTSCAN_HOME` that resolves into the checkout, or a symlink into it) before any command reads or writes. A folder vault inside this repository is refused the same way. Tested in `tests/test_layers.py`.
- **One module per layer builds paths.** `scripts/paths.py` is the only module that builds a path under the data root, and `scripts/vault/layout.py` is the only module that builds a vault-relative path. `tests/test_layers.py` reads every script's syntax tree and fails on a literal data-root or vault path, or on path arithmetic, anywhere else. It also checks that the repository's top level holds nothing named like a local-layer or vault-layer entry.
- **Schemas are strict.** Every object level of every schema rejects unknown keys, apart from the free-form fields `docs/SPEC.md` lists (`report.sections`, `report.totals`, `trend.supporting_data`, `audit.data`) and a few typed maps. Tested in `tests/test_layers.py`.
- **The whole pipeline, end to end.** `tests/test_e2e.py` drives the real commands as several simulated users on synthetic session logs and asserts that planted secrets, prompt text, local-only keys, project names and the sensitive session reach neither a vault nor a reader's cache; that a colleague's clone holds only ciphertext it cannot open; that each publish commit touches only that person's folder and the audit log; and that a team-scoped reader can open exactly their team.
- **One publish function, and it checks the consent it is given.** `scripts/publish.py` is the only code that writes a person's files to a vault. `standing` consent is refused unless `auto.enabled` and `auto.share` are both true in config; the readers pin and the gate run for both kinds. An unattended tick that is stopped records a notice with rule names and counts and writes nothing. Tested in `tests/test_auto.py`.
- **Coding-agent config is edited, never replaced.** `scripts/hooks/` adds its own recognizable entries, keeps every other key, backs the file up before the first change and removes only what it added. Tested in `tests/test_hooks.py`.
- **`doctor`** reports at run time what the tests cannot know about a machine: a vault inside the data root, a repository inside the data root, a reader key readable by others, a readers list that is not the confirmed one.

What is not enforced by code: a team's choice of who is a reader, protection of `readers.json` on the git host (see `docs/PLAN.md`), and what a mode writes into an objective or summary beyond the patterns the gate knows. That last point matters more under automatic sharing, where no person reads the text before it is published. All of the above has run on synthetic data only.
