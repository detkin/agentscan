# Where coding agents find user-level skills

Research for the installer, done on December 3, 2026. The question: can agentscan put its skill in one place, `~/.agents/skills/agentscan`, and have every coding agent on the machine find it, or does each agent need an entry in its own folder?

Every row below says what was read and where. "Vendor docs" means the vendor's own documentation page was fetched and read on that date. Nothing here was confirmed by loading the skill in a real agent: this project has not done that yet.

## Verdict

The hypothesis was "even Claude Code now reads `.agents`, so one entry in `~/.agents/skills` may be enough." It is half right.

- **Refuted for Claude Code.** Its skills page lists `~/.claude/skills/<name>/SKILL.md` as the personal location and does not mention `.agents/skills` at any level. What Claude Code added (v2.1.277, September 2026) is reading `AGENTS.md` when a project has no `CLAUDE.md`. That is the instructions file, not the skills folder. The request to read `.agents/skills` is still open in the tracker's discussion.
- **Confirmed for most others.** Codex, Gemini CLI, GitHub Copilot, Kiro CLI, OpenCode, Kilo, Qwen Code, Amp and Goose all document `~/.agents/skills` as a user-level location. For Codex it is the only one.
- **Not read, or not documented, by four more:** Cline, Google Antigravity, Roo Code and Factory Droid.

So the installer writes `~/.agents/skills/agentscan` once, and adds an entry in an agent's own folder only where that agent needs it: Claude Code, Cursor, Kiro, Cline, Antigravity, Roo Code, Factory Droid.

## Per agent

| Agent | User-level skills location(s) | Reads `~/.agents/skills`? | Symlinked skill folders | Source | What the installer writes |
| --- | --- | --- | --- | --- | --- |
| Claude Code | `~/.claude/skills` | No | Followed, documented | Vendor docs [1], tracker [2] | Symlink in `~/.claude/skills` |
| OpenAI Codex CLI | `$HOME/.agents/skills` (and `/etc/codex/skills` for admins) | Yes, the only user location | Followed, documented | Vendor docs [3] | Shared entry only |
| Gemini CLI | `~/.gemini/skills`, `~/.agents/skills` (the alias wins on a name clash) | Yes | Not stated | Vendor docs [4] | Shared entry only |
| Cursor | `~/.cursor/skills`; the agent also loads `~/.agents/skills` | Partly: the agent loads it, the `/` menu of the CLI did not (staff, March 2026) | One user reported a symlink in `~/.cursor/skills` not loading; unresolved | Vendor forum [5][6]; docs page could not be opened | Shared entry, plus a copy in `~/.cursor/skills` |
| GitHub Copilot (CLI, VS Code) | `~/.copilot/skills`, `~/.agents/skills` | Yes | Not stated | Vendor docs [7][8][9] | Shared entry only |
| Kiro | `~/.kiro/skills` (IDE and CLI); `~/.agents/skills` (CLI 3.7.1 and newer) | CLI only | Not stated | Vendor docs [10] | Shared entry, plus a symlink in `~/.kiro/skills` for the IDE |
| OpenCode | `~/.config/opencode/skills`, `~/.claude/skills`, `~/.agents/skills` | Yes | Not stated | Vendor docs [11] | Shared entry only |
| Cline | `~/.cline/skills` | Not documented | Not stated | Vendor docs [12] | Symlink in `~/.cline/skills` |
| Roo Code | `~/.roo/skills` | Unclear | Not stated | Third-party table [13]; vendor page redirected and could not be opened | Symlink in `~/.roo/skills` |
| Kilo Code | `~/.kilo/skills`, `~/.agents/skills` (by default), `~/.claude/skills` (opt-in) | Yes | Not stated | Vendor docs [14] | Shared entry only |
| Qwen Code | `~/.qwen/skills`, `~/.agents/skills` | Yes | Followed, documented | Vendor docs [15] | Shared entry only |
| Google Antigravity | `~/.gemini/config/skills` (App, CLI, IDE) | No: only the workspace `.agents/skills` | Not stated | Vendor docs [16] | Symlink in `~/.gemini/config/skills` |
| Amp | `~/.config/agents/skills`, `~/.agents/skills`, `~/.config/amp/skills`, `~/.claude/skills` | Yes | Not stated | Vendor docs [17] | Shared entry only |
| Goose | `~/.agents/skills` (recommended), `~/.claude/skills` | Yes | Not stated | Vendor docs [18] | Shared entry only |
| Factory Droid | `~/.factory/skills` | Unclear | Not stated | Third-party table [13]; vendor page redirected and could not be opened | Symlink in `~/.factory/skills` |

The Agent Skills standard itself does not say where skills live. Its client implementation guide [19] calls `.agents/skills/` "a widely-adopted convention", recommends that a client scan both its own folder and `~/.agents/skills/`, and notes that some clients also scan `.claude/skills/`. It says nothing about symbolic links.

## Decisions taken from this

**One shared entry, plus own-folder entries where needed.** `~/.agents/skills/agentscan` is written when at least one installed agent reads that location, or when `~/.agents` already exists. An agent's own folder is written only when that agent's config folder already exists (the agent is installed).

**Symlink by default, absolute.** The entry is a symbolic link to `<app>/.agents/skills/agentscan`. An absolute target is right here because the link and the app live in unrelated parts of the home folder, the app directory is fixed by design, and a relative link breaks when either side is itself reached through a link (a `~/.claude` kept in a dotfiles repository, for example). Three vendors document following such links (Claude Code, Codex, Qwen Code). The rest do not say. The widely used `skills` installer [13] links into these same folders by default, which is indirect evidence that links are read, and nothing more than that.

**Copy for Cursor.** The one report of a link not loading is for `~/.cursor/skills`, so that entry is a copy. `agentscan update apply` refreshes copies. `install --copy` makes every entry a copy, for anyone who finds another agent that does not follow links.

**Duplicates are accepted.** Cursor, OpenCode, Amp, Goose and VS Code can see the skill in two folders (`~/.agents/skills` and `~/.claude/skills`, or their own). Amp, Gemini CLI, Kiro and Qwen Code document that the first one found under a name wins. For the others this was not checked.

**Where the docs were out of reach.** For Roo Code and Factory Droid the vendor pages redirected to hosts that could not be fetched from the research environment, so their rows rest on the third-party table alone. The installer still writes there, because the folder is only touched when the agent is installed and a wrong guess costs one unused link that `agentscan uninstall` removes.

## What was not verified

- No real coding agent has loaded the skill from any of these locations in this project's testing.
- Cursor's own skills documentation: every `cursor.com/docs` address redirected to a host that could not be fetched. The Cursor row rests on forum posts by staff and users.
- Whether Gemini CLI, Copilot, Kiro, OpenCode, Cline, Kilo, Antigravity, Amp and Goose follow a symlinked skill folder.
- Windows. The installer targets macOS and Linux.

## Sources

All fetched on December 3, 2026.

1. Claude Code skills: https://code.claude.com/docs/en/skills
2. Claude Code tracker, "Support for AGENTS.md and .agents/skills/": https://github.com/anthropics/claude-code/issues/31005
3. Codex, "Build skills" (the page `developers.openai.com/codex/skills` redirects here): https://learn.chatgpt.com/docs/build-skills
4. Gemini CLI skills: https://geminicli.com/docs/cli/skills/
5. Cursor forum, "Skills in ~/.agents/skills are not loaded by the CLI": https://forum.cursor.com/t/skills-in-agents-skills-are-not-loaded-by-the-cli/155358
6. Cursor forum, ".agents/skills discovery": https://forum.cursor.com/t/agents-skills-discovery/151764
7. GitHub Copilot, about agent skills: https://docs.github.com/en/copilot/concepts/agents/about-agent-skills
8. GitHub Copilot CLI, adding skills: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills
9. VS Code agent skills reference: https://code.visualstudio.com/docs/agents/reference/agent-skills-reference
10. Kiro skills: https://kiro.dev/docs/skills/
11. OpenCode skills: https://opencode.ai/docs/skills
12. Cline skills: https://docs.cline.bot/customization/skills
13. The `skills` installer's table of agent paths (third party): https://mintlify.com/vercel-labs/skills/guides/supported-agents
14. Kilo skills: https://kilo.ai/docs/customize/skills
15. Qwen Code skills: https://qwenlm.github.io/qwen-code-docs/en/users/features/skills/
16. Antigravity skills: https://antigravity.google/docs/skills
17. Amp agent skills: https://ampcode.com/manual/agent-skills
18. Goose, using skills: https://goose-docs.ai/docs/guides/context-engineering/using-skills
19. Agent Skills, adding skills support to a client: https://agentskills.io/client-implementation/adding-skills-support

Could not be opened (redirect to a host the research environment would not fetch): `cursor.com/docs/skills`, `docs.roocode.com/features/skills`, `docs.factory.ai/cli/configuration/skills`.
