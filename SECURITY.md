# Security and privacy reports

agentscan handles records of how people work, so a privacy failure is a security failure here. Please report both the same way.

## How to report

Use GitHub's private vulnerability reporting on this repository: open the **Security** tab and choose **Report a vulnerability**, or go straight to <https://github.com/detkin/agentscan/security/advisories/new>. The report is visible only to you and the maintainers.

Please do not open a public issue or pull request for something that fits the list below. If private reporting is not available to you, open an issue that says only that you have a security report and would like a private channel. Leave the details out.

## What counts

- Anything that lets prompt text, a file path, a secret or an email address reach a vault, past the privacy gate (`scripts/validate.py`).
- A sensitive episode, or any trace of one beyond the count, appearing in shared output.
- A way for someone who is not a listed reader, or a reader outside their team scope, to read a person's records.
- A publish that goes out without the person's consent: without `--yes`, without standing consent in their own config, or past a changed readers list.
- A way to change `readers.json` that a person's local pin does not catch.
- A script that writes user data into this repository, or outside the data root and the vault.
- The dashboard or any other derived file making a network request or leaking decrypted content.
- An automatic-mode hook or unattended run that gives a coding agent more permission than [docs/HOOKS.md](docs/HOOKS.md) describes.

Known and accepted limits are written down in [DATA_CONTRACT.md](DATA_CONTRACT.md) and [docs/PLAN.md](docs/PLAN.md): for example, everyone with access to a vault can see who published and when, and a leaked reader key exposes what was encrypted to it. Those are not vulnerabilities, though a suggestion for doing better is welcome as an ordinary issue.

## What to include

- What you did, what you expected and what happened.
- A reproduction on synthetic data. `tests/fixtures/make_fixtures.py` builds fake session stores you can start from.
- The operating system, Python version and commit you ran.

Never include real session data, real prompts or real keys in a report, even a private one.

## What happens next

This is a small project in an early state. There is no release process yet, so a fix lands on `main` with a test that holds it in place, and the advisory is published once the fix is in.
