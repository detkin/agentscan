# Writing objectives and summaries

Worked examples for the `objective` and `summary` fields the analyze mode writes. Every prompt below is invented.

## The test

Read the line as the person's manager, then as a stranger who found the vault. It should tell the first what kind of work was done and tell the second nothing they could act on. A line fails when it quotes the prompt, names a person or customer, holds a path, URL or hostname, or passes judgment.

## Objectives

| The session, in short | Poor objective | Why | Better |
| --- | --- | --- | --- |
| Adds a CSV download to an invoice report, with tests and a pull request | "Let's add CSV export to the invoice report" | Quotes the prompt | "Build a CSV export for a billing report" |
| Chases a timeout in a deploy script, reads logs, changes a probe setting | "Fix deploy/k8s/probe.yaml" | A file path | "Fix a readiness setting behind deploy timeouts" |
| Rewrites a function a colleague asked about | "Refactor totals for Sam" | Names a person | "Refactor billing totals into a pure function" |
| Prepares a fix for a customer escalation | "Hotfix for Acme outage" | Names a customer | "Fix a production fault reported by a customer" |
| Twenty prompts of "try again" on a failing test | "Flailing on a flaky test" | Judges | "Stabilize an intermittent test" |
| Mixed small tasks in one repository | "Various" | Says nothing | "Small fixes in a billing service" |
| Compares two home loan offers | "Compare mortgage refinance offers" | Personal detail; it is sensitive anyway | "Personal finance question" (and `sensitive`) |

Shape: a verb, then the kind of thing. "Build", "Fix", "Investigate", "Refactor", "Write", "Review", "Set up", "Migrate", "Draft". About ten words at most.

## Summaries

One or two sentences, past tense: what was worked on and what the agent did.

| Poor summary | Why | Better |
| --- | --- | --- |
| "User asked to add CSV export, then said tests fail on the empty case." | Retells the prompts | "Wrote a short spec, built the export with tests and opened a pull request." |
| "Edited app/report.py and app/csv.py and ran pytest." | Paths, and a tool log is not a summary | "Added an export path to a reporting module and covered the empty case with a test." |
| "Great session, shipped quickly." | Grades | "Built and shipped a small feature in one sitting." |
| "Talked to the datadog MCP and asked Priya's team about it." | Names a person | "Read logs and metrics through a monitoring integration, then corrected a deploy setting." |
| "Did stuff." | Says nothing | "Answered questions about an unfamiliar module; no files were changed." |

Naming a public tool or a kind of system ("a monitoring integration", "the issue tracker", "a Kubernetes manifest") is fine. Naming an internal service, a repository or a codename is not.

## Sessions with thin detail

When a source logged prompts but no tool calls, say what the conversation was about and stop there: "Asked for an explanation of existing code." Do not guess at edits you cannot see.

## Segmenting, by example

| Session | Episodes |
| --- | --- |
| 12 prompts: plan a feature, build it, fix failing tests, open a pull request | One. The phases share an objective. |
| 9 prompts on a bug, a `clear` marker, 3 prompts writing the ticket update for the same bug | One or two. Two if the write-up reads as its own task; the ticket id goes on the episode that mentions it. |
| 6 prompts on a feature, a 5-hour gap, 8 prompts on an unrelated script | Two. The gap comes with a change of objective. |
| 40 prompts on one migration with a lunch gap in the middle | One. A gap alone is not a boundary. |
| 5 prompts of work, 1 prompt asking about a medical bill, 4 more prompts of work | Three: `ok`, `sensitive`, `ok`. The same objective may appear twice. |
| A 95-prompt session in three windows, all tuning one benchmark | One, unless the sweep clearly moves through distinct goals. |
