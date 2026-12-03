# Admin guide

For the person who owns an agentscan vault for a team or a company: how to create it, decide who can read what, add and remove readers, and protect it.

Every command below is written as `python3 scripts/agentscan.py ...`, which is how it runs inside the app directory (`~/.local/share/agentscan/app`) or a clone. If you used [the installer](install.md), `agentscan ...` is the same command from any folder. Readers and owners also need git, [age](https://github.com/FiloSottile/age) and OpenSSH's `ssh-keygen` (8.1 or newer); the installer reports which of them are missing and installs none of them. Each command also has a guided form in your coding agent: `/agentscan setup` and `/agentscan readers` walk through the same steps and explain each one before running it.

The output shown on this page comes from a run against a local test repository with made-up people. See [How far this has been tested](#how-far-this-has-been-tested) before you rely on any of it.

**On this page**

- [The model in five sentences](#the-model-in-five-sentences)
- [Create the vault](#create-the-vault)
- [Decide who can read what](#decide-who-can-read-what)
- [Add a reader or a manager](#add-a-reader-or-a-manager)
- [Give teams a key ahead of time](#give-teams-a-key-ahead-of-time)
- [Remove a reader](#remove-a-reader)
- [Rotate a key by hand](#rotate-a-key-by-hand)
- [Recover a scope whose key is lost](#recover-a-scope-whose-key-is-lost)
- [Choose the approval policy](#choose-the-approval-policy)
- [Protect the vault on GitHub](#protect-the-vault-on-github)
- [See the state of the vault](#see-the-state-of-the-vault)
- [Read a "readers changed" notice](#read-a-readers-changed-notice)
- [Vault policies: project names and work types](#vault-policies-project-names-and-work-types)
- [The audit log](#the-audit-log)
- [Remove a person from the vault](#remove-a-person-from-the-vault)
- [Offboarding checklist](#offboarding-checklist)
- [Who can do what](#who-can-do-what)
- [Troubleshooting](#troubleshooting)
- [How far this has been tested](#how-far-this-has-been-tested)

## The model in five sentences

Each person's files are encrypted to **scope keys**: one key for `all` and one per team. A **reader** is someone who holds a scope key. The vault stores a copy of that key locked to each reader's own personal key. Only someone who already holds a scope key can hand it to someone else, so nobody can make themselves a reader. Push access to the repository makes nobody a reader, of what is already published or of what comes later: a new key counts only when the key before it signed it, and [Choose the approval policy](#choose-the-approval-policy) says what that leaves open.

Three words used throughout:

| Word | Means |
| --- | --- |
| Scope | `all` (every person, plus reports, facts and trends) or a team name (the people on that team) |
| Generation | A scope's key is numbered. Generation 1 is the first key, and each rotation makes the next number |
| Holder | A reader who has a copy of a scope's key. A reader of `all` holds every team key as well |

## Create the vault

You need git, [age](https://github.com/FiloSottile/age) and OpenSSH's `ssh-keygen`, version 8.1 or newer, installed. agentscan uses `ssh-keygen` to sign each new key with the one it replaces and to check those signatures; current macOS, Windows and Linux distributions ship a new enough one. Everyone who publishes needs it too, from the first time a key changes. `python3 scripts/agentscan.py doctor` tells you if any of the three is missing or too old.

**1. Create an empty private repository** that everyone on the team can push to. Each person publishes by pushing to their own folder, so they all need write access. agentscan never creates the repository or changes its settings for you.

**2. Set your identity and generate your reader key.**

```bash
python3 scripts/agentscan.py config set --email you@example.com --name "Your Name" --role manager
python3 scripts/agentscan.py readers keygen
```

`readers keygen` prints your public key, which starts with `age1`. The private half stays in `~/.agentscan/keys/reader.key`. Back that file up somewhere private. If you lose it, nothing in the vault can recover what it opened.

**3. Initialize the vault.**

```bash
python3 scripts/agentscan.py vault init --type git --url git@github.com:your-org/agentscan-vault.git --org "Your Org"
```

You will see:

```text
Created vault for Your Org at git@github.com:your-org/agentscan-vault.git
No readers yet. The first one creates the vault's `all` key: agentscan.py readers add --name N --email E --key age1... --scope all
If that first reader is not you, only they can add further readers: a key can only be passed on by someone who holds it.
Protect readers.json and keys/ in the vault repository: ...
No session-start hook is installed, so you see a change of readers at your next `share show`, publish, or run of any agentscan mode. ...
```

This writes the manifest (`agentscan.json`), an empty `readers.json`, a `.github/CODEOWNERS` file with protection steps as comments, and a `.gitattributes` line for the audit log. No key exists yet.

agentscan pushes to a branch called `main`. If the repository was created with another default branch, such as `master`, the output has one more line that starts `The repository's default branch (its HEAD) names`. It gives the command to run on a server you manage, or tells you to set the default branch to `main` in the hosting service's settings. agentscan does not change that setting for you. Until it is fixed, a plain `git clone` of the vault checks out nothing. `vault join` works either way.

**4. Add yourself as the first reader.** This creates the `all` key.

```bash
python3 scripts/agentscan.py readers add --name "Your Name" --email you@example.com --key age1yourpublickey --scope all
```

```text
readers.add: you@example.com
Scope `all` did not have a key; one was created (generation 1). People are told, and encrypt to it from their next publish.
Scope `all` is new and its key is wrapped to your reader key (you@example.com): you hold it and can add further readers to it.
Nobody else on the roster encrypts to `all`, so nobody is told or blocked.
Readers (1):
  Your Name <you@example.com> scopes=all key=age1...
Scope keys (1):
  all: generation 1, held by you@example.com
  Warning: scope `all` has exactly one holder (you@example.com): add a second reader so a lost key does not lock the vault (agentscan.py readers add --scope all)
```

The third line says who holds the new key. When you add yourself it says you hold it. If you run the command for someone else's key, it says the key "is wrapped to" that person "only: you do not hold it", and then only they can add the second reader. If the first reader should be someone else, it is simpler to have them run steps 2 to 4.

**5. Add a second reader of `all` soon.** A vault with one reader of `all` depends on one key file on one laptop. `readers list`, `vault status` and `doctor` keep printing the warning above until a scope has a second holder. See [Add a reader or a manager](#add-a-reader-or-a-manager), and [Recover a scope whose key is lost](#recover-a-scope-whose-key-is-lost) for what losing the only key costs.

**6. Do the three follow-ups** while the vault is still empty:

- [Give teams a key ahead of time](#give-teams-a-key-ahead-of-time), if team leads will read later.
- [Choose the approval policy](#choose-the-approval-policy).
- [Protect the vault on GitHub](#protect-the-vault-on-github).

Then send the repository URL to the team. [The team guide](team-guide.md) is the page for them.

## Decide who can read what

There are two kinds of scope, and a reader can hold several.

| Scope | Opens | Typical holder |
| --- | --- | --- |
| `all` | Every person's episodes, summaries, scan windows and inventory, plus all reports, facts and trends. Every team key too | The vault's owners, a head of engineering |
| A team, such as `platform` | The same four kinds of file, for people who listed that team in their own profile. Reports they wrote themselves. No facts or trends written by others | A team lead |

How to choose:

- **Keep `all` small, and keep it at two or more.** Holders of `all` can read everyone and are the only people who can create a team key. Two holders means one lost laptop does not strand the vault.
- **Use team scopes for leads who should see their own team only.** A team reader cannot grant `all`, cannot create keys for other teams, and cannot open another team's people.
- **Team names come from each person's profile.** A person's files are encrypted to the key of each team they named with `config set --team`. Names are stored in one spelling wherever they appear: lowercase, with a hyphen for each run of spaces. `Platform` and `platform` are the same team, and `Data Platform` is `data-platform`. A command that stores a name differently from how it was typed says so. Letters a to z, digits, `-` and `_` are allowed, and `all` cannot be a team name. A real misspelling is still a different team: someone who typed `platfrom` is not covered by the key for `platform`. `doctor` warns about names that are one or two characters apart, and `vault join` tells the person at once.
- **A reader is not a role in the repository.** Being a reader comes from holding a key. Repository permissions decide who can push, and that is a separate question covered below.

What every reader can never see: raw sessions, prompt text, file paths, and episodes a person's analysis marked sensitive. Those stay on each person's laptop. [Privacy](privacy.md) has the full list.

## Add a reader or a manager

**Who can run it.** Someone who already holds the scope being given: a reader of `all` can give `all` or any team, and a reader of a team can give that team.

**What you need from the new reader.** Their public key. They run this on their own machine and send you the line it prints:

```bash
python3 scripts/agentscan.py readers keygen
```

**The command.**

```bash
python3 scripts/agentscan.py readers add --name "Mia Wu" --email mia@example.com --key age1miaspublickey --scope all
```

For a team lead, name the team or teams:

```bash
python3 scripts/agentscan.py readers add --name "Tom Reyes" --email tom@example.com --key age1tomspublickey --scope platform
```

**What you will see.**

```text
readers.add: mia@example.com
mia@example.com can open everything encrypted to `all` now, including what is already in the vault. Nobody has to confirm or publish again, and nothing was re-encrypted.
Readers (2):
  Mia Wu <mia@example.com> scopes=all key=age1...
  Your Name <you@example.com> scopes=all key=age1...
Scope keys (1):
  all: generation 1, held by mia@example.com, you@example.com
```

**What happens.** Your tool unwraps the scope key with your reader key, wraps a copy to the new reader, and pushes one commit. No key changes, so no file is re-encrypted and nobody's publishing is interrupted. This holds under both approval policies.

**It is immediate.** The new reader runs `sync` and can open everything ever published to that scope, including old months and old reports. Say this to the team before you start: adding a reader gives access to history.

**What each engineer sees.** They are told once. At the start of their next coding-agent session they get one line, and the top of their next `share show` carries the same news:

```text
Who can read it
  Mia Wu <mia@example.com>, who reads everyone in the vault
  Your Name <you@example.com>, who reads everyone in the vault
  ...
  Since you last looked:
    Mia Wu <mia@example.com> was added as a reader (all) and can open what you publish, including what is already in the vault
```

How the line reaches them depends on what they installed during setup:

| The person has | They hear about it |
| --- | --- |
| A session-start hook: automatic mode, or the "off, but tell me" choice (`auto enable --notices-only`) | At the start of their next coding-agent session. The hook looks at the vault at most once an hour, so the line can be up to an hour behind the change |
| No hook at all | At their next `share show`, publish, or run of any agentscan mode in their coding agent, whichever comes first |

Cursor and Antigravity have no documented way for a hook to show a line, so someone who uses only those is in the second row. `readers list` and `vault status` show the current readers at any time.

**The two cases that are not immediate.** The command says so when either applies.

- The scope is a team that had no key before. The command creates one, and files published earlier were not encrypted to it. That first team reader sees each person from the person's next publish, which re-encrypts their whole history. The next section avoids this.
- The scope had a key that was retired, and this command creates the next generation. The output says `What people published before is NOT readable with the new key`. Each person becomes readable at their own next publish. See [Remove a reader](#remove-a-reader).

**If the command refuses.**

| Message | Meaning |
| --- | --- |
| `only a current reader of ... can grant it` | You do not hold that scope. The message ends with who to ask: `someone who reads all`, or for a team `someone who reads platform, or a reader of all` |
| `scope ... has no key yet, and only a current reader of all can create one` | A team's first key needs a reader of `all` |
| `team name ... has characters other than letters, digits, - and _` | Pick a name made of those. Spaces are fine: they become hyphens |
| `already a reader with a different key` | The reader made a new key. Remove them (which rotates), then add them again |
| A git message about a protected path | Your push ruleset does not let you change `readers.json` or `keys/`. Ask an owner on the bypass list |

## Give teams a key ahead of time

Run this once the `all` key exists, with the names of the teams that will get a lead later:

```bash
python3 scripts/agentscan.py readers add-scope --scope platform,web
```

```text
readers.add_scope: platform,web
Scope `platform` now has a key (generation 1), held by every reader of `all`. People on that team encrypt to it from their next publish.
Scope `web` now has a key (generation 1), held by every reader of `all`. ...
A team reader added later opens everything published to the scope since, at once.
1 person on the roster will be told and keep publishing (policy `notify`); nobody is blocked.
```

Only a reader of `all` can run it. From then on, each person on those teams encrypts to the team key as well as to `all`. A team lead added a year later can read back to the first publish after this command. Do it on day one and "immediate" holds for team leads too.

People on those teams see the new key as a change ("your files are now also encrypted to scope `platform`"). The last line of the output counts them. Under the `confirm` policy their next publish waits for them to confirm it, so the command stops first and names them:

```text
agentscan: 1 person on the roster will be blocked: under this vault's `confirm` policy the next publish of each waits until they have read the change and run `readers confirm`. Nothing was changed. Tell them first, then run this again with --yes.
They are: ann.lee@example.com
```

Run it again with `--yes` once they know. If you plan to use `confirm`, create the team keys before people join and nobody is on the list.

A team name on the roster with no key, while other teams have one, shows up as a `team-names` warning in that person's `doctor`: they are readable only through `all`.

## Remove a reader

```bash
python3 scripts/agentscan.py readers remove --email mia@example.com
```

You must hold every key the reader held. Removing a reader of `all` therefore needs another reader of `all`. Under the `confirm` policy the command first says how many people it will block and needs `--yes`, as in the section above.

**What you will see.**

```text
readers.remove: mia@example.com
mia@example.com was removed.
Rotated `all`: generation 1 -> 2, signed with the key of generation 1: people's tools check that signature before they encrypt to the new key.
Rotated `platform`: generation 1 -> 2, signed with the key of generation 1: people's tools check that signature before they encrypt to the new key.
Rotated `web`: generation 1 -> 2, signed with the key of generation 1: people's tools check that signature before they encrypt to the new key.
Each person's next publish re-encrypts their files to the new keys. What was published before stays encrypted to the old ones: remaining readers still open it, and so can a removed reader who kept a copy of the vault and their key.
3 people on the roster will be told and keep publishing (policy `notify`); nobody is blocked.
```

**What happens.** The reader's entry and their copies of the keys are deleted, and every key they held gets a new generation, wrapped to the readers who remain. A reader of `all` held every team key, so those rotate too. Each new key is signed with the key it replaces, which you hold and someone with only push access does not.

**What remaining readers see.** Nothing changes for them. They hold both generations, so old and new files open after their next `sync`.

**What engineers see.** Their tool notices the new generation at their next session start or their next publish, whichever comes first. It first checks that the new key is signed by the one it had pinned. Under `notify` it then accepts the new key, tells them who rotated, when, who holds the new key and that it was signed by the previous key, and re-encrypts all of their files at their next publish. Under `confirm` their next publish stops until they have read the change and run `readers confirm`. Until a person publishes again, their files in the vault stay encrypted to the old generation.

**Remove their push access in the same hour.** The reader you removed held the old key, and the old key is what signs the next one. If they kept their key file and can still push to the repository, they can sign a competing new key and push it in place of yours. Anyone whose tool has already seen your rotation is stopped by the conflict ("a fork in the key's history"). Anyone whose tool has not yet looked would take theirs. Taking away repository access closes that; so does a push ruleset on `keys/`, or the `confirm` policy.

**The honest limit.** Removal protects what is published after the rotation. A removed reader who kept a copy of the repository and their key file can still read everything they could read before. Nothing can take that back, because they already hold both the ciphertext and a key that opens it. Decide who becomes a reader with that in mind.

**The last reader of `all` cannot be removed by accident.** Removing the only holder would retire the key, so the command refuses:

```text
agentscan: rae.kim@example.com is the last reader of `all`. Removing them retires the key: people stop encrypting to it, nobody is left who can open what is already published to it, and a reader added later cannot open it either. Once a new key exists, each person's next publish re-encrypts their files to it, and only then are they readable again.
Add the successor first (agentscan.py readers add --scope all), then remove this reader. To retire the scope anyway, run this again with --retire-scope.
```

The same holds for the last reader of a team scope in a vault that has no `all` key. Add the new owner first, check with `readers list` that they hold `all`, then remove the old one.

`--retire-scope` goes ahead anyway:

```bash
python3 scripts/agentscan.py readers remove --email rae.kim@example.com --retire-scope
```

The scope then has no key. People stop encrypting to it, and anyone covered only by it cannot publish until a reader exists again. The next `readers add --scope all` creates the next generation and says plainly what it does not open:

```text
Scope `all` had no current key (generation 1 was retired), so a new one was created (generation 2). What people published before is NOT readable with the new key. People's tools treat this as a rotation: each person's next publish re-encrypts all of their files to the new key, and only from then on can mia.wu@example.com open them.
```

Nobody held the retired key, so nothing could sign the new one, and the command says so:

```text
Nothing could sign the new key of `all`: nobody held the retired one, and there is no `all` key to vouch for it. Everyone whose tool had accepted the old key is stopped, under both policies, until they run `readers confirm`. Tell them it was you, so they know to confirm.
```

Each person is told that the scope "has a key again", that it is NOT SIGNED BY THE PREVIOUS KEY, and that their earlier files are not readable with it until their next publish. They publish again after `readers confirm`. This is one more reason to add the successor first: a key handed over by rotation is signed, and nobody is stopped.

**`--no-rotate`.** Skips the rotation:

```bash
python3 scripts/agentscan.py readers remove --email mia@example.com --no-rotate
```

Use it only for a reader who leaves on good terms, when you accept what the command itself says: their copies are deleted from the vault, but if they kept their key file and a copy of a wrapped key, and can still fetch the repository, they can read what is published from now on too. It saves everyone a full re-encryption and gives up the protection that rotation exists for.

## Rotate a key by hand

```bash
python3 scripts/agentscan.py readers rotate --scope platform
```

Use this when a reader's laptop or key file may have been exposed and the reader is staying. It gives one scope a new generation, wrapped to the same holders and signed with the key it replaces. `--scope all` also rotates every team key. You must hold the scope. Under the `confirm` policy it says how many people it will block and needs `--yes`.

What follows is the same as after a removal: each person's tool checks the signature, each person's next publish re-encrypts to the new key, they are told or asked according to the policy, and whoever had the old key can still open what was published under it.

**A vault made before key changes were signed.** Its keys have no signing key, so they cannot sign their successors. `doctor` says so for each person (`readers-pin` warns that a key "was made before key changes were signed"). Run `readers rotate --scope all` once, which also rotates the team keys. The output says "Signatures start now", people's tools take that one unsigned step under the vault's policy and say the same in their notice, and every later change has to be signed. Until you have done this, such a vault is where every vault was before: under `notify`, someone who can push to `keys/` could add a key of their own and people's tools would take it. Tell the team before you rotate, so the one unsigned notice they see is the one they expect.

## Recover a scope whose key is lost

This is for one situation: nobody can open a scope's current key any more. The usual case is a vault whose only reader of `all` lost their laptop and had no backup of `keys/reader.key`. If any holder still has their key file, do not use this. They can add a reader or rotate.

```bash
python3 scripts/agentscan.py readers recover --scope all --accept-lost-history
```

Run without `--accept-lost-history`, the command changes nothing and prints what you are agreeing to.

**Who can run it.** Anyone who can push to the repository and has a reader key on their machine (`readers keygen`). It needs no scope key, because there is none to be had. For the same reason the new key carries no signature: the key that would sign it is the one that is lost. That is its risk, and the reason for everything below. To make someone else the holder, add `--name`, `--email` and `--key` with their public key.

**What it does.** It marks the current generation as lost, starts the next generation, and wraps the new key to the one holder. Recovering `all` also starts a new generation for every team key that only readers of `all` held, because that key is lost with it. A team key that has a reader of its own is left alone: that reader still opens it, and the output gives the command that brings it back under `all`. Readers who were listed for a recovered scope are taken off it, because they hold no copy of the new key. Add them again with `readers add` once they have a reader key.

```text
readers.recover: all
RECOVERED `all`: generation 1 was declared lost. Generation 2 was started without it and is held by mia.wu@example.com.
The lost generation was listed as held by: rae.kim@example.com.
rae.kim@example.com is no longer listed for `all` (they hold no copy of the new key) and was taken off the readers list. Add them again with `agentscan.py readers add` once they have a reader key.
What is NOT recovered: everything encrypted to the lost generation is unreadable to every reader, mia.wu@example.com included. A person's files become readable again after that person's next publish, which re-encrypts them from the plaintext on their own machine. Reports, facts and trends that were encrypted to the lost key are not republished by anyone.
Every person is stopped until they run `readers confirm`, under both policies, and sees who ran this and when. Tell the team it was you, so they know to confirm.
Add a second reader now, so a lost key does not lock the vault again: agentscan.py readers add --scope all
3 people on the roster will be blocked, under both policies: the next publish of each waits until they have read the change and run `readers confirm`.
```

**What is lost and what comes back.**

| Data | After the recovery |
| --- | --- |
| A person's episodes, summaries, scan windows and inventory | Unreadable to every reader until that person confirms and publishes again. Their next publish re-encrypts all of their files from the plaintext on their own machine, and they are readable again from then on |
| The files of someone who never publishes again | Stay unreadable |
| Reports, facts and trends stored by readers | Gone, unless the reader who wrote them still has them and stores them again |

**What every person sees.** Their tool refuses to encrypt to the new key until they have confirmed it, under `notify` as well as `confirm`. A new key that did not come from the old key's holders is exactly what someone with push access and bad intent would produce, so it is never accepted on a person's behalf. Their publish stops with exit 2, automatic sharing pauses, and their session-start notice reads:

```text
agentscan: the keys your files are encrypted to changed and need your confirmation: THE KEY OF SCOPE `all` WAS REPLACED WITHOUT THE OLD KEY: generation 1 was declared lost and generation 2 was started with `readers recover` by Mia Wu <mia.wu@example.com> on 2026-12-02T23:47:48Z (git author); the new key is held by Mia Wu <mia.wu@example.com>. It carries no signature of the previous key, because the previous key is the one that was lost. Anyone who can push to the vault can do this, so check with the vault's owner that it was meant before you confirm. ...
```

The notice stays until they run `readers confirm`. A later ordinary rotation does not clear it. Tell the team out of band that the recovery was you, because the notice asks them to check.

**If you see this and did not run it,** nobody should confirm. Treat it as an incident: find out who pushed the commit, and restrict who can push to `keys/`.

**Afterwards.** Add a second reader of `all` at once. `Key history` in `vault status` keeps the record: the lost generation is marked `(declared lost)` and the new one `not signed (recovered)` and `WITH readers recover, without the key before it`. A team scope that has a reader of its own is reported with the command that brings it back under `all`: a reader of that team runs `readers rotate --scope TEAM`. Until then readers of `all` do not hold that team's key, and `scope-holders` warns if the team has one reader.

## Choose the approval policy

A person's tool takes a new key only when the key before it signed it (a team's first key is signed by `all`). That check is not a setting. The vault's one setting, `readers_changes`, is for what the tool does with a key change that passed the check: a rotation, or a team getting its first key. Adding a reader changes no key and is never affected by it.

| | `notify` (the default) | `confirm` |
| --- | --- | --- |
| A signed rotation happens | Each person's tool verifies the signature, accepts the new key and keeps publishing | Each person's tool verifies the signature, and their next publish stops |
| A new key that is not signed by the previous one | Each person's next publish stops, and the notice says NOT SIGNED BY THE PREVIOUS KEY | The same |
| What the person does | Nothing. They read a notice naming who rotated, when, who holds the new key, and "verified: signed by the previous key" | Reads the change, then runs `readers confirm` |
| Automatic sharing | Carries on | Pauses, with a notice at their next session, until they confirm |
| Cost to the team | None | Every person acts after every removal or rotation |
| What it trusts | Whoever holds the current key, including a reader removed a moment ago who still has push access | Each person's own judgment of each change |

**What `notify` means for security.** Every scope key comes with a signing key that only the scope's holders can use, and every new key is signed with the old one. A person's tool checks that signature against the key it pinned. So a teammate who can push to the repository and is not a reader can still add a new generation with a key of their own, and nobody's tool will encrypt to it: it is not signed, each person's publish stops, and the notice says NOT SIGNED BY THE PREVIOUS KEY with the commit's author and time. Push access alone no longer redirects anyone's future data.

What `notify` still trusts is the people who hold the current key:

- **A current reader** can rotate, and people's tools accept it. That is how removals work.
- **A reader you have just removed** held the key that signs the next one. If they kept their key file and still have push access, they can sign a competing next key. People whose tools already took your rotation are stopped by the conflict. People whose tools have not looked yet would take theirs. Remove push access when you remove a reader.
- **The first time is on trust.** A person who joins takes the keys the vault shows at that moment, and is shown who holds them. Someone who joined before the vault had any key takes its first keys the same way.
- **A vault made before key changes were signed** has this protection for a scope only after that scope's first rotation: see [Rotate a key by hand](#rotate-a-key-by-hand).

A push ruleset on `keys/` and `readers.json` covers the second and fourth point and is still worth having. The next section is how.

**What `confirm` means for people.** Every engineer has to look at every rotation before their data flows again, signed or not. It is the right choice when the team wants a say in each change, or when you cannot rule out that a removed reader keeps push access.

Both policies stop a person until they have confirmed when a new key is not signed by the previous one, when their machine has no `ssh-keygen` to check it with, and when a key they accepted shows up changed (a key that changed without a new generation, or two keys for one generation). Both refuse a publish to a key that no listed reader holds. Both also stop every person after `readers recover`, until each has confirmed: see [Recover a scope whose key is lost](#recover-a-scope-whose-key-is-lost).

**Before you block people.** Under `confirm`, `readers add-scope`, `readers rotate` and `readers remove` first work out how many people on the roster encrypt to the keys they change. When that is more than zero they stop, name the people, and go ahead only with `--yes`. Under `notify` the same commands print the count and carry on, because what they make is signed and nobody is blocked.

**Show the policy.**

```bash
python3 scripts/agentscan.py vault policy
```

```text
Vault policy for Your Org
  share project and ticket names: off
  when a scope key is rotated or a scope gets its first key (readers_changes): notify: each person's tool checks that the new key is signed by the one before it, tells them who changed it, and they keep publishing
  a new key that is not signed by the previous one, or that was made with `readers recover`: each person's next publish waits until they run `readers confirm`, under both settings
```

**Switch it.**

```bash
python3 scripts/agentscan.py vault policy --readers-changes confirm
python3 scripts/agentscan.py vault policy --readers-changes notify
```

Each change is one commit and one line in the audit log.

**Going from `confirm` back to `notify` is not instant, on purpose.** The policy lives in `agentscan.json`, which everyone can push to because everyone writes their roster entry there. So a tool that has seen `confirm` keeps asking for confirmation until its owner runs `readers confirm`, whatever the manifest says later. Each person's `readers list` says so:

```text
That policy was `confirm` when you last agreed to it. Your tool keeps asking you until you run: agentscan.py readers confirm
```

Tell the team when you loosen the policy, so they know to confirm once.

## Protect the vault on GitHub

Read this section as advice that follows from the design. This project has not tested it against a real GitHub repository, and has not verified which GitHub plans include push rulesets. Check both in your own organization before you depend on them.

**Keep the repository private.** The content is encrypted, but the roster, the readers list, who published and when, and file sizes are in clear for anyone who can read the repository.

**Restrict who can change `readers.json` and `keys/`.** Only readers ever write to those two places. Everyone else writes their own `people/` folder, their roster entry in `agentscan.json`, and the audit log. The steps, as the `.github/CODEOWNERS` file in a new vault gives them:

1. In the repository, open Settings, then Rules, then Rulesets, and create a new push ruleset.
2. Restrict these file paths: `readers.json`, `keys/**` and `.github/CODEOWNERS`.
3. Add the vault's owners to the bypass list.

Things to know about that setup:

- **The bypass list decides who can manage readers.** A reader who is not on it can read, and cannot add or remove a reader, because their push to `keys/` is refused. Put every reader of `all` who should manage access on the list.
- **The ruleset and the key model back each other up.** The key model stops a non-reader from granting access to existing data, and the signatures stop a non-reader from replacing a key for future data. The ruleset stops them from trying, which matters because a forged key, though nobody encrypts to it, stops every person until they have asked you about it. It also stops a removed reader who still has push access from signing a competing key.
- **`agentscan.json` cannot be protected this way,** because every person who joins writes their roster entry to it. That is why the approval policy is remembered on each person's machine, and why project-name sharing needs each person's own switch as well as the vault's.

**Do not require pull requests or reviews for the whole branch.** Each person publishes by pushing a commit straight to their own folder, and automatic mode does it unattended. A blanket required-review or required-pull-request rule would block every publish.

**Where push rulesets are not available.** A CODEOWNERS rule with required code-owner review covers pull requests only, and a branch rule that forces everything through pull requests blocks publishing, as above. Without a way to restrict direct pushes by path, remove a reader's repository access in the same step as the reader, or set the policy to `confirm`.

**The author in a notice is what the commit says about itself.** Git lets a person write any name on a commit. GitHub's own record of who pushed is the authority when a change is disputed.

## See the state of the vault

Three commands, all read-only.

**`vault status`** is the overview: roster, readers, scope keys, key history, the policy, who has published and the shared work types.

```bash
python3 scripts/agentscan.py vault status
```

```text
Vault: git git@github.com:your-org/agentscan-vault.git (Your Org)
Roster (3):
  Ann Lee <ann.lee@example.com> engineer teams=platform
  Rae Kim <rae.kim@example.com> manager teams=platform
  Tom Reyes <tom.reyes@example.com> lead teams=platform
Readers (2):
  Rae Kim <rae.kim@example.com> scopes=all key=age1...
  Tom Reyes <tom.reyes@example.com> scopes=platform key=age1...
Scope keys (3):
  all: generation 2, held by rae.kim@example.com
  platform: generation 2, held by tom.reyes@example.com, every reader of `all`
  web: generation 2, held by every reader of `all`
  Warning: scope `all` has exactly one holder (rae.kim@example.com): add a second reader so a lost key does not lock the vault (agentscan.py readers add --scope all)
Key history:
  all generation 1: created 2026-12-02T23:05:54Z by rae.kim@example.com (commit by Rae Kim <rae.kim@example.com>), retired 2026-12-02T23:06:26Z
  all generation 2: created 2026-12-02T23:06:26Z by rae.kim@example.com (commit by Rae Kim <rae.kim@example.com>)
  ...
When a key changes, people are told and keep publishing (policy readers_changes: notify).
Your pinned keys: match
Published (1):
  ann-lee-example-com last 2026-12-02T23:06:17Z periods 2026-11,2026-12
Not published yet: rae-kim-example-com, tom-reyes-example-com
Shared work types: (none set; each analysis starts from the starter list)
```

How to read it:

- **Roster** is everyone who ran `vault init` or `vault join`. People add themselves. `vault remove-person` takes an entry off: see [Remove a person from the vault](#remove-a-person-from-the-vault).
- **Scope keys** shows each scope's current generation and its holders. `every reader of all` means the team key is also wrapped to the `all` key. `NOBODY` means nobody can open what is encrypted to that scope: see [Troubleshooting](#troubleshooting). A `Warning:` line under the list names each scope that depends on a single key file.
- **Key history** appears once any key has been rotated or retired. Each line gives two sources for who made a generation: `created ... by` is what the tool wrote into `keys/scopes.json`, and `commit by` is the author of the git commit that added the key. They should agree. A generation you do not recognize is a reason to stop and ask.
- **Your pinned keys** is about your own machine: whether the keys your tool agreed to encrypt to are still the current ones.
- **Not published yet** lists every roster member with nothing in the vault, readers included. A reader who only reads is expected there.

**`readers list`** shows the readers and scope keys in the same form, adds who can read your own files, and lists any change you have not been shown yet.

```bash
python3 scripts/agentscan.py readers list
```

Three warnings it can print:

- A reader who `is listed for ... and holds no key for it`: an entry typed into `readers.json` by hand, which opens nothing.
- A holder marked `(not in readers.json)`: a key file exists for someone the list does not name.
- `scope ... has exactly one holder (...): add a second reader so a lost key does not lock the vault`: the scope depends on one key file. A team scope that readers of `all` also hold does not get this warning.

Look into the first two. Fix the third by adding a reader.

**`doctor`** checks the machine and the vault's keys.

```bash
python3 scripts/agentscan.py doctor
```

```text
[ok  ] reader-key         /home/you/.agentscan/keys/reader.key mode 0o600
[ok  ] vault              git git@github.com:your-org/agentscan-vault.git
[ok  ] readers-pin        2 scope key(s) pinned; policy for changes: notify
[ok  ] scope-keys         3 scope(s), 3 rotation(s) so far; this machine's reader key opens 6 key generation(s)
[warn] scope-holders      scope `all` has exactly one holder (rae.kim@example.com): add a second reader so a lost key does not lock the vault (agentscan.py readers add --scope all)
[ok  ] team-names         team names and scope names agree
[ok  ] layers             system, local and vault layers are separate
```

The four checks to watch as an owner:

| Check | `warn` | `fail` |
| --- | --- | --- |
| `readers-pin` | A key you encrypt to changed and the policy lets it through at your next publish | A confirmation is needed before you can publish |
| `scope-keys` | A key file with no readers entry, or an entry with no key | A current generation with no holder; your own wrapped copy does not open or holds another key; a holder list that does not verify |
| `scope-holders` | A scope has exactly one holder and is not held through `all` | Never |
| `team-names` | A roster team name is one or two characters away from a scope's name, such as `platfrom` beside `platform`. On a person's own machine: their team has no key while other teams do, so they are readable only through `all` | Never |

A failing `scope-keys` on a reader's machine, when that reader changed nothing, means someone other than a reader changed the keys. Treat it as an incident: stop publishing, look at the key history and the repository's push log, and rotate once you know what happened.

## Read a "readers changed" notice

People see changes as sentences. These are the forms, with made-up names:

```text
Mia Wu <mia.wu@example.com> was added as a reader (all) and can open what you publish, including what is already in the vault
Mia Wu <mia.wu@example.com> is no longer a reader of your files
the key of scope `all` was rotated from generation 1 to 2 by Rae Kim <rae.kim@example.com> on 2026-12-02T23:06:26Z (git author); the new key is held by Rae Kim <rae.kim@example.com>; verified: signed by the previous key
your files are now also encrypted to scope `platform` (generation 1, key added by Rae Kim <rae.kim@example.com> on 2026-12-02T23:05:55Z (git author)), held by every reader of `all`; verified: signed by the `all` key
scope `web` has no key any more, so your files are no longer encrypted to it
```

"verified: signed by the previous key" means the person's tool checked the new key's signature against the key it had pinned: whoever made the new key held the old one. For a team's first key the signer is the `all` key. After several rotations the person did not see, it reads "(3 key changes, each signed by the key before it)".

For each one, check four things:

0. **That a key change says "verified".** One that does not is covered below.
1. **Who.** Is the person named after "by" someone who manages this vault? `(git author)` means the name comes from the commit, which is self-declared.
2. **Who holds the new key.** The list after "held by" should be the readers you expect. `nobody listed in readers.json` is a red flag.
3. **Whether it matches something you were told.** A removal or a rotation is normally announced by whoever did it.

The remaining forms stop publishing under both policies.

**NOT SIGNED BY THE PREVIOUS KEY.**

```text
NOT SIGNED BY THE PREVIOUS KEY: the key of scope `all` was rotated from generation 1 to 2 by Mal Lory <mal@example.com> on 2026-12-02T23:51:10Z (git author); the new key is held by Rae Kim <rae.kim@example.com>. What the check found: it carries no signature. Every key change made with agentscan by someone who holds the previous key is signed with it, so this one was made without that key: by someone who can push to the vault, or by hand. Do not confirm it until the vault's owner has told you, outside the vault, that it was meant
```

What it means: a new key is in the vault, and the key before it did not sign it. A reader using agentscan cannot produce this by rotating or removing, so one of three things happened. Someone with push access and no key added it, which is the attack this check exists for. Or someone edited `keys/scopes.json` by hand. Or it is the one ordinary case: the scope was retired and given a key again, when nobody held the old key (the sentence then says "has a key again ... after generation 1 was retired"), and whoever did it should have told the team.

`vault status`, `readers list` and `doctor` show the same thing to everyone who looks, readers or not. `Key history` lists every generation with what signed it: `signed by generation 1` for a real rotation, `NOT SIGNED by generation 1, which was there to sign it` or `CLAIMS a signature by generation 1 that DOES NOT VERIFY` for one that was pushed in, and `doctor` fails `scope-keys` for those two.

What to do as the owner: if it was you, tell people so on a channel that is not the vault, and they run `readers confirm`. If it was not, tell everyone not to confirm, treat it as an incident, find who pushed the commit in the host's push log (the name in the notice is whatever the commit claims, and the "held by" list is whatever the vault claims), remove the forged generation, and restrict pushes to `keys/`. Nothing was encrypted to the forged key by anyone who did not confirm.

What to do as a person: do not confirm because the name looks right. Ask the owner.

**NOT SIGNED BY A KEY YOUR TOOL ACCEPTED.** The same stop for a scope the person's tool was not encrypting to before, where there is no previous key on their machine. Two causes. The person has just changed their own team to one whose key was last vouched for by an `all` key older than the one their tool holds; signatures run forward only, so their tool cannot check it, and `vault join` (which shows them who reads that team) takes the key as it is. Or someone gave their team a first key that `all` did not sign, which is the forged case above for a team that had no key. The message names both and tells the person which is which: if they did not just change teams, they ask you.

**NOT CHECKED.** The person's machine has no `ssh-keygen`, or one older than OpenSSH 8.1, so their tool could not check the signature and did not accept the key. They install OpenSSH and publish again; a signed change then goes through by itself under `notify`. If they cannot install it, they ask you whether the change is yours and then run `readers confirm`.

**A FORK IN THE KEY HISTORY**, or a key that "changed without a new generation". The person's tool accepted one key for a generation and the vault now shows another, or lists the generation twice. agentscan never writes that. It is what a removed reader's competing key looks like to someone who took the real one first, and what a hand edit looks like. Nobody confirms until you have worked out which key is yours and repaired `keys/scopes.json`.

**Signatures start now.** Not a stop, and seen once per scope in a vault made before key changes were signed: "not signed, because the key before it was made before agentscan signed key changes and could not sign. Signatures start now". Expected after your first rotation of such a vault, and only then.

The next form appears only after someone ran `readers recover`:

```text
THE KEY OF SCOPE `all` WAS REPLACED WITHOUT THE OLD KEY: generation 1 was declared lost and generation 2 was started with `readers recover` by Mia Wu <mia.wu@example.com> on ... Anyone who can push to the vault can do this, so check with the vault's owner that it was meant before you confirm. ...
```

Confirm it only when the vault's owner has told you the key was lost and who recovered it. The last should never appear in normal use:

```text
the public key of scope `all` changed without a new generation (pinned generation 2, now 2): your tool accepted one key for that generation and the vault now shows another, a fork in the key's history. agentscan never does this: someone edited keys/scopes.json by hand
```

Do not confirm it. Find out who edited the file.

Where the sentences show up:

- As one line at the start of a coding-agent session, for everyone with a session-start hook, whether automatic mode is on or off. The hook looks at the vault at most once an hour.
- For people with no hook: the first time they run any agentscan mode in their coding agent, because the first step of every mode runs the same check.
- Under "Since you last looked" in `share show`, and in the output of `share publish`.
- In `readers list`, `vault status` and `auto status` until the person has seen them.

A change that needs a confirmation is repeated at every session start until the person runs `readers confirm`. Every other change is said once. A person's own `readers` commands do not come back to them as a notice.

If a person does not recognize a change, they should not confirm, and can stop automatic sharing with `auto disable` while they ask you.

## Vault policies: project names and work types

**Project and ticket names** are left out of everything shared unless two switches are both on.

| Switch | Command | Whose decision |
| --- | --- | --- |
| The vault's policy | `vault policy --share-projects on` | Yours, for everyone. Off in every new vault |
| Each person's own setting | `config set --share-projects on` | Each person, for their own records. Off by default |

```bash
python3 scripts/agentscan.py vault policy --share-projects on
```

```text
Vault policy for Your Org (changed)
  share project and ticket names: on
  ...
Your own setting (config set --share-projects): off
Project and ticket names are in what you share: no (both must be on)
```

Turning it on changes nothing for a person until they turn their own switch on too. Turning either switch off blanks the names at that person's next build and publish. Earlier versions of their files stay in the repository's history.

**Shared work-type labels** make everyone's episodes group under the same names in reports and the dashboard. Without a list, each person's analysis picks its own labels, and a reader ends up with "Infrastructure" next to "Infra and ops".

```bash
python3 scripts/agentscan.py vault work-types --set "Feature work,Bug fixing,Maintenance,Docs"
python3 scripts/agentscan.py vault work-types
```

```text
Shared work types for Your Org (changed):
  Feature work
  Bug fixing
  Maintenance
  Docs
Analysis uses exactly these labels, plus "Other" for work that fits none.
```

Up to 20 labels of up to 60 characters. `--set ""` clears the list. The list applies to analysis done after it is set. Episodes already analyzed keep their labels.

Both policies live in `agentscan.json`, which anyone with push access can edit. Each change made with the commands is written to the audit log under the name of the person who made it.

## The audit log

The vault keeps a plain, unencrypted log of who did what, one JSON line per event, in `.agentscan/audit/YYYY-MM.jsonl` (one file per month). It holds names and counts, never content.

| Event | Written when | Detail |
| --- | --- | --- |
| `vault.init`, `vault.join` | Someone creates or joins the vault | The person |
| `vault.policy` | A policy value changes | The new value of `share_projects` or `readers_changes` |
| `vault.work_types` | The shared labels change | How many labels |
| `vault.remove_person` | Someone is taken off the roster, or their folder is removed | The person, whether the roster entry went, whether the folder was deleted |
| `readers.add` | A reader is added or given more scopes | Scopes granted, scopes that got their first key |
| `readers.remove` | A reader is removed | Scopes held, whether keys were rotated, which, and which scopes were retired |
| `readers.recover` | A scope's lost key is replaced without the old one | The scopes, the generation each lost, the new holder, the readers taken off the list |
| `readers.rotate`, `readers.add_scope`, `readers.migrate` | A key is rotated, teams get keys ahead of time, an older vault is converted | The scope names |
| `share.publish` | A person publishes | File count, months, and `consent`: `interactive` for a publish the person approved, `standing` for an automatic one |
| `report.save` | A reader stores a report | People count, whether a team version was stored, whether the small-team rule was overridden |
| `memory.add`, `memory.forget`, `trend.add`, `trend.status` | A reader records or changes a fact or a trend | Kind and counts |

A line looks like this:

```text
{"actor":"rae.kim@example.com","data":{"rotate":true,"rotated":["all","platform","web"],"scopes":["all"]},"event":"readers.remove","target":"mia.wu@example.com","ts":"2026-12-02T23:06:26Z"}
```

**How to read it.** Browse the folder on GitHub, or read it in the clone agentscan keeps on your machine. `python3 scripts/agentscan.py vault status --json` gives the clone's folder as `vault.root`, and `vault status` refreshes it first.

**What it is worth.** The log is written by the tool on the machine that makes each change, and `actor` is the email that machine is configured with. Someone who edits the repository by hand writes no line, and the file itself can be edited by anyone with push access. Use it as the convenient record. When a change is disputed, the git history and GitHub's push log are the authority.

## Remove a person from the vault

```bash
python3 scripts/agentscan.py vault remove-person --email ann.lee@example.com
python3 scripts/agentscan.py vault remove-person --email ann.lee@example.com --delete-data
```

The first form takes the person's entry off the roster and leaves what they published. The second also removes their folder, `people/{person}/`, from the vault. Each is one commit and one `vault.remove_person` line in the audit log. Anyone who can push can run it.

```text
ann.lee@example.com was taken off the roster of Your Org.
Their folder people/ann-lee-example-com was removed from the vault's tree. The repository's git history still holds the encrypted files: anyone who has a key that opened them and a clone, or access to the history, can still read them.
This does not stop them from pushing: remove their access to the repository or folder too. If they run `vault join` again they are back on the roster.
```

Three things to know:

- **A current reader is refused.** The command tells you to run `readers remove` first, so the keys they held are rotated.
- **`--delete-data` removes the files from the current tree, not from history.** Readers stop seeing the person after their next `sync`. The ciphertext stays in the repository's history, and so does every reader's ability to open it from an old clone. Rewriting history is outside what agentscan does.
- **It does not revoke anything.** Remove the person's access to the repository as well. With access, they can join again.

## Offboarding checklist

When a reader leaves the company or stops being a reader:

1. **Remove them as a reader**, which rotates every key they held: `readers remove --email E`. Run it as another reader of the same scopes. Under `confirm` it needs `--yes`. If they were the last reader of `all` the command refuses: add their successor first.
2. **Take them off the roster**: `vault remove-person --email E`. Add `--delete-data` if what they published themselves should leave the vault's tree too.
3. **Remove their access to the repository** on GitHub, straight away, so they cannot fetch what is published from now on and cannot push a competing key signed with the one they held. Take them off the ruleset's bypass list.
4. **Tell the team.** People get a notice naming you as the person who rotated, ending "verified: signed by the previous key". Under `confirm`, each of them has to run `readers confirm` before their next publish.
5. **Check the result** with `readers list` and `doctor`: the reader is gone, each scope shows a new generation with the holders you expect, `scope-keys` is `ok`, and `scope-holders` does not warn that a scope is down to one holder.
6. **Know what stays readable.** Everything published before the rotation, if they kept a copy of the repository and their key. Each person's files move to the new keys only at that person's next publish, so data already in the vault from someone who never publishes again stays under the old generation.

When someone who only publishes leaves, nothing needs rotating:

1. `vault remove-person --email E`, with `--delete-data` if their published files should leave the vault's tree. The git history keeps the ciphertext either way.
2. Remove their access to the repository.

When a reader's laptop is lost and the reader stays: they generate a new key on a new machine with `readers keygen`, and another reader of the same scopes runs `readers remove` for their entry (which rotates) and then `readers add` with the new key. When there is no other reader of those scopes, see [Recover a scope whose key is lost](#recover-a-scope-whose-key-is-lost).

## Who can do what

| Who | Can | Cannot | What protects you |
| --- | --- | --- | --- |
| A teammate who can clone the repository | See the roster, the readers list, public keys, who published and when and for which months, file sizes, the audit log, and any unencrypted team report | Open anyone's episodes, summaries, scan windows or inventory | Encryption to the scope keys |
| A teammate who can push (every publisher) | Publish their own folder. Edit `agentscan.json`, the policies included. Take someone off the roster or delete a folder with `vault remove-person`, or by hand. Push to `keys/` unless a ruleset stops them: a key they add there is not signed by the previous one, so it stops every person until each has asked you and confirmed or you have removed it, and nobody's data goes to it. Run `readers recover`, which replaces a key for future data and stops every person until each has confirmed it | Read anything already published. Make themselves or anyone else a reader of existing data: a hand-typed `readers.json` entry opens nothing. Redirect anyone's future data to a key of their own, under either policy, unless that person confirms it | The key model, and the signature on every key change, which only a holder of the previous key can make. A push ruleset on `readers.json` and `keys/` as a second lock. A key that is not signed, and a recovered key, are never accepted without each person's confirmation. Notices to every person, and a failing `doctor` and `sync` for the real readers. Each person's own switch for project names. Git history and the audit log |
| A removed reader | Read what was published before the rotation, if they kept a copy of the repository and their key. With `--no-rotate`, also what is published later, for as long as they can fetch the repository. If they kept their key and can still push: sign a competing next key with the old one, which under `notify` is taken by people whose tools have not yet seen the real rotation | Read what is published after the rotation by anyone whose tool saw the real rotation first. Get a competing key past such a tool: it stops on the conflict | Rotation on removal, removing repository access at the same time, a push ruleset on `keys/`, the `confirm` policy, and care about who becomes a reader |
| A GitHub organization owner who is not a reader | Everything a teammate with push access can do, and bypass or change the ruleset | Read anything already published | The same as for push access. If you do not want to rely on the ruleset against owners, use `confirm` |
| Someone who obtains a reader's key file | Open everything that reader's scopes open, given a copy of the repository | Open other scopes | The key file's 0600 mode, which `doctor` checks. Rotate with `readers rotate` as soon as you suspect it |

Two things no setting changes. A reader sees what people chose to publish and never raw sessions or prompts. And everyone with access to the repository can see who publishes and how often, because git has no per-folder read permission.

## Troubleshooting

### A reader sees someone as unreadable

`sync` marks a person `unreadable` when at least one of their files does not open with the keys this reader holds. None of that person's records are loaded, so that every number is either complete for a person or absent. The usual reasons, most common first:

- **The reader is scoped to teams and the person is on none of them.** That is the vault working as designed.
- **The reader is the first reader of a team that had no key.** Each person on the team becomes readable at their own next publish. [Give teams a key ahead of time](#give-teams-a-key-ahead-of-time) prevents this for future teams.
- **The reader has not been added yet, or was removed.** `sync` then ends with `Your reader key holds: no scope key`.
- **The person misspelled their team.** Capitals and spaces no longer matter, but `platfrom` is not `platform`. `doctor` on your machine lists such near misses under `team-names`. The person fixes it with `config set --team` and `vault join`, and is readable from their next publish.
- **The scope got a new key after an earlier one was retired or lost.** Each person is readable again from their own next publish.
- **The keys were changed by someone who is not a reader.** If a reader of `all` suddenly cannot open people who published recently, run `doctor` and read `scope-keys`. A wrapped key that does not open, or a generation nobody holds, is an incident.

A person who is not a reader sees their own published files as unreadable too. Their copy is the plaintext on their own machine, which `share show` prints.

### A person's publish is blocked

Ask them for the exit code and the first line of the message.

| What they see | Why | What to do |
| --- | --- | --- |
| Exit 2, `the keys your files are encrypted to are not the ones you confirmed` | A key changed and the policy is `confirm`, or their tool still remembers `confirm` | They read the change with `readers list` and, if they recognize it, run `readers confirm` |
| Exit 2, `you have not confirmed who can read what you publish to this vault` | They set up against a vault that already had readers and never confirmed | The same: `readers list`, then `readers confirm` |
| Exit 2, a message beginning `NOT SIGNED BY THE PREVIOUS KEY` | A new key is in the vault that the key before it did not sign. Stops everyone under both policies | If you made it (an `all` key after a retired one): tell them so, and they run `readers confirm`. If not: nobody confirms, and see [Read a "readers changed" notice](#read-a-readers-changed-notice) |
| Exit 2, a message beginning `NOT SIGNED BY A KEY YOUR TOOL ACCEPTED` | A team key their tool has no earlier key to check against | If they have just changed their own team: `vault join`. If not: as the row above |
| Exit 2, a message beginning `NOT CHECKED` | Their machine has no `ssh-keygen`, or one older than OpenSSH 8.1, so the new key's signature could not be checked | They install OpenSSH and publish again. `doctor` shows `binary:ssh-keygen` |
| Exit 2, a message about a key that `changed without a new generation`, or `A FORK IN THE KEY HISTORY` | `keys/scopes.json` was edited by hand, or two keys were pushed for one generation | Nobody confirms. Find out who pushed it, and repair the file |
| Exit 2, `WAS REPLACED WITHOUT THE OLD KEY` | Someone ran `readers recover`. Stops everyone under both policies | If it was you or another owner: tell them so, and they run `readers confirm`. If nobody owns up: nobody confirms |
| Exit 2, with privacy gate findings | Their shareable copy contains something shaped like a secret, an email address, a file path or similar | Their side, not yours: `validate` lists the findings, and the share mode explains each rule |
| Exit 1, `no reader in the vault covers you` | The vault has no reader whose scope includes them | Add a reader of `all`, or of their team |
| Exit 1, `nobody in readers.json holds it` | A scope has a key and no listed holder | See the next section |
| Exit 1, a message naming `readers migrate` | The vault is in the format from before scope keys | A reader runs `readers migrate` once |

With automatic sharing on, a blocked publish does not fail in front of anyone. It waits, and the person gets one line at their next session start, beginning `agentscan: automatic sharing is paused`.

### A scope has no holder

`readers list` shows `held by NOBODY` for a scope, and `doctor` fails `scope-keys` with `has no holder in readers.json: nobody can open what is encrypted to it`.

- **For a team scope**, a reader of `all` adds a reader for it: `readers add ... --scope TEAM`. If the team key is wrapped to `all` (`every reader of all` in the list), readers of `all` already hold it and this is not a problem.
- **For `all`**, when the last holder removed themselves with `--retire-scope`, the key is retired and `readers list` no longer shows the scope. The next `readers add --scope all` creates a new generation and says that earlier data is not readable with it and that nothing could sign it. Each person confirms the new key (`readers confirm`) after hearing from you, and their next publish moves their files to it.

### The only reader of a scope lost their key

`readers list` still shows the scope as held by that reader, because the vault cannot tell that a key file is gone. The signs are on the reader's side: `sync` ends with `Your reader key holds: no scope key`, or there is no `keys/reader.key` to read with.

- **If another reader holds the scope,** they run `readers remove` for the lost entry, which rotates, and `readers add` with the reader's new key. Nothing is lost.
- **If nobody else holds it,** use [`readers recover`](#recover-a-scope-whose-key-is-lost). The vault keeps working and the roster stays. What was encrypted to the lost key cannot be opened by anyone. Each person's files are readable again after they confirm the new key and publish once more, which works because each person's laptop still holds the plaintext of what they shared.

Two readers of `all` and a backup of each reader key mean you never need the second route. `doctor` and `readers list` warn for as long as a scope has exactly one holder.

## How far this has been tested

The reader and key model is covered by the project's test suite, which drives these commands against local bare git repositories with synthetic people: a new reader opening history at once, non-readers failing to grant, removal and rotation, the last-reader refusal, recovery of a lost key, removing a person, team names in several spellings, both policies, and signed key changes: a real rotation verifying, a generation forged by someone with push access being blocked under `notify` with nothing readable by the forger's key, forged, copied and replayed signatures, a removed reader's competing key, a vault from before signing, and a machine without `ssh-keygen`. Those tests ran with OpenSSH 9.6; nothing older was tried, and OpenSSH 8.1 as the minimum comes from its release notes (the first version with `ssh-keygen -Y sign`), not from a run. The excerpts on this page come from such a run.

Notices at session start were tested by running the installed hook command the way a coding agent would. No hook has been observed firing inside a real coding agent: [Automatic mode](automatic-mode.md) says what was checked for each tool.

None of it has been run against a real GitHub repository. The push ruleset advice follows from how the vault is laid out and has not been tried by this project, and which GitHub plans offer push rulesets was not verified. If you set this up on a real repository, a note on what you found is one of the most useful contributions right now: see [CONTRIBUTING.md](../CONTRIBUTING.md).

Next: [Privacy](privacy.md), for what your team will ask you about what leaves their laptops.
