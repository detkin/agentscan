# Build plan

Decided Dec 2, 2026: storage is one private git repository per team, with each person's records encrypted to named readers.

## Summary

- **Skills carry the logic.** Analysis lives in Markdown mode files that any coding agent runs. Scripts do only the deterministic work: collection, redaction, stats, validation, encryption and vault I/O.
- **One vault layout, two backends so far.** A local folder and a git repository share an identical directory layout behind one interface. A hosted backend can implement the same interface later.
- **Raw sessions never leave the laptop.** The vault holds only manager-safe facts: episodes, per-person summaries, coverage windows and counts.
- **Per-person encryption to named readers.** Git has no per-folder read permission, so anyone who can clone the vault holds every file. Each person's records are encrypted to the public keys of the readers. Peers hold ciphertext they cannot read.
- **Files are canonical.** Decrypted, everything is JSON or JSONL. Any index or dashboard is derived.
- **Each person writes only their own folder.**

## Vault layout

```text
{vault}/
  agentscan.json                     schema_version, org name, roster, sharing policy            [clear]
  readers.json                       name, email, age public key, scope (all or named teams)     [clear, protected]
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
  .github/CODEOWNERS                 template; see the note on protecting readers.json below
```

## Encryption

- Only readers need a key. A reader runs `age-keygen` once and adds the public key to `readers.json`.
- Publishing encrypts each file to every reader whose scope covers that person.
- Each person keeps their own plaintext locally. A publish regenerates and overwrites that person's files for the affected months; nothing is appended to ciphertext.
- Adding a reader takes effect for old records when each person next publishes, because the tool re-encrypts their history from local plaintext. Removing a reader protects new records only.
- `readers.json` should be protected with a GitHub push ruleset that restricts who may change that one path. A blanket required-review rule would also block every person's direct publish. Independently of GitHub, the tool pins the list's fingerprint locally and stops to ask when it changes.
- Peers can still see who published, when, and roughly how much.
- Accepted trade: every clone holds everyone's ciphertext for good. A leaked reader key exposes history up to that point to anyone with a clone.
- A team that cannot accept that can point each roster entry at a separate private repository. The per-person folder layout is the same.

## Modes

| Mode | For | What it does |
| --- | --- | --- |
| `setup` | everyone | Profile, sharing preferences, init or join a vault, pin the readers list |
| `collect` | everyone | Run the collector, redact, record coverage windows |
| `analyze` | everyone | Segment into episodes, mark sensitivity, summarize; scripts compute stats |
| `me` | everyone | Private report |
| `share` | everyone | Validate, show plaintext and readers, encrypt, publish |
| `readers` | readers | Generate a key, propose a readers change, list who can read what |
| `sync` | readers | Pull, decrypt into a local cache, report who has published |
| `report` | readers | Period report across the people this reader can open |
| `compare` | readers | Habits strong users share and others lack, without ranking |
| `ask` | readers | Questions over episodes, reports, facts and trends |
| `trends` | readers | Compare periods, record trends above a confidence threshold |
| `dashboard` | readers | Build one static HTML file over the decrypted cache |
| `schedule` | everyone | Install, inspect or remove a weekly collect; it never analyzes or publishes |
| `doctor` | everyone | Check the machine, the config, the keys and the vault |
| `update` | everyone | Compare the tool's own checkout with its origin and fast-forward it |

## Phases

| Phase | Builds | Done when | Status |
| --- | --- | --- | --- |
| 0. Scaffold | Repo, license, agent guide, router skill, data contract, this plan | Done | Done |
| 1. Schemas, vault, encryption | JSON Schemas, `layout.py`, path and git backends, `agecrypt.py`, readers handling, CI | A round-trip test writes, encrypts, pushes, pulls and decrypts every record kind; a non-reader key fails; a changed readers list stops a publish | Built and tested on synthetic data; not yet run on real session logs |
| 2. Collect | Collector for 15 agent sources, coverage windows, token extraction where logs carry it | Runs on synthetic fixtures for all sources and on real logs for at least three | Built and tested on synthetic data; not yet run on real session logs. The real-log half of the criterion is open |
| 3. Analyze | `analyze` and `me` modes, `stats.py`, resumable batches | A 30-day window produces episodes and a private report; re-running changes nothing | Built and tested on synthetic data; not yet run on real session logs. The modes themselves have not been run by an agent on real sessions |
| 4. Share | `validate.py`, `share` mode, audit lines, re-encryption on readers change | A seeded secret, a sensitive episode and a file path are each blocked; a clean publish is one commit touching one folder | Built and tested on synthetic data; not yet run on real session logs |
| 5. Reader analysis | `readers`, `sync`, `report`, `compare`, `ask`, `trends`, memory | A report over a three-person synthetic vault matches hand-counted totals; a team-scoped reader sees only their team | Built and tested on synthetic data; not yet run on real session logs |
| 6. Automation and viewing | Weekly scheduled collect with a pending-data reminder, a static dashboard for readers, the update command, plugin packaging | A scheduled run collects without publishing or analyzing anything; a reader builds the dashboard from the decrypted cache with no network requests | Built and tested on synthetic data; the macOS launchd path and a real crontab have not been run |
| Later | Hosted backend, chat delivery, browser-chat capture |  | Not started |

Scheduled sharing and scheduled reports were dropped from phase 6 because nothing is published without the person reading it and saying yes, and a report needs a reader's private key.

Phases 1 to 5 are also exercised together: `tests/test_e2e.py` runs the whole pipeline through the real commands, as one person on a folder vault and as a team on a git vault, on synthetic session logs.

## Known risks

- Collector formats for every source except Claude Code, Codex and Claude's desktop agent are verified only against synthetic fixtures.
- Token and cost data is available for some sources only. Reports must say which.
- A weekly report needs a reader's private key, so it cannot run in CI without storing that key as a secret.

## Open decisions

- Project names in the vault: off by default, switchable per vault and per person.
