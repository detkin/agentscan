# Privacy

What agentscan keeps on your laptop, what it sends to a vault, who can read that, and what stops a mistake from getting out.

Nothing leaves your laptop until you run `share` and say yes, or until you turn on automatic sharing yourself.

## The three layers

| Where | What | Who can read it |
| --- | --- | --- |
| **Stays on your laptop** (`~/.agentscan/`, or `AGENTSCAN_HOME`) | Collected sessions with prompt text, the full analysis, your private reports, episodes marked sensitive, file paths | You |
| **Goes to the vault, encrypted** | Episodes, a monthly summary, which tools were scanned over which dates, and the names of your installed skills, commands, agents and MCP servers. The next section lists every field | The readers who hold the vault's `all` key or the key of one of your teams. `share show` lists them by name |
| **In the vault, in the clear** | The roster (names, emails, roles, teams), the readers list, the public half of each key, that you published and when and for which months, file sizes, and the audit log of who published or generated what | Everyone with access to the repository |

One exception to "encrypted": a vault that is a folder on your own disk with no readers at all, which is the setup for one person. There the files are written unencrypted, and `share show` says so.

## Exactly what is shared

Four kinds of file are published under your folder in the vault. You can read all of it before it goes: `share show` prints the plaintext.

**An episode** is one piece of work inside a session. Each shared episode carries:

| Field | Holds |
| --- | --- |
| `objective`, `summary` | A one-line objective and one or two sentences, written by your coding agent for a manager to read |
| `work_type`, `activity` | A label such as "Feature work", and one of a fixed list (coding, debugging, review, testing, planning, research, writing, data, ops, config, other) |
| `source`, `models` | The tool the session ran in, and the model names it recorded |
| `started`, `ended`, `active_minutes` | When the episode ran and for how long |
| `prompts`, `tool_calls`, `tokens`, `subagents` | Counts. The number of prompts is shared and their text is not |
| `work_mix`, `signals` | Counts by kind of action (code edits, test runs, builds, commits and so on) |
| `skills`, `mcp_servers` | The names of skills and MCP servers the episode used |
| `id`, `thread`, `ordinal`, `person` | A salted hash that stands for the session, the episode's number within it, and your folder name |
| `project`, `ticket` | Empty, unless you and the vault's owner have both turned project sharing on |

**A monthly summary** carries totals of the same counts, a breakdown by tool, work type and activity, your habits as numbers (for example the share of edits followed by a test run), the skills, MCP servers and sub-agent types you used with call counts, and a short narrative your agent wrote: recurring workflows, patterns and up to three things to try next. It also carries one line of counts for sensitive work: how many episodes were held back, in how many sessions, with how many tool calls.

**Scan windows** say which tools were read over which dates and how many sessions each had. They let a reader tell "did not use the tool" from "was not scanned".

**The inventory** lists the names of your installed skills, commands, agents and MCP servers. Their contents and configuration are not included.

What is never in any of them: prompt text, file paths, session ids, secrets, email addresses, and anything about a sensitive episode beyond the count above.

## What teammates can see

A team vault is one git repository, and git has no per-folder read permission. So every person with access to the repository holds a copy of your encrypted files.

- **Teammates who are not readers** cannot open your files. They can see that you publish, when, for which months, and roughly how much (file names and sizes).
- **Readers** can open what you published to a scope they hold: a reader of `all` reads everyone, and a reader of a team reads the people on it.
- **Nobody**, readers included, can see your raw sessions or prompts. Those are not in the vault.

## Who can become a reader

Your files are encrypted to the vault's keys, and whoever holds a key is a reader. Six things follow.

- **You do not approve each reader.** Someone who already holds a key can give it to a new reader, who can then open what you have already published, history included. That is how a company adds a manager without waiting for everyone. `share show` always lists who can read, and you are told about a new reader once. With a session-start hook installed (automatic mode, or the notice-only hook that setup offers when you say no to automatic mode) that is one line at the start of your next coding-agent session; the hook looks at the vault at most once an hour. With no hook it is at your next `share show`, publish, or run of any agentscan mode.
- **Nobody can add themselves.** Someone who does not hold a key cannot give it to anyone, themselves included.
- **A lost key can be replaced without the old one, and that always waits for you.** When the only holder of a key loses it, someone with push access can start a new key with `readers recover`. Your tool does not encrypt to that key until you have run `readers confirm`, and the notice names who did it. Readers cannot open what you published before until you publish again.
- **Removing a reader protects new records only.** Removal replaces the keys, and what you publish after it is encrypted to the new ones. What you published before stays encrypted to the old keys. A removed reader who kept a copy of the repository and their key can still read what was published before. A leaked reader key exposes what its keys open, to anyone with a copy of the repository.
- **A new key has to be signed by the old one.** Your tool remembers the keys it encrypts to. When a key is replaced, the new one must carry a signature made with the one before it, which only that key's holders can make, and your tool checks it (with OpenSSH's `ssh-keygen`). When it verifies, your tool accepts the new key and tells you who replaced it, when, who holds it, and that it was signed by the previous key, and your publishing carries on. When it does not verify, or your machine has no `ssh-keygen` to check it with, your tool does not encrypt to the new key until you have confirmed it. It stops and tells you, in capitals, that the key is NOT SIGNED BY THE PREVIOUS KEY and who put it there. So a teammate who can push to the repository and is not a reader cannot quietly point your next publish at a key of their own.
- **What that check cannot tell you.** The signature proves that someone who held the previous key made the new one. A current reader can do that, which is how removals work. So can a reader who was removed a moment ago, if they kept their key and can still push to the repository: your tool stops if it has already seen the real new key, and cannot tell the difference if it has not. The keys you were shown when you joined are taken on trust. And in a vault made before key changes were signed, a key's first replacement cannot be checked; your notice then says that signatures start now. Vault owners narrow all of this by removing push access along with a reader and by restricting who can push to the vault's `keys/` folder. [The admin guide](admin.md#what-signed-key-changes-protect) covers it.

If a notice names a reader or a key change you do not recognize, or says a key is not signed, do not confirm anything, and ask the vault's owner on a channel that is not the vault. A name in a notice comes from the commit, and anyone can write any name on a commit.

## The privacy gate

Before every publish, by hand or automatic, a validator reads every file that is about to leave. One finding stops the whole publish, and nothing is written. You can run it yourself at any time:

```bash
python3 scripts/agentscan.py validate
```

It stops a publish when a file:

- does not match its schema, or sits somewhere a shared file does not belong;
- contains an episode that is marked sensitive on your machine;
- contains a field that only exists locally, such as a session id or prompt text;
- contains something shaped like a secret: a private key block, an API key or token of a known format, a bearer token, a password assignment, or a URL with a user and password in it;
- contains an email address, your own included;
- contains an absolute file path under `/Users/`, `/home/` or a drive letter;
- names a project or a ticket while project sharing is off.

A finding shows the rule and at most the first four characters of what matched. The fix is to reword the line in your local analysis and rebuild, never to edit the shared copy or switch the rule off.

What the gate cannot do is understand a sentence. It catches patterns. It does not catch a summary that names a customer in plain words. Reading `share show` before you say yes is the check for that.

## Sensitive episodes

When your coding agent analyzes a session, it marks an episode sensitive if it touches personal matters: health, money, a job search, anything you would not say to your manager. The rule it follows is "when unsure, sensitive".

- A sensitive episode is never published. It adds to a count and nothing else.
- A session that was sensitive throughout is also taken out of the scan windows, so a reader cannot work out which tool it happened in.
- You can mark any episode sensitive yourself by asking your agent during analysis.

## Project and ticket names

Left out by default. They are shared only when two switches are both on: your own (`config set --share-projects on`) and the vault's (`vault policy --share-projects on`, the owner's decision). Turning either off blanks the names at your next publish. Earlier versions of your files stay in the repository's history.

## Automatic mode is a trade

With `auto enable --share on` you give standing consent. The gate still runs every time, a finding still stops the publish, and sensitive episodes still stay home. What you give up is the read-through: nobody looks at the plaintext before it goes. What counts as sensitive is then decided by the agent that analyzes and by the gate's patterns.

If that trade is wrong for you, choose "collect and analyze only", which keeps your local picture current and leaves each publish to you. Either way, `share show` and `auto log --publishes 5` show what was sent. [Automatic mode](automatic-mode.md) has the detail.

## Team reports

A reader's report is stored in the vault encrypted to the `all` key, so readers of `all` and the report's author can open it. A report compares people on counted work only: each person's share, ordered by share, a counted low-usage flag, and strengths and ideas to improve written from the numbers. No output invents a score or tier.

A reader may also store a team version that everyone with repository access can read, unencrypted. Two rules apply to it:

- **It may not name anyone.** The save is refused if the text contains a roster name, part of a name, an email address or a person's folder name.
- **The four-person rule.** The save is blocked when fewer than four people published data in the report's period, because counts over so few people point at individuals even without names. A reader can override this only with `--allow-small-team`, and the override is recorded in the vault's audit log.

## What is not enforced by code

- A team's choice of who becomes a reader, and what a reader, or one removed a moment ago who still has push access, does with a key they hold.
- Protection of the vault's `readers.json` and `keys/` on the git host.
- Your own confirmation. `readers confirm` accepts whatever keys the vault shows, signed or not.
- What an agent writes into an objective or summary, beyond the patterns the gate knows. This matters more under automatic sharing.

All of this has run on synthetic data only. [Status](status.md) says what that covers.

## The full contract

- [DATA_CONTRACT.md](../DATA_CONTRACT.md) is the complete boundary between the three layers, with the test that holds each rule in place.
- [SECURITY.md](../SECURITY.md) says how to report a privacy or security problem privately, and lists the known and accepted limits.

Next: [Automatic mode](automatic-mode.md), for what runs on its own once you turn it on.
