"""The roster against the scope keys: which people a key change reaches, and team names that do not
match a scope's (a team with no key of its own, or a likely misspelling)."""

import json

import readers
import scopekeys
import teams as team_names
from vault import layout

ALL = readers.ALL


# ---------------------------------------------------------------- team names against scope names

def team_notes(vault, teams, scopes_doc=None):
    """What a person should know about their teams and the vault's team keys: a team of theirs with
    no key while other teams have one (they are then readable only through `all`), and a team name
    one or two characters away from a scope's name (a likely misspelling)."""
    sdoc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    keyed = [name for name in scopekeys.names(sdoc) if name != ALL and scopekeys.current(sdoc, name)]
    notes = []
    for team in team_names.stored_list(teams):
        if team in keyed or team == ALL:
            continue
        near = [name for name in keyed if 0 < team_names.distance(team, name) <= 2]
        if near:
            notes.append("your team `%s` has no key, and the vault has a key for `%s`: if that is your team, "
                         "it is spelled differently (agentscan.py config set --team ...)" % (team, "`, `".join(near)))
        elif keyed:
            notes.append("your team `%s` has no key of its own while other teams do (%s): a reader of that team "
                         "would not see you, and you are readable only through `all`. A reader of `all` can give "
                         "it one: agentscan.py readers add-scope --scope %s"
                         % (team, ", ".join("`%s`" % name for name in keyed), team))
    return notes


def roster_team_notes(vault, scopes_doc=None):
    """Roster team names that are one or two characters away from a scope's name and are not a scope
    themselves: [{team, scope, people}]."""
    sdoc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    keyed = [name for name in scopekeys.names(sdoc) if name != ALL and scopekeys.current(sdoc, name)]
    try:
        roster = json.loads(vault.read(layout.MANIFEST).decode("utf-8")).get("roster") or []
    except (FileNotFoundError, ValueError, AttributeError):
        roster = []
    on = {}
    for entry in roster:
        for team in team_names.stored_list((entry or {}).get("teams")):
            on.setdefault(team, []).append(str((entry or {}).get("email") or ""))
    found = []
    for team in sorted(on):
        if team in keyed:
            continue
        for name in keyed:
            if 0 < team_names.distance(team, name) <= 2:
                found.append({"team": team, "scope": name, "people": sorted(on[team])})
    return found


# ---------------------------------------------------------------- who a change stops

def affected_people(vault, scopes, actor=""):
    """Emails of the roster members whose encryption keys change when these scopes get a new key:
    everyone for `all`, the people on the team for a team scope. The person making the change is
    left out: their own change does not come back to them."""
    try:
        roster = json.loads(vault.read(layout.MANIFEST).decode("utf-8")).get("roster") or []
    except (FileNotFoundError, ValueError, AttributeError):
        return []
    wanted, found = set(scopes), []
    for entry in roster:
        email = str((entry or {}).get("email") or "").strip().lower()
        if not email or email == (actor or "").strip().lower():
            continue
        if ALL in wanted or wanted & set(team_names.stored_list((entry or {}).get("teams"))):
            found.append(email)
    return sorted(set(found))
