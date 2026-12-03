# Mode: update

Brings this copy of agentscan up to date with its origin: the installed app when `PROJECT_ROOT` is the app directory, a clone when the session runs in one. It works on the tool's own repository only and never touches the data root or a vault. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## 1. Check

```bash
python3 scripts/agentscan.py update check --json
```

It fetches from `origin` and changes nothing else. Show `version`, `branch`, `commit_short`, whether the tree is `clean`, and the `state`:

| `state` | Say | Next |
| --- | --- | --- |
| `up_to_date` | Nothing to do. | Stop. |
| `behind` | origin has `behind` newer commits. | Go to step 2. |
| `ahead` | This checkout has local commits origin lacks. | Stop; nothing to pull. |
| `diverged` | Both sides have moved. | Stop. The user resolves it with git; do not rebase, merge or reset for them. |
| `offline` | origin could not be reached; show `fetch_error`. | Stop; try again when online. |
| `no_remote`, `no_upstream`, `detached` | Show `explain`. | Stop. |
| `not_a_git_checkout` | This copy was installed another way (for example as a plugin). | Tell the user to update it the way they installed it. |

## 2. Show what would change

When `state` is `behind`, list `incoming` (commit, date, subject), newest first. For more detail the user can run, from the tool's folder:

```bash
git log --stat HEAD..origin/<branch>
```

If `clean` is false, list `changed_files` and say that `update apply` will refuse until the user has committed, stashed or discarded those changes themselves. Do not stash, reset or check out files for them.

## 3. Ask, then apply

Ask whether to apply. Only on a clear yes:

```bash
python3 scripts/agentscan.py update apply --json
```

- It runs `git pull --ff-only` and nothing else: no merge commit, no rebase, no force.
- Exit code 1 with one line on stderr means it refused or git failed. Show the line and stop.

## 4. Doctor and report

`update apply` runs `doctor` with the updated code and returns it under `doctor`. Report:

- `from` and `to`, the number of `commits`, and `version_before` and `version_after`;
- every doctor check that is not `ok`, with what `modes/doctor.md` says to do about it. Exit code 1 with complete JSON means the update worked and a doctor check failed;
- if `doctor.ran` is false, run `doctor --json` yourself and report that;
- `install`, which is null for a clone. For an installed app the skill entries were redone with the updated code: name every entry in `install.links` whose `action` is `create` or `update` (a refreshed copy, or a coding agent that is now supported). If `install.ran` is false, show `install.detail` and offer to run `install --refresh --json`.

If the version changed, tell the user to start a new agent session so the router and modes are read fresh. If a schedule is installed (`schedule status --json`), it keeps working as long as the checkout has not moved. An installed app does not move, which is why hooks belong there.

## Do not

- Do not run `git pull`, `git reset`, `git stash` or `git checkout` yourself in place of `update apply`.
- Do not edit files in the checkout to make the tree clean.
- Do not touch `~/.agentscan` (or `AGENTSCAN_HOME`) in this mode.
