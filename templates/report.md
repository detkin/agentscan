# {title}

Period: {period_start} to {period_end}. Generated {date} from the vault of {org}.
Focus: {focus, or "general"}.

## What this covers and what it does not

- Included: {N} of {M} people on the roster ({names of published people, in the order given}).
- Nothing published: {names, or "nobody"}.
- Not readable with this reader's key: {names, or "nobody"}.
- Gaps: {one line per entry in coverage.gaps, in plain words, or "none"}.
- Sources seen: {sources}. Token numbers exist for: {sources with token data}.

Read every number below with these limits in mind.

## What the team worked on with AI

{Themes from work types, weekly usage and episode summaries. Three to six short paragraphs or bullets.}

## How the work is distributed

| Work type | Episodes | Sessions | Tool calls | Active minutes | People |
| --- | --- | --- | --- | --- | --- |
| {from usage.by_work_type} | | | | | |

| Source | Episodes | Sessions | Tool calls | Tokens (where logged) | People |
| --- | --- | --- | --- | --- | --- |
| {from usage.by_source} | | | | | |

{One paragraph on activities, weeks and teams. A person on two teams counts in both teams.}

## Augmentations in use

| Kind | Name | People using it | Sessions | Calls |
| --- | --- | --- | --- | --- |
| {from augmentations.items, in the order given} | | {N of people_total} | | |

{What is widely adopted, what one or two people use that others might want, what is installed but unused if known.}

## Habits that go with effective use

{For each habit worth describing: what it is, what it looks like in an episode, and "N of M people do this".
Medians come from habits.{period}.medians. Comparisons of named people belong to the page's per-person cards (sections.comparison), not here.}

## People

### {name}

- Worked on: {themes from their work types and recent episodes}
- How they work: {habits and workflows from their summary narrative, described}
- Worth sharing with others: {a practice, skill or workflow, if any}
- Could try next: {from their narrative's try_next, if any}

{Repeat for each person, in the order the inputs give. Omit this whole section from team.md.}

## Recommendations

1. {Recommendation}. Evidence: {number, period, source of the number}. Next step: {who does what, concretely}.

## Data caveats

- {Sources without token data.}
- {Sources that log few tool calls.}
- {Small counts or short windows.}
- {Episodes held back as sensitive are counted but never described: N across the team.}
