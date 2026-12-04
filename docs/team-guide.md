# Team guide

A walkthrough for an engineer joining a team vault, and for a reader running a first sync, report and dashboard.

It assumes someone has already created the vault. If that someone is you, start with [the admin guide](admin.md). Every excerpt on this page comes from a run on synthetic sessions with made-up people.

## Part 1: an engineer joins and shares

You need Python 3.9 or newer, git, [age](https://github.com/FiloSottile/age), OpenSSH's `ssh-keygen` (8.1 or newer; your tool uses it to check that a replaced vault key is signed by the old one), a coding agent, and push access to the team's vault repository.

### 1. Install agentscan and join the vault

```bash
curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
```

That puts the code in your home folder, links the skill into every coding agent on the machine, and adds an `agentscan` command ([Install](install.md) has the details and the other routes). The commands on this page are written as `python3 scripts/agentscan.py ...`, which is how they run inside the app directory or a clone. With the installer, `agentscan ...` is the same command from any folder.

Open your coding agent in any project. Then `/agentscan setup`, choosing "my team already has a vault". It asks for your work email, name, role and teams. Use the team names your teammates use: they decide which team leads can read you. Capitals and spaces do not matter, because names are stored lowercase with hyphens (`Data Platform` becomes `data-platform`), but a misspelling is a different team. Underneath, setup runs:

```bash
python3 scripts/agentscan.py config set --email you@example.com --name "Your Name" --role engineer --team platform
python3 scripts/agentscan.py vault join --type git --url git@github.com:your-org/agentscan-vault.git
```

Joining shows you who can read what you publish:

```text
Joined the Example Org vault at git@github.com:your-org/agentscan-vault.git
Your files will be encrypted to: scope `all` (generation 1)
All readers:
  Rae Kim <rae.kim@example.com> scopes=all key=age1...
Readers who can open what you publish: rae.kim@example.com
Your teams: platform
A reader added later can open what you publish without asking you; you are told. When a key is rotated, your tool checks that the new key is signed by the one you see now, and tells you who changed it, and your publishing carries on. A new key that is not signed by the previous one, and a key replaced with `readers recover`, wait for your confirmation.
No session-start hook is installed, so you see a change of readers at your next `share show`, publish, or run of any agentscan mode. To be told at the start of every coding-agent session, with nothing collected or published: agentscan.py auto enable --notices-only
```

Three things to take from that screen:

- The people listed can open what you publish today. Nobody else can, including teammates with access to the repository.
- The vault's owners can add a reader later without asking you, and a new reader can open what you already published. You are told when it happens, and `share show` always lists who can read.
- If the readers are not who you expected, stop here and ask the vault's owner before sharing anything.

Under `Your teams` the screen also says when one of your teams has no key while other teams do, or when its name is a character or two away from a team that has a key. The second usually means a typo: fix it with `config set --team` and join again.

Setup also asks once whether to keep your data flowing automatically. You can say no now and decide later: [Automatic mode](automatic-mode.md). If you say no, setup offers to install one small thing anyway: a session-start hook that tells you when the people who can read your data change, and does nothing else. The last line of the join screen says whether you have it.

### 2. Collect and analyze

`/agentscan collect` reads the last 30 days of sessions from every supported tool on your machine. `/agentscan analyze` has your agent split them into episodes and mark anything personal as sensitive. Both stay on your laptop.

If you want to see your own picture first, `/agentscan me` writes a private report that is never published:

```text
# How I work with AI: November 2026

I ran 27 sessions on 19 days, about 4.7 hours of active time. Most of the tool work sits in one
long Claude Code session that tuned a benchmark; the rest is many short sessions of feature work,
refactoring and writing. Two habits stand out: edits are almost always followed by a test run in
the same prompt, and the agent is connected to the systems around the code.

| Type                        | Episodes | Tool calls | Active time |
| Feature work                | 10       | 36         | 62 min      |
| Maintenance and performance | 4        | 194        | 188 min     |
| Refactoring                 | 4        | 8          | 18 min      |
```

### 3. Read what would be shared, then publish

`/agentscan share` builds the shareable copy, runs the privacy gate, shows you the plaintext and the readers, and publishes only on your yes. The commands underneath:

```bash
python3 scripts/agentscan.py share build
python3 scripts/agentscan.py validate
python3 scripts/agentscan.py share show
python3 scripts/agentscan.py share publish --yes
```

`share show` is the screen you say yes or no to. It prints exactly what would leave the machine and who can open it:

```text
What would be shared for ann-lee-example-com

Who can read it
  Rae Kim <rae.kim@example.com>, who reads everyone in the vault
  Nobody else can open the files, including teammates with access to the vault.
  The vault's owners can add a reader without asking you. A new reader can open everything
  you have published, and you are told here and at the start of your next coding-agent session.
  Everyone with access to the vault can also see, unencrypted: that you published, when,
  which months, and the number and size of your files.

What stays on this machine
  Your sessions, prompt text and file paths. They are never written to a vault.
  1 episode held back as sensitive: nothing about it is shared except that count, and the
  scan windows below leave out sessions that were sensitive throughout.
  Project and ticket names are left out: your own setting is off and the vault's policy is off.

Totals
  29 episodes from 28 sessions over 2 months (November 2026, December 2026): 134 prompts,
  261 tool calls, 5h 03m active, 172.2k tokens.

Episodes
November 2026 (28 episodes)
  Bug fixing (3)
    Fix a compile error in a library  (Nov 12, coding, goose; 1 prompt, 3 tool calls, 4 min)
        Corrected a borrow-checking error in library code and ran the tests; one lookup went
        through a code-hosting integration.
    Stabilize an intermittent test  (Nov 27, testing, copilot-vscode; 1 prompt, 1 tool call, 4 min)
        Ran the test suite against an intermittent sign-in test; no edits were recorded.
  ...
```

(Shortened and wrapped to fit. The real screen goes on to list every episode, each month's summary, the tools scanned and the names of installed skills and MCP servers.)

If a line says more than you want a manager to read, ask your agent to reword it or to mark the episode sensitive, and look again. A publish is one commit: your files under `people/<you>/` and one line in the vault's audit log.

```text
Published 6 file(s) for ann-lee-example-com, removed 0.
  wrote people/ann-lee-example-com/episodes/2026-11.jsonl.age
  ...
Readers who can open your files:
  Rae Kim <rae.kim@example.com>, who reads everyone in the vault
```

### 4. Later

- **Next month,** run collect, analyze and share again, or turn on [automatic mode](automatic-mode.md). `share show --since-last-publish` lists only what is new.
- **When the readers change,** you get one line at the start of your next coding-agent session if you have a session-start hook (automatic mode, or the notice-only hook from setup). The hook looks at the vault at most once an hour. Without a hook you see it the next time you run `share show`, publish, or start any agentscan mode. The top of `share show` says it either way, under "Since you last looked". If you do not recognize a change, ask the vault's owner before you publish again.
- **If a publish stops** with a message about keys you have not confirmed, a key changed in a way your tool does not accept on its own: it is not signed by the previous key, your machine could not check it, or it changed without a new generation. Read the change with `readers list`, ask the vault's owner if you do not recognize it, and run `readers confirm` only once you do.
- **If the message says a key "WAS REPLACED WITHOUT THE OLD KEY",** a reader's key was lost and someone started a new one with `readers recover`. That always waits for you. Check with the vault's owner that it was meant before you confirm. After you confirm, publish once more: readers cannot open your earlier files until you do.

[Privacy](privacy.md) lists every field that is shared.

## Part 2: a reader's first sync, report and dashboard

A reader is someone who holds one of the vault's keys: `all` for everyone, or a team's key for the people on that team.

### 1. Get added

Generate your key and send the public half, the line starting `age1`, to someone who already reads the scope you need:

```bash
python3 scripts/agentscan.py readers keygen
```

The private key stays in `~/.agentscan/keys/reader.key`. Back it up somewhere private, and never paste it anywhere. That person runs one `readers add` command, and you can read at once, history included. Join the vault on your machine the same way an engineer does (`/agentscan setup`), so the tool knows where it is.

### 2. Sync

`/agentscan sync` pulls the vault and decrypts what your key opens into a cache on your machine.

```bash
python3 scripts/agentscan.py sync
```

```text
Synced Example Org (git): 1 published, 0 unreadable, 0 missing, 2 readers who do not publish
  ann-lee-example-com          published  last 2026-12-02T23:06:17Z periods 2026-11,2026-12
  rae-kim-example-com          reader     last - periods -
  tom-reyes-example-com        reader     last - periods -
Reports 0, trend files 0, facts absent
Your reader key holds: platform (generation 1)
```

| State | Means |
| --- | --- |
| `published` | Your key opened everything the person has in the vault |
| `unreadable` | The person has published, and at least one file is not encrypted to a key you hold. For a team reader, that is anyone outside your teams |
| `missing` | On the roster, not a reader, nothing in the vault yet |
| `reader` | On the roster and in the readers list, nothing in the vault. They are here to read |

`missing` is a fact about the data. It is not a reason to chase anyone. If someone is unreadable and you expected to read them, [the admin guide's troubleshooting section](admin.md#a-reader-sees-someone-as-unreadable) lists the reasons.

### 3. Write a report

`/agentscan report` asks for a month or a number of days, gathers every number with one command, and writes the report with you. It opens with what it covers and what it does not, then describes the work, its distribution, adoption of skills and MCP servers, habits, recommendations and caveats.

```bash
python3 scripts/agentscan.py report inputs --period 2026-11
```

```text
# November 2026 team report

## What this covers and what it does not
- Included: 2 of 2 people expected to publish.
- Sources seen: amp, antigravity, claude-code, codex, cursor, gemini-cli, ... Token numbers exist
  for: claude-code, codex.

## What the team worked on with AI
- Feature work is the largest stream by episode count: 17 of 47 episodes, in both people's data.
- One long performance session carries most of the tool activity.
- Writing is a regular use: runbook updates, design notes, incident summaries.
```

You read the draft and approve it before it is stored, encrypted, in the vault. The report page compares people on counted work: shares, ordered by share, with strengths and ideas to improve. Nothing invents a score or tier. `/agentscan compare`, `/agentscan ask` and `/agentscan trends` work over the same cache.

### 4. Build the dashboard

`/agentscan dashboard` builds one static HTML file to open in your own browser: coverage, totals, usage over time, breakdowns by work type and tool, skills and MCP servers in use, habits, and the episodes themselves.

```bash
python3 scripts/agentscan.py dashboard build
```

![The reader dashboard, built from synthetic data: who has published, totals, and usage by week](images/dashboard.png)

The page makes no network request. The file contains decrypted content and is as sensitive as the cache it is written into: do not commit it or send it to anyone who is not a reader. The next sync removes it, so build it again after each sync.

Next: [The admin guide](admin.md), if you own the vault or manage its readers.
