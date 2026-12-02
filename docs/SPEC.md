# Technical spec

The contract every script, mode and test follows. `docs/PLAN.md` says what gets built and when; this file says how the pieces fit. Change a shape here first, then in `schemas/`.

## Ground rules

- Python 3.9+, standard library only. External binaries: `git`, `age`, `age-keygen`.
- No TOML: Python 3.9 cannot read it and no version can write it. Manifests are JSON.
- All timestamps are ISO 8601 UTC strings ending in `Z` (`2026-11-28T10:00:00Z`).
- JSON is written with `indent=1, sort_keys=True, ensure_ascii=False` and a trailing newline; JSONL one compact object per line, `sort_keys=True`.
- A script never prints prompt text to stdout unless the command exists to show it to its owner.
- Scripts are deterministic. Anything that needs judgment is a mode (`modes/*.md`) and enters the pipeline as a file the mode writes.

## Code layout

```text
scripts/
  agentscan.py          CLI entry. Discovers scripts/commands/*.py; each exposes register(subparsers).
  paths.py              Data root and every local path (the only place local paths are built).
  config.py             Read/write config.json.
  jsonio.py             read_json, write_json, read_jsonl, write_jsonl, append_jsonl, now_iso, canonical_json.
  schema.py             Minimal JSON Schema validator (type, required, properties, additionalProperties,
                        enum, items, pattern, minimum, maximum, minLength, maxLength) + load("episode").
  crypt.py              age wrappers: keygen, encrypt(bytes, recipients) -> bytes, decrypt(bytes, identity_path) -> bytes.
  readers.py            readers.json: load, add, remove, fingerprint, recipients_for(person_teams), pin check.
  audit.py              append audit events.
  vault/
    __init__.py         open_vault(config) factory: "path" | "git" ("hosted" raises NotImplementedError).
    base.py             Vault base class.
    layout.py           The only place vault-relative paths are built.
    path.py  git.py
  collect/              The collector (core.py, sources/, run.py).
  stats.py  episodes.py  summary.py  validate.py  share.py  reader.py  report.py  memory.py  trends.py
  commands/             One file per CLI command group.
schemas/*.json          One JSON Schema per record kind.
tests/test_*.py         unittest. Run: python3 -m unittest discover -s tests -t . -v   (or: make test)
tests/fixtures/         Generators for synthetic data. Never real data.
```

Every script imports siblings by adding `scripts/` to `sys.path` (see `agentscan.py`). Tests do the same through `tests/helpers.py`.

## CLI

`python3 scripts/agentscan.py <command> [<sub>] [options]`. Every command accepts `--json` and then prints exactly one JSON document to stdout. Exit code 0 on success, 1 on a handled failure with a one-line message on stderr, 2 on a privacy or validation block.

| Command | Does |
| --- | --- |
| `config show` / `config set --email --name --role --team T ...` | Identity and preferences |
| `vault init --type path\|git --url URL --org NAME` | Create the manifest and readers file if absent, record the vault in config |
| `vault join --type --url` | Record an existing vault in config, add self to roster, pin readers |
| `vault status` | Roster, readers, who has published, whether the pin matches |
| `readers keygen` | Create `keys/reader.key` if absent, print the public key |
| `readers add --name --email --key --scope all\|team1,team2` / `readers remove --email` / `readers list` | Edit `readers.json` in the vault |
| `readers confirm` | Pin the current readers fingerprint in config |
| `collect --days N [--sources a,b]` | Run the collector into `local/` |
| `batches` | (Re)write `local/batches/NNN.json` for analysis |
| `episodes build` | Merge `local/analysis/episodes.jsonl` with threads into `local/episodes.jsonl` with computed stats |
| `summary build --period YYYY-MM` | Write `local/summaries/{period}.json` |
| `stats --period YYYY-MM` | Print the deterministic numbers the `me` report uses |
| `share build [--period P]` | Write the shareable plaintext to `local/shared/` |
| `validate` | Schema + privacy gate over `local/shared/` |
| `share publish --yes` | Validate, encrypt, write to the vault, commit, audit |
| `sync` | Reader: pull the vault, decrypt what the key opens into `cache/reader/` |
| `query people\|coverage\|episodes\|usage\|summaries [--since Nd] [--person P] [--team T] [--by week\|month\|person\|source\|work_type]` | Reader: JSON over the decrypted cache |
| `report inputs --since Nd [--team T]` / `report save --dir DIR` | Reader: deterministic report inputs; encrypt and store a finished report |
| `memory add\|list\|forget` , `trends add\|list\|set-status` | Reader: durable facts and trends |
| `doctor` | Check binaries, config, vault reachability, pin, layer boundaries |

## Local layer (`AGENTSCAN_HOME`, default `~/.agentscan`)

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
local/reports/                        the person's private reports (Markdown)
local/shared/                         plaintext mirror of what is or will be in the vault under people/{person}/
cache/vault-{hash}/                   git vault clone
cache/reader/                         decrypted view of the vault, same layout without `.age`
```

`config.json`:

```json
{"version": 1,
 "identity": {"email": "a@x.com", "name": "A", "role": "engineer", "teams": ["platform"]},
 "vault": {"type": "path", "url": "/abs/path"},
 "pinned_readers": "<sha256 or empty>",
 "share": {"projects": false},
 "salt": "<32 hex, generated once>"}
```

`person` everywhere is the slug of the identity email: lowercase, every character outside `[a-z0-9]` replaced by `-`, runs collapsed, trimmed (`Ann.Lee@x.com` -> `ann-lee-x-com`).

## Records

Every record has `"schema_version": 1`. Schemas live in `schemas/{name}.json` and are strict (`additionalProperties: false`) for everything that can enter a vault.

**Thread** (`local/threads`, local only, not schema-strict). The collector's normalized session:

```json
{"id": "<native session id>", "thread": "<sha256(salt + source + id)[:16]>", "source": "claude-code",
 "project": "billing-api", "started": "...Z", "ended": "...Z", "active_minutes": 42,
 "models": ["..."], "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0},
 "prompts": [{"n": 1, "ts": "...Z", "text": "<redacted, clipped>", "work": {"edit:code": 3, "bash:test": 1}}],
 "subagents": [{"type": "", "goal": ""}], "tools": {"Edit": 3}, "skills": {"name": 1},
 "mcp_servers": {"name": 2}, "slash": {"/cmd": 1}, "signals": {"test": 1},
 "automated": false, "first_prompt_fingerprint": "<sha256>"}
```

Work kinds: `edit:code|docs|config|data|other`, `bash`, `bash:test|build|commit|pr`, `read`, `skill`, `mcp`, `subagent`, `plan`, `todo`, `other`; a `sub:` prefix means a sub-agent did it.

**Coverage** (`coverage`): `{schema_version, person, source, captured_start, captured_end, sessions, automated_sessions, scanned_at}`.

**AnalysisEpisode** (what the analyze mode writes, one per line):

```json
{"thread": "<thread hash>", "ordinal": 1, "first_prompt": 1, "last_prompt": 7,
 "objective": "Build the CSV export", "summary": "One or two manager-safe sentences.",
 "sensitivity": "ok", "work_type": "Feature work", "activity": "coding", "ticket": ""}
```

`sensitivity` is `ok` or `sensitive`. `activity` is one of `coding, debugging, review, testing, planning, research, writing, data, ops, config, other`. Episodes of one thread must not overlap and ordinals start at 1.

**Episode** (`episode`, shareable form):

```json
{"schema_version": 1, "id": "<thread>:<ordinal>", "person": "ann-lee-x-com", "source": "claude-code",
 "thread": "<thread hash>", "ordinal": 1, "objective": "", "summary": "", "sensitivity": "ok",
 "work_type": "", "activity": "coding", "ticket": "", "project": "",
 "started": "...Z", "ended": "...Z", "active_minutes": 12, "prompts": 7, "tool_calls": 31, "tokens": 0,
 "models": [], "work_mix": {"edit:code": 20}, "skills": [], "mcp_servers": [], "subagents": 0,
 "signals": {"test": 2}}
```

The local file `local/episodes.jsonl` holds the same shape for every episode including sensitive ones, plus local-only keys `session_id`, `first_prompt`, `last_prompt`. Sharing drops those keys, drops sensitive episodes, and blanks `project` and `ticket` unless `share.projects` is true in config and `policy.share_projects` is true in the manifest. `tokens` is the thread's total tokens apportioned by the episode's share of the thread's tool calls (0 when the source has no token data).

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

All numbers except `private` count only `ok` episodes. `narrative` comes from `local/analysis/narrative/{period}.json` when the mode wrote one, else empty lists. `augmentations.kind` is `skill`, `mcp` or `agent`. `verified_edit_share` is the share of prompts with an edit that also ran a test or build, or null when there are no edit prompts.

**Inventory** (`inventory`): `{schema_version, person, skills: {tool: [names]}, commands: {tool: [names]}, agents: [names], mcp_servers: {tool: [names]}}`.

**Status** (`status`, clear): `{schema_version, person, last_published, periods: ["2026-11"]}`.

**Manifest** (`manifest`, `agentscan.json`, clear): `{schema_version, org, created, roster: [{email, name, role, teams: []}], policy: {share_projects: false}}`.

**Readers** (`readers`, `readers.json`, clear): `{schema_version, readers: [{name, email, key: "age1...", scope: "all" | ["team"]}]}`. Fingerprint = sha256 of `canonical_json(readers.json)`.

**Report** (`report`): `{schema_version, id, title, focus, period_start, period_end, generated_at, generated_by, people: [person], coverage: {published: [person], missing: [person], unreadable: [person]}, totals: {...}, sections: {...}}`. `sections` is free-form. Stored with `report.md`.

**Fact** (`fact`): `{schema_version, id, subject_type: org|team|person, subject, fact, source, created, created_by, deleted: false}`. Forgetting appends the same id with `deleted: true`.

**Trend** (`trend`): `{schema_version, id, title, description, category, confidence (0..1), period_start, period_end, supporting_data: {}, status: detected|notified|dismissed, created}`. A status change appends a new line with the same id; the last line wins.

**Audit** (`audit`, clear): `{ts, actor, event, target, data: {}}`. Events: `vault.init`, `vault.join`, `readers.add`, `readers.remove`, `share.publish`, `report.save`, `memory.add`, `memory.forget`, `trend.add`.

## Vault layer

```text
agentscan.json                       manifest                                   [clear]
readers.json                         readers                                    [clear, protected by CODEOWNERS]
people/{person}/status.json                                                     [clear]
people/{person}/coverage/YYYY-MM.jsonl.age
people/{person}/episodes/YYYY-MM.jsonl.age      month = the episode's `started`
people/{person}/summaries/{period}.json.age
people/{person}/inventory.json.age
reports/{id}/report.json.age  report.md.age  [team.md clear, optional]
memory/facts.jsonl.age
trends/YYYY-MM.jsonl.age
.agentscan/audit/YYYY-MM.jsonl                                                   [clear]
.github/CODEOWNERS                   written by `vault init` for git vaults
.gitattributes                       `.agentscan/audit/*.jsonl merge=union`
```

`vault/base.py`:

```python
class Vault:
    root: str                      # local directory holding the working copy
    def sync(self) -> None         # path: no-op. git: clone or pull.
    def read(self, rel) -> bytes   # FileNotFoundError when absent
    def write(self, rel, data: bytes) -> None
    def exists(self, rel) -> bool
    def list(self, rel_dir) -> list[str]          # names, sorted; [] when absent
    def remove(self, rel) -> None
    def commit(self, message, paths) -> None      # path: no-op. git: add paths, commit, push; on rejection pull --rebase and push once more.
    def actor(self) -> str                         # config identity email, else `git config user.email`
```

The git backend shells out to `git`, keeps its clone in `cache/vault-{sha256(url)[:12]}`, and holds an exclusive `fcntl` lock on `cache/vault-{hash}.lock` around clone, pull, commit and push. An empty remote is valid: `vault init` makes the first commit.

## Encryption

- `crypt.encrypt` runs `age -r KEY ... -o -` over stdin; `decrypt` runs `age -d -i IDENTITY`. Binary (non-armored) output.
- Recipients for a person's files: every reader whose scope is `all` or includes one of that person's teams (from config identity). Zero recipients is an error for a `git` vault; for a `path` vault with no readers the files are written unencrypted without the `.age` suffix (single-person local use).
- Recipients for reports, facts and trends: every reader with scope `all`, plus the author's own reader key.
- A publish rewrites whole files from `local/shared/`. It never appends to ciphertext.
- Before a publish: compute the readers fingerprint; if it differs from `config.pinned_readers`, exit 2 and print the old and new reader lists. `readers confirm` updates the pin.
- When the fingerprint changed since the last publish, the next publish re-encrypts every file in `local/shared/`, not only the current period.

## Privacy gate (`validate`)

Fails (exit 2) when any file under `local/shared/`:

- fails its schema;
- contains an episode whose local counterpart is `sensitive`, or any `sensitivity` other than `ok`;
- contains a local-only key (`session_id`, `first_prompt`, `last_prompt`, `text`);
- matches a secret pattern (the collector's redaction patterns), an email address other than the person's own, an absolute file path (`/Users/`, `/home/`, `C:\`), or a URL with credentials;
- has a non-empty `project` or `ticket` while project sharing is off.

It reports every finding as `{file, line, rule, excerpt}` with the excerpt masked.
