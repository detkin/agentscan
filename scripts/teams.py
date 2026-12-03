"""Team names: one spelling everywhere they are stored or compared.

A person's files are encrypted to the key of each team they name, and a scope key is found by its
name. `Platform`, ` platform ` and `platform` therefore have to be one team. Every team name in the
config identity, the roster, a reader's scopes and keys/scopes.json goes through `normalize()`:
stripped, lowercased, inner whitespace collapsed to single hyphens.

`normalize()` is strict and is what commands use for a name a person types. `stored()` is lenient
and is what loaders use, so a file written before this rule keeps working.
"""

import re

from errors import UserError

ALL = "all"
_OK = re.compile(r"^[a-z0-9_-]+$")


def fold(name):
    """The one spelling of a name, without judging it: strip, lowercase, whitespace runs to `-`."""
    return re.sub(r"\s+", "-", str(name or "").strip().lower())


def normalize(name):
    """The stored spelling of a team name a person typed. Raises UserError for a name that cannot
    be a team: empty, `all` (the scope of everyone), or with characters outside a-z 0-9 - _."""
    found = fold(name)
    if not found:
        raise UserError("a team name cannot be empty")
    if found == ALL:
        raise UserError("`%s` cannot be a team name: `all` is the scope that covers everyone" % str(name).strip())
    if not _OK.match(found):
        raise UserError("team name `%s` has characters other than letters, digits, `-` and `_` (after "
                        "lowercasing, and with spaces turned into `-`, it reads `%s`)" % (str(name).strip(), found))
    return found


def stored(name):
    """The spelling of a name read from a file: folded, never refused. "" for nothing."""
    return fold(name)


def stored_list(names):
    """A stored list of team names in one spelling: folded, empty names dropped, sorted, unique."""
    return sorted(set(n for n in (stored(name) for name in names or []) if n))


def scope(name):
    """A stored scope name: `all` in any spelling is `all`, anything else is a folded team name."""
    return stored(name)


def renames(typed, kept):
    """[(typed, stored)] for the names whose stored spelling differs from what was typed."""
    return [(a, b) for a, b in zip(typed, kept) if str(a).strip() != b]


def rename_lines(pairs):
    return ["Team `%s` is stored as `%s`: team names are lowercase, with `-` for spaces." % pair
            for pair in pairs]


def distance(a, b, limit=2):
    """Edit distance between two names, or `limit + 1` when it is larger than `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        nxt = [i]
        for j, cb in enumerate(b, 1):
            nxt.append(min(row[j] + 1, nxt[j - 1] + 1, row[j - 1] + (ca != cb)))
        row = nxt
    return min(row[-1], limit + 1)
