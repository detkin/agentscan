# Data contract

Three layers. The boundary between them is the main rule of this project.

## 1. System layer (this repository)

`AGENTS.md`, `modes/`, `scripts/`, `schemas/`, `templates/`, `.agents/`, docs. Updated by pulling the repository. Contains no user data.

## 2. Local layer (never shared)

Lives under the data root, `~/.agentscan/` by default (`AGENTSCAN_HOME` overrides it).

| Path | Holds |
| --- | --- |
| `config.json` | Profiles: vault type and location, identity, pinned readers fingerprint |
| `local/threads/` | Normalized, redacted sessions, including prompt text |
| `local/coverage.jsonl`, `local/batches/` | Scan windows; analysis input regenerated from threads |
| `local/analysis/` | Episodes, including sensitive ones, and working notes |
| `local/reports/` | The person's private reports |
| `local/shared/` | Plaintext of exactly what has been published, kept so it can be re-encrypted |
| `keys/` | A reader's private key, if this person is a reader |
| `cache/` | Clones of git vaults and decrypted reader caches |

Nothing in this layer is ever written to a vault except the contents of `local/shared/`, and only after encryption.

## 3. Vault layer (shared)

A folder or a private git repository. See `docs/PLAN.md` for the full layout.

| Record | Encrypted | May contain | Must never contain |
| --- | --- | --- | --- |
| `agentscan.json` | No | Org name, roster, policy | Anything about a person's work |
| `readers.json` | No | Reader names, emails, public keys, scope | Private keys |
| `people/{person}/status.json` | No | Last published, periods covered | Counts or content |
| `people/{person}/coverage` | Yes | Source, window, session counts | Session content |
| `people/{person}/episodes` | Yes | Objective, summary, stats, tools, skills, MCP server names | Prompt text, file paths, secrets, sensitive episodes |
| `people/{person}/summaries` | Yes | Per-period summary document | The same exclusions |
| `reports/` | Yes, except an optional `team.md` | Cross-person analysis | Rankings of people |
| `memory/`, `trends/` | Yes | Durable facts, detected trends | Raw prompt text |
| `.agentscan/audit/` | No | Who published or generated what, when | Content |

## Enforcement

- `scripts/validate.py` rejects a publish that fails a schema, includes a sensitive episode, or matches a secret, email or file-path pattern.
- A test asserts that no path in the system layer overlaps the local or vault layers.
- Neither exists yet. They are phase 1 and phase 4 deliverables.
