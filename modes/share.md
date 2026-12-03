# Mode: share

Publishes a person's redacted analysis to the vault, encrypted to the vault's scope keys, which its readers hold. Only ever at the user's request, and only after they have read the plaintext. This mode is the interactive path, and it is the same whether or not the user has turned on automatic sharing (`modes/auto.md`): there a tick publishes on its own under their standing consent, through the same gate and the same readers check. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, except `share show`, whose plain output is what the user reads.

Exit codes matter here: 0 is success, 1 is a handled failure (read the one-line message), 2 is a privacy or validation block. A block is never something to work around.

## 1. Preconditions

Check all four. If one fails, say which and stop; point the user to the mode that fixes it.

- **Identity is set.** `config show --json` has a non-empty `identity.email` and `person`. Otherwise: `setup` mode.
- **A vault is configured.** `vault status --json` succeeds. Otherwise: `setup` mode.
- **Nothing is waiting for a confirmation.** `pin` in `vault status --json` is `match` or `accepted`. If it is `blocked` or `unconfirmed`, go to "When a key change needs the user" below before anything else. If `reader_changes` there is not empty, read those changes to the user now.
- **The analysis is built.** `local/episodes.jsonl` and the summary for the period exist under the data root (the `analyze` mode, then `episodes build` and `summary build --period YYYY-MM`). If `share build` reports zero episodes and the user expected some, the analysis has not been built.

## 2. Build the shareable copy

- Run `share build --json` (add `--period YYYY-MM` to rebuild one month only).
- It writes `local/shared/`, the plaintext mirror of the user's folder in the vault. It drops sensitive episodes, removes local-only fields, and blanks project and ticket names unless the user turned project sharing on and the vault's policy allows it (`projects_shared` in the output).
- The output has counts only: `files` (records per file), `removed`, `episodes`, `sensitive_held_back`, `periods` (every month with shared episodes or a summary) and `summary_periods` (the months that have a summary). Report those numbers. A month in `periods` and not in `summary_periods` has episodes and no summary yet: offer `summary build --period` for it before publishing. Do not open the files to recount.

## 3. Run the privacy gate

Run `validate --json`. Exit 0 with `"ok": true` means every file passed. Exit 2 lists `findings`, each `{file, line, rule, excerpt}`. The excerpt is masked on purpose; do not go looking for the full value to paste into the conversation.

For a `.jsonl` file the `line` is the record's line in that shared file. Find the same episode in the local analysis (the `id` is `thread:ordinal`) and fix it there.

| Rule | Means | What to do |
| --- | --- | --- |
| `schema`, `unexpected-file` | A record does not match its schema, or a file that does not belong is in `local/shared/` | Rebuild (`episodes build`, `summary build`, then `share build`). If it persists it is a bug in a script; report it. Tell the user about a stray file; let them remove it. |
| `sensitive-episode`, `sensitivity` | An episode that is sensitive locally is in the shared copy | Run `share build` again; a stale shared file is the usual cause. Never change an episode to `ok` to clear this. |
| `local-only-key` | `session_id`, `first_prompt`, `last_prompt` or `text` is present | Rebuild. These never belong in shared output. |
| `secret:*`, `url-credentials` | Something shaped like a key, token, password assignment or a URL with a password | Rewrite the objective, summary or narrative line in the local analysis so it describes the work without the value. Then `episodes build` or `summary build`, `share build`, `validate`. Tell the user a secret reached their analysis text, in case it needs rotating. |
| `email` | An email address, including the user's own | Rewrite the line without the address (use a role, such as "a reviewer"). |
| `absolute-path` | A path under `/Users/`, `/home/` or a drive letter | Rewrite the line with a file name or a description instead of the path. |
| `project`, `ticket` | A project or ticket name while project sharing is off | Run `share build` again. If the user wants these shared, that is the `setup` mode's sharing preference plus the vault policy, not an edit here. |

Rules for this step:

- Fix the source (`local/analysis/episodes.jsonl` or `local/analysis/narrative/{period}.json`), rebuild, and run `validate` again. Repeat until it passes.
- Never edit a file under `local/shared/` by hand. The next build overwrites it and the gate exists to check what the scripts produce.
- Never bypass the gate, and never mark an episode sensitive or not sensitive just to make a finding disappear. If a finding looks like a false positive, tell the user what the rule is and where it fired, and reword the line. If rewording is not possible, stop and report it.
- When unsure whether an episode is personal, mark it sensitive in the analysis and rebuild. It then counts toward `sensitive_held_back` and nothing else.

## 4. Show the user exactly what will be shared

- Run `share show` (without `--json`; add `--period YYYY-MM` if the user is publishing one month) and present its output to the user in full. Do not summarize, shorten or reorder it. This is where episode objectives are printed, and reading it is the user's check. It opens with who can read it and what stays private, then totals, then every episode by month and work type (objective, then summary), each month's summary, and one line per tool for the scan windows.
- When the user has published before and only wants to see what is new, `share show --since-last-publish` lists the episodes that are new, changed or withdrawn since then, with the same audience and privacy lines. Offer the full screen as well; a yes covers what they were shown.
- Then say, in plain words:
  - **Who can read it.** The readers listed at the top of the output, by name, email and what they read. Those people can decrypt the episodes, summaries, scan windows and inventory shown above. Nobody else can today, including other teammates with access to the vault.
  - **Readers can be added later without asking.** The vault's owners can add a reader, and a new reader can open everything already published. The user is told here, and the output says where else for this machine: at the start of their next coding-agent session when a session-start hook is installed, otherwise at their next publish or run of an agentscan mode.
  - **Anything under "Since you last looked".** Read every line of it to the user: a reader added or removed, a key rotated and by whom. `share show` prints these once.
  - **What everyone with vault access can still see.** That the user published, when, which months, and roughly how much (file names and sizes). Not the content.
  - **What never leaves the machine.** Sessions, prompt text, file paths, and the sensitive episodes, which appear only as a count. A session that was sensitive throughout is also left out of the per-tool scan windows, so a reader cannot tell which tool it was in.
  - **Why project and ticket names are in or out.** The output names the switch that is off.
  - If the output says the files will be stored unencrypted (a folder vault with no readers), say that anyone who can open the folder can read them.
  - That a publish is history. Removing a reader later replaces the keys for what comes after; it does not take back what they could already open.
- If `pin` is `blocked` or `unconfirmed`, or the output says the keys are not the ones the user confirmed, go to "When a key change needs the user".

## 5. Ask, then publish

- Ask for an explicit yes to publish what was shown to the readers named. A vague answer, silence, or a yes given earlier in the conversation to something else is not a yes. If the user wants something changed, go back to the analysis, rebuild, validate and show again.
- On a yes, run `share publish --yes --json`. `--yes` records that the user agreed; never pass it otherwise. The vault's audit log records the publish with `consent: interactive` (an automatic one says `standing`).
- Report from the JSON: `files_written`, `files_removed`, `periods`, the `readers` who can open the files, `reader_changes` (read each one to the user: a reader added or removed, a key rotated), and whether `reencrypted_all` is true (a key the files are encrypted to changed since the last publish, so every file was encrypted again to the current keys). `"committed": false` means the vault already held everything and nothing changed.
- Exit 2 means nothing was written. Read the message: it is either a key change that needs the user (next section) or the privacy gate (step 3).
- Exit 1 with "no reader in the vault covers you" or "nobody in readers.json holds it" means there is nobody to encrypt to. A vault owner has to add a reader (`readers` mode). Exit 1 naming `readers migrate` means the vault is in the earlier format and a reader has to convert it. Do not look for another way to write the files.

## When a key change needs the user

Adding a reader never stops a publish. `share publish` stops with exit 2 only when the keys the files would be encrypted to changed and either the vault's policy is `confirm`, or the new key is not signed by the previous one, or this machine cannot check the signature (no `ssh-keygen`), or a key changed without a new generation, or a lost key was replaced with `readers recover`, or the user has never confirmed this vault. The message lists each change and who holds the current keys. Nothing has been written.

- Run `readers list --json` and read `pin_changes` to the user in full: which scope, from which generation to which, who made the change and when, who holds the new key, and whether it is signed by the previous key (`signature`).
- A change that begins "NOT SIGNED BY THE PREVIOUS KEY" or "A FORK IN THE KEY HISTORY" was not made by someone who held the old key, or cannot be told apart from one that was not. Say so plainly. The user should not confirm until the vault's owner has told them, outside the vault, that it was meant. The `readers` mode ("Review a change that needs a confirmation") has what each case means.
- A change that begins "NOT CHECKED" means this machine has no usable `ssh-keygen`. Installing OpenSSH 8.1 or newer and publishing again is the fix; confirming without checking is not.
- Explain what it means: after confirming, every file the user has published, including earlier months, is encrypted again to the new keys at the next publish. A removed reader keeps whatever they could already open.
- A change that says a key "WAS REPLACED WITHOUT THE OLD KEY" comes from `readers recover`. Anyone with push access can run that, so the user should hear from the vault's owner, outside the tool, that the key was lost and who recovered it, before confirming. Until they publish again, readers cannot open what they published before.
- The user decides. Run `readers confirm --json` only on their clear say-so, then run `share show` again and ask for the publish yes again, because the audience changed.
- If the user does not recognize the change, do not confirm and do not publish. Suggest they ask the vault owner; the vault's audit log and git history name who made it.

## Do not

- Do not publish on your own initiative, as a follow-up to another task, or because an earlier publish was approved. In this mode each publish needs its own yes after its own `share show`. Automatic sharing is the user's own switch (`auto enable --share on`, in the `setup` or `auto` mode); it does not make `share publish --yes` yours to run.
- Do not run `share publish --yes` to see what happens. There is no dry run other than `share show`.
- Do not run `readers confirm` to make a block go away.
- Do not touch the vault folder, its git clone, or `local/shared/` directly. The CLI validates, encrypts, writes the audit line and commits.
- Do not copy `share show` output anywhere except the conversation with the user: not into a file, a commit, an issue or a report for others.
- Do not compare the user's numbers with anyone else's. Describe, do not grade.
