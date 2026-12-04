# Mode: sync

For readers. Pulls the vault, unwraps the scope keys this reader holds, decrypts what they open into a local cache, and says who has published. Every other reader mode (`report`, `compare`, `ask`, `trends`) reads that cache, so run this first. Run every command from `PROJECT_ROOT` as `python3 scripts/agentscan.py ...` with `--json`, and read the JSON, not the prose.

## Run

```bash
python3 scripts/agentscan.py sync --json
```

- The cache (`cache/reader/` under the data root) is rebuilt from scratch each time. A file that was removed from the vault, or that this key can no longer open, is gone from the cache after the next sync.
- Exit code 1 with one line on stderr is a handled failure (no vault configured, the vault is unreachable, `age` is not installed). Show the line and stop.
- If `reader_key` is false, the output carries a `note`: only unencrypted files were read. Offer the `readers` mode to generate a key, and explain that someone who already reads the vault then adds them with one command, after which everything already published is readable at once.
- `scope_keys` lists the keys this reader holds (`all`, or teams, with the generation). Empty with a reader key means nobody has added this reader yet: `readers add` has to be run by someone who reads the scope.

## Present

From the command's JSON only. Do not open files in the cache or the vault to count anything.

- `counts`: how many people are `published`, `unreadable` and `missing`, and how many are `readers` who publish nothing.
- `people`, in the order given (it is alphabetical by folder name, not by any number): name, state, `periods` and `last_published`.
- `shared`: how many reports and trend files were opened, whether facts were opened, and any `reports_unreadable` or `trends_unreadable`.

Explain the states in plain words:

| State | Means |
| --- | --- |
| `published` | This key opened everything the person has in the vault. |
| `unreadable` | The person has published, but at least one of their files is not encrypted to a key this reader holds. None of their records are in the cache. A person who is not a reader sees themselves this way too: what they published is encrypted to the readers, not to them, and their own copy is `local/shared/` on their machine. |
| `missing` | The person is on the roster, is not a reader, and has nothing in the vault. |
| `reader` | The person is on the roster and in the readers list, and has nothing in the vault. They are here to read. Counted under `readers`, never under `missing`. |

A reader who also publishes is `published` like anyone else.

For an `unreadable` person, give the likely reasons and nothing more:

- This reader's scope is a list of teams and the person is on none of them. That is the vault working as designed.
- This reader is the first reader of a team that had no key before. Each person on the team becomes readable at their own next publish, which encrypts their history to the team key.
- This reader has not been added yet, or was removed. `scope_keys` is empty then.
- Something is wrong with the vault's keys. If a reader of `all` sees people as unreadable who published recently, run `doctor --json` and read `scope-keys`: a wrapped key that does not open, or a generation nobody holds, means the keys were changed by someone other than a reader. Tell the user to raise it with the vault's owner at once.
- `readers list --json` shows this reader's scopes and who holds each key.

## Tone

- `missing` is a fact about the data, not about the person. State it once ("nothing published yet") and move on. Do not suggest chasing, reminding or escalating, and do not speculate about why.
- `reader` is not a gap. Say "reader" and nothing more: no "has not published", no "nothing yet". Leave readers out of any count of who is expected to publish.
- Do not compare people by how recently or how much they published.
- Peers can see who published and when; nobody can see content without a reader key. Do not describe a reader as able to see raw sessions or prompts. Those never leave each person's machine.

## Next

Without a reader key, or for a report listed in `shared.reports_unreadable`, the unencrypted team version (if the report's author stored one) is still available: `report list --json` names it under `team_md_only` and `report show ID --json` returns it as `team_markdown`.

Offer `report` (a period report), `ask` (questions over the cache), `compare` (shared habits) or `trends`. Check the router table for which are ready.

## Do not

- Do not read, print or copy `keys/reader.key`.
- Do not copy anything from the cache into the repository, a commit, or a file outside the data root.
- Do not edit the cache by hand. It is derived; `sync` rebuilds it.
