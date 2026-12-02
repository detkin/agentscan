# Supported tools

Which coding agents agentscan reads sessions from, which ones automatic mode can hook, and how far each has been verified.

The collector reads the local session stores of the tools below, so a person who uses three of them gets one picture. See which stores exist on your machine:

```bash
python3 scripts/agentscan.py collect --list-sources
```

## Tools

"Automatic hook" says whether automatic mode can add a session hook to that tool. Tools without one are still collected by the hourly scheduled run. "How verified" is about the session format the collector reads.

| Tool | Sessions read | Automatic hook | How verified |
| --- | --- | --- | --- |
| Claude Code | Yes, with token counts | Yes, from vendor docs | Format follows the tool's own logs |
| Claude Cowork (the desktop app's agent) | Yes | No hook mechanism | Format follows the tool's own logs |
| OpenAI Codex CLI | Yes, with token counts | Yes, from vendor docs. Codex skips a new hook until you trust it with `/hooks` | Format follows the tool's own logs |
| Gemini CLI | Yes | Yes, from vendor docs | Third-party parser, synthetic fixtures only |
| Cursor (editor agent and CLI) | Yes | Partly verified: from vendor forum threads, the docs page could not be opened | Third-party parser, synthetic fixtures only |
| GitHub Copilot (CLI and VS Code agent) | Yes | CLI only, from vendor docs | Third-party parser, synthetic fixtures only |
| Kiro (IDE and CLI) | Yes | Partly verified: event names are documented, a complete example is not | Third-party parser, synthetic fixtures only |
| OpenCode | Yes | No (its extension point is a code plugin) | Third-party parser, synthetic fixtures only |
| Cline, Roo Code and Kilo Code (extensions) | Yes | No, nothing confirmed | Third-party parser, synthetic fixtures only |
| Kilo CLI | Yes | No, nothing confirmed | Third-party parser, synthetic fixtures only |
| Qwen Code | Yes | Yes, from vendor docs | Third-party parser, synthetic fixtures only |
| Google Antigravity | Yes | Yes, from vendor docs | Third-party parser, synthetic fixtures only |
| Amp | Yes | No hook mechanism found | Third-party parser, synthetic fixtures only |
| Factory Droid | Yes | No, the docs could not be opened | Third-party parser, synthetic fixtures only |
| Goose | Yes | No hook mechanism found | Third-party parser, synthetic fixtures only |

## How far to trust this table

- **Sessions read.** The formats for Claude Code, Codex and Claude's desktop agent follow those tools' own logs. Every other format was written from a third-party parser's source ([CodeBurn](https://github.com/getagentseal/codeburn)) and has only met synthetic fixtures. The test suite runs all fifteen against synthetic fixtures only. [Status](status.md) says more.
- **Hooks.** "From vendor docs" means the file location, shape and event names were read on the vendor's documentation page on December 2, 2026. No hook has yet fired inside a real tool. [docs/HOOKS.md](HOOKS.md) has the detail for each one.
- **Token counts** are recorded for Claude Code and Codex only. Elsewhere a zero means "not recorded".
- **Background analysis** in automatic mode can run Claude Code, Codex CLI, Gemini CLI, Copilot CLI, Qwen Code or OpenCode. Pick one with `auto enable --harness NAME`.

If a tool gives empty or odd counts on your machine, please open an issue that describes the shape of the store and never its contents. [CONTRIBUTING.md](../CONTRIBUTING.md) explains how.

## Not read

- Windsurf's own Cascade history, which is encrypted on disk. Cline or Roo Code running inside Windsurf are read.
- Aider, Zed's agent, Warp, Crush and JetBrains AI.
- Cloud agents that run on a vendor's servers, and AI chat in a browser. Their history is not on your disk.

## Operating systems

macOS and Linux. Windows is unsupported: the git vault uses `fcntl` file locks, and scheduling covers launchd and cron only.

Next: [Modes](modes.md), for what each `/agentscan` mode does.
