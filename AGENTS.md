# agentscan: agent guide

agentscan analyzes how people work with AI coding agents. A person collects and analyzes their own sessions locally and may publish a redacted, encrypted summary to a vault. Named readers analyze the vault across people.

**Status:** in development. The router skill lists which modes are ready. `docs/PLAN.md` has the phases and `docs/SPEC.md` is the technical contract. Do not tell a user a mode works until its script and mode file exist and its tests pass.

## This repository is public

- No secrets, tokens, private hostnames, customer names or private repository names anywhere.
- No real session data, not even redacted, in fixtures. Fixtures are synthetic.
- Build only on the Python 3.9+ standard library. The external dependencies are two binaries: `age`, and OpenSSH's `ssh-keygen` (8.1 or newer), which signs key changes and checks those signatures.

## Architecture (do not redesign it)

- **Skills carry the logic.** Analysis lives in `modes/*.md`. Scripts in `scripts/` do deterministic work only: collection, redaction, stats, validation, encryption, vault I/O. Do not move judgment into scripts or arithmetic into modes.
- **Files are canonical.** Vault records are JSON or JSONL validated by `schemas/`. Any index or dashboard is derived and safe to delete.
- **One vault interface.** Modes call `scripts/agentscan.py`; they never touch vault files or git directly. Backends: `path`, `git`, later `hosted`. All path construction lives in `scripts/vault/layout.py`.
- **Each person writes only `people/{person}/`.**
- **Hook paths point at a stable install.** Hooks and the scheduled job record the absolute path of `scripts/agentscan.py` and of the Python interpreter. `install.sh` puts the code at one fixed place (the app directory, `~/.local/share/agentscan/app`), and `auto enable` and `schedule install` refuse a path inside a coding agent's plugin cache. All app-install paths are built in `scripts/apppaths.py`; the app directory holds no user data and never contains, or sits inside, the data root. `docs/install.md` has the routes.
- **Team names have one spelling.** Every team or scope name that is stored or compared goes through `scripts/teams.py` (lowercase, hyphens for spaces). Do not compare team names any other way.

## Privacy rules (binding on every mode)

1. Raw sessions and prompt text stay under the user's local data root. They are never written to a vault.
2. Nothing is published without the privacy gate passing (`python3 scripts/agentscan.py validate`, which every publish runs again itself) and the person's consent. Consent takes one of two forms. Either the person reads the plaintext and says yes to that publish, or they turn on automatic sharing once, during setup, after being shown plainly what it means, and can turn it off at any time (`auto disable`). Under automatic sharing the gate still runs before every publish, a gate finding stops the publish until the person has dealt with it (so does a key change that needs their confirmation, see rule 4), and the stop is shown to them at their next session. It is never dropped silently and never bypassed.
3. Sensitive episodes are never published. They contribute to a count only.
4. Shared records are encrypted to the vault's scope keys (`all`, and one per team), never to a person directly. The readers are whoever currently holds a scope's private key, and only someone who holds it can pass it on. Adding a reader does not need each person's approval and does not stop anyone's publish: the new reader can open what is already there, and every person is told: in `share show`, and at their next session start when a session-start hook is installed (`auto notice` looks at the vault itself, at most once an hour, whether automatic mode is on or off; `auto enable --notices-only` installs that hook alone). Without a hook they are told at their next `share show`, publish or run of any mode; never promise "at your next session" to someone who has no hook. Tell people this when they join. A rotated key, or a scope getting its first key, is checked first: the new key has to be signed by the key before it (a team's first key by `all`), and the person's tool verifies that against the key it pinned. A key change that verifies follows the vault's `readers_changes` policy: `notify` (the default) accepts it and tells the person who changed it and that it was signed by the previous key; `confirm` stops their next publish until they run `readers confirm`. These always stop the publish until the person has confirmed, under both policies: a new key that is not signed by the previous one (push access is all it takes to add such a key), a key the person's machine cannot check because `ssh-keygen` is missing or too old, a key that changed without a new generation or forks the key's history, and a key replaced with `readers recover` (a lost key, replaced without the old one, so nothing could sign it). Never work around any of these stops, and never advise a person to confirm a key that is not signed before the vault's owner has told them, outside the vault, that it was meant.
5. Compare only on counted work, and only in the report. The report page (`templates/report.html`) shows each person's share of the work, orders people by it, flags anyone well below the team's median session count, and carries per-person strengths and ideas to improve that the report's author writes from the numbers. Nothing ranks people anywhere else: no scores, tiers or leaderboards, and the other modes describe.
6. When unsure whether something is personal or sensitive, treat it as sensitive.

The full boundary is in `DATA_CONTRACT.md`.

## Commands

- CLI: `python3 scripts/agentscan.py <command> [<sub>] [options]`. `docs/SPEC.md` has the full table of commands, flags, outputs and exit codes. Every command takes `--json`. The groups, one file each under `scripts/commands/`:
  - setup and health: `config`, `vault`, `doctor`, `update`, `install` (with `install status`), `uninstall`, `root`
  - a person's own pipeline: `collect`, `batches`, `episodes`, `summary`, `stats`, `share`, `validate`, `schedule`, `auto`
  - readers: `readers`, `sync`, `query`, `report`, `memory`, `trends`, `dashboard`
- Tests: `make test` (needs `git`, `age` and `ssh-keygen`); must pass on Python 3.9 and current
- Errors: raise `UserError` or `Blocked` from `scripts/errors.py`

## Conventions

- One script, one job, with tests under `tests/`.
- Always run commands with a throwaway `AGENTSCAN_HOME` (a fresh temporary directory) in tests and experiments, so nothing reads or creates the real `~/.agentscan`. Anything that touches a coding agent's own config or the home folder (`auto enable`, `scripts/hooks/`, `install`, `uninstall`, `install.sh`) also needs a throwaway `HOME`.
- Conventional commit messages.
- Never push without the maintainer's say-so.
