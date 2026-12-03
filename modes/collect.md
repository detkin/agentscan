# Mode: collect

Read the session logs the user's coding agents keep on this machine, redact them, and write them into the local layer. Nothing leaves the laptop in this mode.

## Before collecting

Tell the user, in two or three sentences:

- A script reads the session logs their coding agents already keep on this machine, for the last 30 days unless they want another window.
- It strips secrets and email addresses, then writes one file per session under `~/.agentscan/local/threads/` (or under `AGENTSCAN_HOME`). Those files hold clipped prompt text and stay local. This mode publishes nothing and contacts no vault.
- SQLite stores are read from a temporary copy, so a running editor is not disturbed.

If `config show` reports no identity email, say that coverage lines will carry an empty person until `setup` has run. Collecting still works.

## Run

```bash
python3 scripts/agentscan.py collect --days 30 --json
```

- `--days N` sets the window. A session counts when its last activity falls inside it.
- `--sources a,b` limits the run to some source ids. `--list-sources` prints the ids and whether each store was found on this machine.
- Running it again is safe. A session seen before has its thread file rewritten, threads outside the window are kept, and one coverage line per store found is appended to `local/coverage.jsonl`.
- Exit code 1 means a handled failure with one line on stderr: an unknown source id, or a `config.json` that is not valid JSON. Show the line and stop.

## Afterwards

Show the user the summary from the command output and nothing else:

- sessions per source, split into human and automated, with prompt counts;
- the totals: sessions, prompts, secrets redacted, threads written;
- every entry in `notes`. A note means a store was found but could not be read, in whole or in part. Name the tool (`sources_failed`, `sources_unreadable_in_part`) and say its sessions may be missing. No coverage line is written for what could not be read.

Rules:

- Never print or quote prompt text in this mode. Do not open the thread files to "check" them. If the user asks to see a thread, give them the path and let them open it.
- Every number comes from the command output. Do not count files yourself.
- Automated sessions are ones whose first prompt appears five or more times across the collected threads (a scheduled job, a script). They are kept and counted, and left out of the analysis. Say how many were set aside.
- A source with prompts but little recorded work may simply not log its tool calls. Say so instead of reading it as light use.
- Token counts are filled in for Claude Code and Codex only. Every other source reports zero tokens, which means "not recorded", not "none used".

How far to trust it: every format other than Claude Code, Codex and Cowork has only been exercised against synthetic fixtures, and those fixtures were written from a third-party parser's source, not from real machines. If the user relies on one of those tools and its counts look wrong or empty, say this plainly and suggest they open an issue with the shape of the store (never its contents).

Then offer the next step: `analyze`.

## When nothing is found

1. Run `python3 scripts/agentscan.py collect --list-sources` and tell the user which stores were found on this machine.
2. If stores were found but the window is empty, run collect once more with `--days 90`.
3. If there is still nothing, say which tools were checked and stop. The user probably works in a tool on the unsupported list below. Do not invent sessions and do not go looking for logs by hand.

## What is read

| Source id | Tool | Store |
| --- | --- | --- |
| `claude-code` | Claude Code | `~/.claude/projects` |
| `cowork` | Claude Cowork (the desktop app's agent) | the Claude app's `local-agent-mode-sessions` folder |
| `codex` | OpenAI Codex CLI | `~/.codex/sessions` (`CODEX_HOME`) |
| `gemini` | Gemini CLI | `~/.gemini/tmp/*/chats` |
| `cursor` | Cursor, editor agent and CLI | `state.vscdb` in Cursor's app data, `~/.cursor/projects/*/agent-transcripts` |
| `copilot` | GitHub Copilot, CLI and VS Code agent | `~/.copilot/session-state`, VS Code `chatSessions` |
| `kiro` | Kiro, IDE and CLI | `~/.kiro/sessions`, Kiro's app data for 1.x |
| `opencode` | OpenCode | `~/.local/share/opencode` databases and file storage |
| `cline` | Cline, Roo Code and Kilo Code extensions | task folders in VS Code, Cursor, Windsurf, Kiro, VSCodium |
| `kilo` | Kilo CLI | `~/.local/share/kilo` |
| `qwen` | Qwen Code | `~/.qwen` |
| `antigravity` | Google Antigravity | `~/.gemini/antigravity*/brain/*` transcripts |
| `amp` | Amp | `~/.local/share/amp/threads` |
| `droid` | Factory Droid | `~/.factory/sessions` |
| `goose` | Goose | `~/.local/share/goose/sessions/sessions.db` |

Forks, resumes and sub-agents are counted once (`scripts/collect/lineage.py`). A fork or branch that starts with a copy of its parent's history (Claude Code, Codex, Qwen, OpenCode, Goose, Factory Droid, Copilot) has the copy left out when the parent's own record is on disk, so each prompt belongs to the session it was typed in. Sub-agents, dispatched tasks, subtasks and best-of-N attempts (Claude Code, Codex, Cowork, Gemini, Qwen, OpenCode, Goose, Roo Code, Cursor) are folded into the session that started them as sub-agent work, never counted as a person's session. Only Claude Code, Codex and Cowork were checked against real stores; the rest follow the vendors' source or docs, and Copilot's fork format is not documented, so it is matched by request ids.

One source id can write threads under more than one name. `copilot` writes `copilot-cli`, `copilot-vscode` and `copilot-chat`; `cursor` writes `cursor` and `cursor-agent`. The summary lists the names it wrote.

## What is not read

- **Windsurf.** Its own Cascade history is encrypted on disk. Cline or Roo Code running inside Windsurf are read.
- **Aider, Zed's agent, Warp, Crush, JetBrains AI.** Not covered.
- **Cloud agents** (ones that run on a vendor's servers). Their history is not on this disk.
- **AI chat in a browser.** Not on disk at all.

When the user mentions using one of these, say that the collected picture leaves it out, and repeat that in any later report.
