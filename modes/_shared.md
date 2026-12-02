# Shared rules for every mode

Read this before any other mode file.

## Privacy

- Raw sessions and prompt text stay in the local data root. Never copy them into a vault, a report meant for others, or a commit.
- Before anything is published, run `python3 scripts/agentscan.py validate` (the privacy gate, `scripts/validate.py`), show the user the plaintext and the names of the readers who will be able to open it, and wait for a yes.
- A sensitive episode (personal matters, health, money, job search, anything the user would not say to their manager) is never published. When unsure, mark it sensitive.
- If the vault's readers list differs from the one the user last confirmed, stop and show the difference.

## How to describe people

- Describe, do not grade. The goal is to find what works and spread it.
- No rankings, no "behind", no comparisons of one named person against another.
- Every number comes from script output. If the data is thin, say so.

## How to read sessions

- What the agent did outranks what the prompt said. A prompt followed by twenty code edits is coding, whatever the wording.
- Sources record different amounts of detail. A source with prompts but few tool calls may simply not log them; say so in the output.

## Division of labor

- Scripts count, redact, validate, encrypt and move files.
- Modes segment, summarize, classify and recommend.
- Never compute a total by reading files yourself when a script can produce it.
