# Contributing to agentscan

Thanks for looking. The project is early: everything is built and tested, but only against synthetic data. The most useful contributions right now are reports from real machines.

## What helps most

- **Run the collector for one tool on your own machine and tell us what happened.** `python3 scripts/agentscan.py collect --list-sources` shows which stores were found, and `collect --sources ID --days 7` reads one of them. If the counts are empty or odd, open an issue that describes the shape of the store: file names, the keys of a record, the type of each value. A synthetic reproduction (a made-up record with the same shape, ideally as a change to `tests/fixtures/make_fixtures.py`) is the best possible report.
- **Try a session hook in the real tool.** `auto enable --dry-run` prints the entries it would add. Tell us whether the hook fired, and what the vendor's format looks like today if it differs from [docs/HOOKS.md](docs/HOOKS.md).
- **Try it on macOS**, where the launchd path has only run with the system calls stubbed, and against a real GitHub remote.
- **Read the privacy boundary critically.** [DATA_CONTRACT.md](DATA_CONTRACT.md) says what may leave a laptop. A way around it is a security issue: see [SECURITY.md](SECURITY.md).

## Never share real session data

This rule has no exceptions, and it applies to issues, pull requests, fixtures and screenshots:

- No real sessions, prompts, episode text or `share show` output, not even redacted.
- No secrets, tokens, private hostnames, customer names or private repository names.
- Describe a format by its shape. Invent the values.

If you are unsure whether something is personal or sensitive, treat it as sensitive and leave it out.

## Where things are

| Document | What it holds |
| --- | --- |
| [docs/PLAN.md](docs/PLAN.md) | The design, the vault layout, the build phases and the known risks |
| [docs/SPEC.md](docs/SPEC.md) | The technical contract: every command, flag, output, exit code and record shape |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | What may live in each layer (repository, laptop, vault) and what enforces it |
| [docs/HOOKS.md](docs/HOOKS.md) | The session hook and unattended command for each tool, and how far each was verified |
| [AGENTS.md](AGENTS.md) | The guide coding agents follow in this repository |
| [docs/status.md](docs/status.md) | What is tested, the known limits and the roadmap |
| [docs/install.md](docs/install.md) | The installer, the plugin and the clone route, and where the installed pieces go |

The README stays short. User-facing detail goes into a guide under `docs/` that the README's Documentation table links to, and each guide ends with a link to the next one.

## Working from a clone

Contributors do not need the installer. Clone the repository and open your coding agent in the clone: the skill is found at project level and every command is `python3 scripts/agentscan.py ...`. To try the installer with your checkout, uncommitted files included, give it throwaway folders so that nothing lands in your real home:

```bash
HOME="$(mktemp -d)" AGENTSCAN_HOME="$(mktemp -d)" sh install.sh --from . --dry-run
```

`--from` clones your checkout into the app directory and copies the files you have not committed on top. Hooks and scheduled jobs record the absolute path of `scripts/agentscan.py`, so code that installs one must refuse a path that will not outlive an update (`apppaths.unstable_reason`). App-install paths are built in `scripts/apppaths.py` only, the same way data-root paths are built in `scripts/paths.py` only. [docs/install.md](docs/install.md) describes the three routes and [docs/INSTALL-RESEARCH.md](docs/INSTALL-RESEARCH.md) records where each coding agent looks for user-level skills.

## Running the tests

```bash
make test
```

That runs `python3 -m unittest discover -s tests -t . -v`. The tests need `git`, the `age` binary (the `age` package also provides `age-keygen`) and OpenSSH's `ssh-keygen`, version 8.1 or newer, on the PATH. Tests that need a binary skip when it is missing, so check the summary line for skips before you trust a green run; CI sets `AGENTSCAN_REQUIRE_BINARIES=1`, which turns a missing binary into a failure. They must pass on Python 3.9 and on a current Python, which is what CI runs.

When you experiment by hand, use a throwaway data root so nothing reads or creates your real `~/.agentscan`:

```bash
AGENTSCAN_HOME="$(mktemp -d)" python3 scripts/agentscan.py doctor
```

## Rules of the repository

These come from [AGENTS.md](AGENTS.md), which is also what coding agents follow here.

- **Standard library only.** Python 3.9 or newer, no third-party packages. The external dependencies are two binaries: `age`, and OpenSSH's `ssh-keygen` (8.1 or newer) for signing key changes. All use of `ssh-keygen` goes through `scripts/sigs.py`.
- **Skills carry the logic.** Analysis and judgment live in `modes/*.md`. Scripts in `scripts/` do deterministic work: collection, redaction, stats, validation, encryption, vault I/O. Do not move judgment into scripts or arithmetic into modes.
- **One script, one job, with tests** under `tests/`. Fixtures are synthetic.
- **Files are canonical.** Vault records are JSON or JSONL validated by `schemas/`. Change a shape in [docs/SPEC.md](docs/SPEC.md) first, then in `schemas/`.
- **Path construction has one home per layer:** `scripts/paths.py` for the data root, `scripts/vault/layout.py` for the vault.
- **Describe, do not grade.** No output ranks people.
- **Documentation is tested.** Every command line in the README, the guides under `docs/`, the spec and the mode files is checked against the real argument parser, so a new flag needs its documentation and a renamed one needs every mention updated. Links, anchors and the README's length are tested too (`tests/test_readme.py`).

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/) messages, for example `fix(collect): read the new Gemini session layout`.
- Keep a pull request to one change, with the test that would have caught the problem.
- Say what you ran it on (operating system, Python version, which coding agent) when the change concerns a real tool.
