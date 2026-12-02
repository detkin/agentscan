# agentscan

See how you and your team work with AI coding agents, without sending anyone's sessions to a server.

**Status: in development.** The design is in [docs/PLAN.md](docs/PLAN.md) and the router skill lists which modes are ready. The collector has only been run against synthetic fixtures so far.

## What it will do

agentscan is a set of agent skills plus a few small scripts. You run it from inside the coding agent you already use (Claude Code, Codex, Gemini CLI, Cursor, OpenCode).

For one person:

1. **Collect** the session logs your coding agents already keep on your machine, and strip secrets.
2. **Analyze** them locally into episodes of work, types of work and habits.
3. **Share**, if you choose, a redacted summary to a vault. You read exactly what will be shared first.

For a team:

4. A named **reader** (a manager, or whoever runs the analysis) pulls the vault and generates reports: what the team works on with AI, which habits the strongest users share, and what is worth spreading.

## Privacy model

- Raw sessions and prompt text never leave your laptop.
- The vault holds only manager-safe facts: episode titles and summaries, counts, tools used.
- The vault is one private git repository. Each person's records are encrypted with [age](https://age-encryption.org) to the public keys of the named readers. Teammates who clone the vault hold ciphertext they cannot read.
- The list of readers lives in the vault, can be protected by a push rule, is pinned on your machine, and is shown to you before every publish.

What this does not hide from teammates: that you published, when, and roughly how much.

## Vault backends

| Backend | Use |
| --- | --- |
| `path` | A local folder. The default for one person. |
| `git` | One private repository per team. |
| `hosted` | Planned. |

## Layout

```text
AGENTS.md                           agent guide (CLAUDE.md, CODEX.md, GEMINI.md point here)
DATA_CONTRACT.md                    what belongs to the tool, what belongs to you, what may enter a vault
.agents/skills/agentscan/SKILL.md   the router: /agentscan <mode>
modes/                              one Markdown file per mode
scripts/                            collection, redaction, stats, validation, encryption, vault I/O
schemas/                            JSON Schema for every vault record
docs/PLAN.md                        the build plan
```

## Credits

The skills-first structure follows [career-ops](https://github.com/santifer/career-ops). The vault backends follow [sx](https://github.com/sleuth-io/sx).

## License

Apache-2.0
