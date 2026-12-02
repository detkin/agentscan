# agentscan: agent guide

agentscan analyzes how people work with AI coding agents. A person collects and analyzes their own sessions locally and may publish a redacted, encrypted summary to a vault. Named readers analyze the vault across people.

**Status:** scaffold. No mode is implemented yet. See `docs/PLAN.md` for the phases. Do not tell a user a mode works until its script and mode file exist and its tests pass.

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
2. Nothing is published without `scripts/validate.py` passing and the user reading the plaintext and saying yes.
3. Sensitive episodes are never published. They contribute to a count only.
4. Shared records are encrypted to the readers listed in the vault's `readers.toml`. If that list changed since the user last confirmed it, stop and show the change before publishing.
5. Describe, do not grade. No rankings of people, in any output.
6. When unsure whether something is personal or sensitive, treat it as sensitive.

The full boundary is in `DATA_CONTRACT.md`.

## Commands

None yet. Phase 1 adds `python3 scripts/agentscan.py` and a test runner.

## Conventions

- One script, one job, with tests under `tests/`.
- Conventional commit messages.
- Never push without the maintainer's say-so.
