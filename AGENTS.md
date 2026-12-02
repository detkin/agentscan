# agentscan: agent guide

agentscan analyzes how people work with AI coding agents. A person collects and analyzes their own sessions locally and may publish a redacted, encrypted summary to a vault. Named readers analyze the vault across people.

**Status:** in development. The router skill lists which modes are ready. `docs/PLAN.md` has the phases and `docs/SPEC.md` is the technical contract. Do not tell a user a mode works until its script and mode file exist and its tests pass.

## This repository is public

- No secrets, tokens, private hostnames, customer names or private repository names anywhere.
- No real session data, not even redacted, in fixtures. Fixtures are synthetic.
- Build only on the Python 3.9+ standard library. The single external dependency is the `age` binary.

## Architecture (do not redesign it)

- **Skills carry the logic.** Analysis lives in `modes/*.md`. Scripts in `scripts/` do deterministic work only: collection, redaction, stats, validation, encryption, vault I/O. Do not move judgment into scripts or arithmetic into modes.
- **Files are canonical.** Vault records are JSON or JSONL validated by `schemas/`. Any index or dashboard is derived and safe to delete.
- **One vault interface.** Modes call `scripts/agentscan.py`; they never touch vault files or git directly. Backends: `path`, `git`, later `hosted`. All path construction lives in `scripts/vault/layout.py`.
- **Each person writes only `people/{person}/`.**

## Privacy rules (binding on every mode)

1. Raw sessions and prompt text stay under the user's local data root. They are never written to a vault.
2. Nothing is published without the privacy gate passing (`python3 scripts/agentscan.py validate`, which every publish runs again itself) and the person's consent. Consent takes one of two forms. Either the person reads the plaintext and says yes to that publish, or they turn on automatic sharing once, during setup, after being shown plainly what it means, and can turn it off at any time (`auto disable`). Under automatic sharing the gate still runs before every publish, a gate finding or a changed readers list stops the publish until the person has dealt with it, and the stop is shown to them at their next session. It is never dropped silently and never bypassed.
3. Sensitive episodes are never published. They contribute to a count only.
4. Shared records are encrypted to the readers listed in the vault's `readers.json`. If that list changed since the user last confirmed it, stop and show the change before publishing.
5. Describe, do not grade. No rankings of people, in any output.
6. When unsure whether something is personal or sensitive, treat it as sensitive.

The full boundary is in `DATA_CONTRACT.md`.

## Commands

- CLI: `python3 scripts/agentscan.py <command> [<sub>] [options]`. `docs/SPEC.md` has the full table of commands, flags, outputs and exit codes. Every command takes `--json`. The groups, one file each under `scripts/commands/`:
  - setup and health: `config`, `vault`, `doctor`, `update`
  - a person's own pipeline: `collect`, `batches`, `episodes`, `summary`, `stats`, `share`, `validate`, `schedule`, `auto`
  - readers: `readers`, `sync`, `query`, `report`, `memory`, `trends`, `dashboard`
- Tests: `make test` (needs `git` and `age`); must pass on Python 3.9 and current
- Errors: raise `UserError` or `Blocked` from `scripts/errors.py`

## Conventions

- One script, one job, with tests under `tests/`.
- Always run commands with a throwaway `AGENTSCAN_HOME` (a fresh temporary directory) in tests and experiments, so nothing reads or creates the real `~/.agentscan`. Anything that touches a coding agent's own config (`auto enable`, `scripts/hooks/`) also needs a throwaway `HOME`.
- Conventional commit messages.
- Never push without the maintainer's say-so.
