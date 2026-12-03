# Security and privacy reports

agentscan handles records of how people work, so a privacy failure is a security failure here. Please report both the same way.

## How to report

Use GitHub's private vulnerability reporting on this repository: open the **Security** tab and choose **Report a vulnerability**, or go straight to <https://github.com/detkin/agentscan/security/advisories/new>. The report is visible only to you and the maintainers.

Please do not open a public issue or pull request for something that fits the list below. If private reporting is not available to you, open an issue that says only that you have a security report and would like a private channel. Leave the details out.

## What counts

- Anything that lets prompt text, a file path, a secret or an email address reach a vault, past the privacy gate (`scripts/validate.py`).
- A sensitive episode, or any trace of one beyond the count, appearing in shared output.
- A way for someone who does not hold a scope key, or a reader outside their team scope, to read a person's records, or to obtain a scope key without a holder giving it to them.
- A scope's private key, or its private signing key, appearing in clear in a vault, in its history, or left on disk after a command.
- A publish that goes out without the person's consent: without `--yes`, without standing consent in their own config, or past a key change that the vault's `confirm` policy says they must approve.
- A reader added, or a key rotated, without the people affected being told.
- A key replaced without a new generation that a person's tool accepts.
- A new generation of a scope key that a person's tool accepts although it is not signed by the generation before it (or, for a team's first key, by `all`): a forged, copied or replayed signature that verifies, a way to get a key accepted on a machine without `ssh-keygen`, or a way to make a tool forget the key it pinned.
- A way to sign for a scope generation without being able to decrypt for it.
- A script that writes user data into this repository, or outside the data root and the vault.
- The dashboard or any other derived file making a network request or leaking decrypted content.
- An automatic-mode hook or unattended run that gives a coding agent more permission than [docs/HOOKS.md](docs/HOOKS.md) describes.

Known and accepted limits are written down in [DATA_CONTRACT.md](DATA_CONTRACT.md) and [docs/PLAN.md](docs/PLAN.md): for example, everyone with access to a vault can see who published and when; a leaked reader key exposes what its scope keys open; a removed reader who kept a copy of the vault and their key can still read what was published before the rotation; a reader who was just removed, kept the key and can still push can sign a competing next key, which reaches only the people whose tools have not yet seen the real one; a vault made before key changes were signed has the older, weaker boundary (push access) until its first rotation; and someone who joins a vault takes the keys it shows at that moment on first use. Those are not vulnerabilities, though a suggestion for doing better is welcome as an ordinary issue.

## What to include

- What you did, what you expected and what happened.
- A reproduction on synthetic data. `tests/fixtures/make_fixtures.py` builds fake session stores you can start from.
- The operating system, Python version and commit you ran.

Never include real session data, real prompts or real keys in a report, even a private one.

## What happens next

This is a small project in an early state. There is no release process yet, so a fix lands on `main` with a test that holds it in place, and the advisory is published once the fix is in.
