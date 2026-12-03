# Build plan

Decided Dec 2, 2026: storage is one private git repository per team, with each person's records encrypted to the team's scope keys, which named readers hold.

## Summary

- **Skills carry the logic.** Analysis lives in Markdown mode files that any coding agent runs. Scripts do only the deterministic work: collection, redaction, stats, validation, encryption and vault I/O.
- **One vault layout, two backends so far.** A local folder and a git repository share an identical directory layout behind one interface. A hosted backend can implement the same interface later.
- **Raw sessions never leave the laptop.** The vault holds only manager-safe facts: episodes, per-person summaries, coverage windows and counts.
- **Encryption to scope keys that named readers hold.** Git has no per-folder read permission, so anyone who can clone the vault holds every file. Each person's records are encrypted to the vault's scope keys (`all`, and one per team). Readers hold wrapped copies of those keys. Peers hold ciphertext they cannot read.
- **Files are canonical.** Decrypted, everything is JSON or JSONL. Any index or dashboard is derived.
- **Each person writes only their own folder.**

## Vault layout

```text
{vault}/
  agentscan.json                     schema_version, org name, roster, sharing policy            [clear]
  readers.json                       name, email, age public key, scopes (all or named teams)    [clear, protected]
  keys/scopes.json                   each scope's public key, generation by generation            [clear, protected]
  keys/{scope}/{generation}/         that generation's private key, wrapped once per holder;
                                     holders.json, the sealed list of who it was wrapped to
  people/{person}/
    status.json                      last published, months with episodes or a summary           [clear]
    coverage/YYYY-MM.jsonl.age       one line per (source, window) scanned
    episodes/YYYY-MM.jsonl.age       one line per shareable episode
    summaries/{period}.json.age      summary document for a month
    inventory.json.age               names of installed skills, commands, agents, MCP servers
  reports/{period end date}-{slug}/
    report.json.age  report.md.age   the report and its text; coverage lists live inside report.json
    team.md                          optional version without per-person sections                [clear]
  memory/facts.jsonl.age             durable facts about the org, a team or a person
  trends/YYYY-MM.jsonl.age           detected trends with confidence and status
  .agentscan/audit/YYYY-MM.jsonl     who published or generated what, and when                   [clear]
  .github/CODEOWNERS                 how to protect readers.json and keys/; see the note below
```

## Encryption

Decided Dec 2, 2026, replacing direct encryption to each reader. With direct encryption a new reader could read nothing until every person had confirmed the new list and published again, and every person's next publish was blocked until they did. A company adds a manager without asking everyone first, so the model changed.

- A **scope** is `all` or a team. Each scope has an age key pair. The public key is in the vault in clear; people encrypt to it. A person's files go to the `all` key and to the key of each of their teams.
- The scope's private key is in the vault once per reader who holds the scope, encrypted ("wrapped") to that reader's personal public key. A team key is also wrapped to the `all` key, so a reader of `all` holds every team key. It is never stored in clear.
- Only readers need a personal key. A reader runs `readers keygen` once and gives the public key to someone who already reads the scope.
- **Adding a reader** is that someone unwrapping the scope key and wrapping it to the new reader: one small file, one commit. The new reader opens everything ever encrypted to the scope. No person does anything and nothing is re-encrypted. People are told.
- **Removing a reader** deletes their wrapped copies and rotates the keys they held: a new generation, wrapped to the readers who remain. Each person's next publish re-encrypts their history from local plaintext to the new generation. What was already published stays readable to a removed reader who kept a copy of the vault and their key.
- Each person keeps their own plaintext locally. A publish regenerates and overwrites that person's files for the affected months; nothing is appended to ciphertext.
- A person's tool pins the scope keys it encrypts to, and takes a new key only when the key before it signed it. Each scope generation has an ed25519 signing key wrapped beside its age key; a rotation signs the next generation with it (`ssh-keygen -Y sign`), and the person's tool verifies from its pin (`-Y verify`). A rotation that verifies is accepted with a notice (`notify`, the default) or waits for the person (`confirm`), as the vault's `readers_changes` policy says. One that does not verify waits for the person under both.
- **The trust boundary.** Push access alone does not decide who reads future data: a key added by someone who holds no key is not signed, and no tool encrypts to it without its owner's confirmation. Under `notify` the boundary is a holder of the previous key, which includes a reader removed a moment ago who kept their key and can still push, until people's tools have moved to the next generation. The first pin is trust on first use, and a vault made before signing has the older boundary until its first rotation. `readers.json` and `keys/` should still be protected with a GitHub push ruleset that restricts who may change those paths; only readers ever write there. A blanket required-review rule would also block every person's direct publish. `DATA_CONTRACT.md` has the full statement.
- Peers can still see who published, when, and roughly how much.
- Accepted trade: every clone holds everyone's ciphertext for good. A leaked reader key exposes history up to that point to anyone with a clone.
- A team that cannot accept that can point each roster entry at a separate private repository. The per-person folder layout is the same.

## Modes

| Mode | For | What it does |
| --- | --- | --- |
| `setup` | everyone | Profile, sharing preferences, init or join a vault, pin the scope keys |
| `collect` | everyone | Run the collector, redact, record coverage windows |
| `analyze` | everyone | Segment into episodes, mark sensitivity, summarize; scripts compute stats |
| `me` | everyone | Private report |
| `share` | everyone | Validate, show plaintext and readers, encrypt, publish |
| `readers` | readers | Generate a key, add or remove a reader, rotate a key, list who can read what |
| `sync` | readers | Pull, decrypt into a local cache, report who has published |
| `report` | readers | Period report across the people this reader can open |
| `compare` | readers | Habits strong users share and others lack, without ranking |
| `ask` | readers | Questions over episodes, reports, facts and trends |
| `trends` | readers | Compare periods, record trends above a confidence threshold |
| `dashboard` | readers | Build one static HTML file over the decrypted cache |
| `schedule` | everyone | Install, inspect or remove a weekly collect; it never analyzes or publishes. Under automatic mode the same entry is the hourly fallback |
| `auto` | everyone | Turn automatic mode on or off, show what it is doing, explain a notice |
| `doctor` | everyone | Check the machine, the config, the keys and the vault |
| `update` | everyone | Compare the tool's own checkout with its origin and fast-forward it |

## Phases

| Phase | Builds | Done when | Status |
| --- | --- | --- | --- |
| 0. Scaffold | Repo, license, agent guide, router skill, data contract, this plan | Done | Done |
| 1. Schemas, vault, encryption | JSON Schemas, `layout.py`, path and git backends, `agecrypt.py`, readers handling, CI | A round-trip test writes, encrypts, pushes, pulls and decrypts every record kind; a non-reader key fails; a rotated key stops a publish under the `confirm` policy | Built and tested on synthetic data; not yet run on real session logs |
| 2. Collect | Collector for 15 agent sources, coverage windows, token extraction where logs carry it | Runs on synthetic fixtures for all sources and on real logs for at least three | Built and tested on synthetic data; not yet run on real session logs. The real-log half of the criterion is open |
| 3. Analyze | `analyze` and `me` modes, `stats.py`, resumable batches | A 30-day window produces episodes and a private report; re-running changes nothing | Built and tested on synthetic data; not yet run on real session logs. The modes themselves have not been run by an agent on real sessions |
| 4. Share | `validate.py`, `share` mode, audit lines, re-encryption when a scope key changes | A seeded secret, a sensitive episode and a file path are each blocked; a clean publish is one commit touching one folder | Built and tested on synthetic data; not yet run on real session logs |
| 5. Reader analysis | `readers`, `sync`, `report`, `compare`, `ask`, `trends`, memory | A report over a three-person synthetic vault matches hand-counted totals; a team-scoped reader sees only their team | Built and tested on synthetic data; not yet run on real session logs |
| 6. Automation and viewing | Weekly scheduled collect with a pending-data reminder, a static dashboard for readers, the update command, plugin packaging | A scheduled run collects without publishing or analyzing anything; a reader builds the dashboard from the decrypted cache with no network requests | Built and tested on synthetic data; the macOS launchd path and a real crontab have not been run |
| 7. Set up once | Automatic mode: `auto tick` (collect, analyze by running the person's coding agent headless, build, publish under standing consent), lifecycle hooks for the harnesses that have them, the hourly fallback, notices; the readable `share show`; shared work types; the small-team guard on `team.md` | From the hook line written into a fake settings file, an unattended tick collects, analyzes with a stand-in agent, passes the gate and publishes to a git vault a reader can then open; a gate finding stops it and leaves a notice, an added reader does not, and a rotated key follows the vault's policy | Built and tested with a stand-in agent and fake home folders; no hook has fired inside a real tool and no real agent has been run unattended |
| Later | Hosted backend, chat delivery, browser-chat capture |  | Not started |

Scheduled reports were dropped from phase 6 because a report needs a reader's private key. Scheduled sharing was dropped there too, on the rule that nothing is published without the person reading it and saying yes; phase 7 brings it back as an opt-in, described next.

## Automation

Decided Dec 2, 2026. A person should only have to set this up once. Relying on someone to run `collect`, `analyze` and `share` again and again means the data goes stale.

- **Standing consent, as an opt-in.** A person either approves each publish, or turns on automatic sharing once, during setup, after being told plainly what it means. They can turn it off at any time. It is recorded in their own config (`auto`), never in the vault.
- **One command does the work.** `auto tick` collects, analyzes, builds and publishes, as far as the person allowed. It takes a lock so only one runs, is throttled to once an hour, and records every step in a state file and a log.
- **Two triggers.** Each harness with a documented user-level lifecycle hook gets one that starts a tick when a session ends and prints a notice at session start (`docs/HOOKS.md`). The existing scheduled entry becomes an hourly tick, so tools without hooks are covered and a missed hook does not matter.
- **Analysis runs the person's own coding agent headless**, with a fixed prompt (`modes/auto-analyze.md`) and the narrowest permissions that harness can express. It waits for at least three new sessions (or one a day old) and never runs on a session active in the last 30 minutes. The tick checks what the agent wrote and discards it when it is malformed or touches sessions outside its work order.
- **Safeguards that are never skipped.** The privacy gate before every publish; any gate finding stops publishing; a rotated key stops publishing until the person confirms when the vault's policy is `confirm`, and a key that is not signed by the previous one, or replaced without a new generation, always does; sensitive episodes never leave. A stop becomes a notice shown at the person's next session start. So does the news that a reader was added.
- **Accepted trade.** With automatic sharing nobody reads the plaintext before it goes. The agent's judgment of what is sensitive, "when unsure, sensitive", and the gate's patterns are what stands between a session and the readers.

Phases 1 to 5 are also exercised together: `tests/test_e2e.py` runs the whole pipeline through the real commands, as one person on a folder vault and as a team on a git vault, on synthetic session logs.

## Known risks

- Collector formats for every source except Claude Code, Codex and Claude's desktop agent are verified only against synthetic fixtures.
- Token and cost data is available for some sources only. Reports must say which.
- A weekly report needs a reader's private key, so it cannot run in CI without storing that key as a secret.
- Automatic mode depends on each vendor's hook format and headless flags, which change. They were taken from the vendors' documentation on Dec 2, 2026 and have not been run in the real tools. Cursor's and Kiro's entries rest on weaker evidence than the others (`docs/HOOKS.md`).
- Under automatic sharing an objective or summary that says too much is published without a person seeing it first. The gate catches secrets, addresses and paths, not a sentence that names a customer.
- An unattended analysis spends the person's model quota. It is bounded per run (25 sessions, 20 minutes) and backs off after a failure, but there is no spending cap.

## Open decisions

- Project names in the vault: off by default, switchable per vault and per person.
