"""A person's side of the scope keys: who can read what they publish, what they agreed to, and how they are told.

A person's tool pins the scope keys it encrypts to (scope, generation, public key) in config
`pinned_scopes`. Adding a reader never changes that set, so it never stops a publish; the person is
told. The set changes when a key is rotated or a scope gets its first key. What happens then is
the vault's `policy.readers_changes`:

- `notify` (the default): the tool accepts the new keys, records a notice that names who made the
  change, when, and who holds the new key, and carries on.
- `confirm`: writes that encrypt stop until the person runs `readers confirm`.

Under both, a key that changed without a new generation is refused: agentscan never does that.
A tool that has seen `confirm` keeps asking until its owner confirms, even when the manifest later
says `notify`, because anyone who can push can edit the manifest.
"""

import json

import config as config_mod
import jsonio
import notices
import paths
import readers
import scopekeys
from errors import Blocked
from vault import layout

ALL = readers.ALL
NOTIFY, CONFIRM = "notify", "confirm"
POLICIES = (NOTIFY, CONFIRM)
MATCH, ACCEPTED, BLOCKED, UNCONFIRMED = "match", "accepted", "blocked", "unconfirmed"
ADDED, REMOVED, ROTATED, CREATED, RETIRED, REPLACED = "added", "removed", "rotated", "created", "retired", "replaced"


# ---------------------------------------------------------------- the vault's policy

def vault_policy(vault):
    """`policy.readers_changes` from the manifest; `notify` when it is not set."""
    try:
        manifest = json.loads(vault.read(layout.MANIFEST).decode("utf-8"))
        found = (manifest.get("policy") or {}).get("readers_changes")
    except (FileNotFoundError, ValueError, AttributeError):
        found = None
    return found if found in POLICIES else NOTIFY


def policy(vault, cfg):
    """(the policy this tool follows, the vault's policy, True when the vault went from confirm to
    notify and this person has not confirmed that yet)."""
    theirs = vault_policy(vault)
    downgraded = cfg.get("readers_changes") == CONFIRM and theirs == NOTIFY
    return (CONFIRM if downgraded else theirs), theirs, downgraded


# ---------------------------------------------------------------- who can read a person's files

def audience(vault, teams, readers_doc=None, scopes_doc=None):
    """What a person on these teams encrypts to, and who holds those keys.

    `readers` are the readers.json entries with a wrapped copy of a current key, each with the scopes
    it reads the person through. `unlisted_holders` are reader slugs that have a wrapped copy and no
    readers.json entry. A wrapped copy is taken at face value here: only its owner can open it."""
    rdoc = readers_doc if readers_doc is not None else readers.load(vault)
    sdoc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    enc = scopekeys.encrypt_set(sdoc, teams)
    through = {}
    for entry in enc:
        for reader_slug in scopekeys.holder_slugs(vault, entry["scope"], entry["generation"]):
            through.setdefault(reader_slug, set()).add(entry["scope"])
    listed = dict((paths.person_slug(r["email"]), r) for r in rdoc["readers"])
    views = [{"name": listed[s].get("name") or "", "email": listed[s]["email"],
              "scopes": sorted(scopes, key=lambda x: (x != ALL, x))}
             for s, scopes in through.items() if s in listed]
    return {"encrypt_set": enc, "readers": sorted(views, key=lambda v: v["email"]),
            "unlisted_holders": sorted(s for s in through if s not in listed)}


def holders_text(vault, readers_doc, scope, generation):
    """`Name <email>` of everyone with a wrapped copy of one generation, for a message."""
    listed = dict((paths.person_slug(r["email"]), r) for r in readers_doc["readers"])
    found = [readers.person(listed[s]) if s in listed else "%s (not in readers.json)" % s
             for s in scopekeys.holder_slugs(vault, scope, generation)]
    if scopekeys.wrapped_to_all(vault, scope, generation):
        found.append("every reader of `all`")
    return found


def key_origin(vault, scopes_doc, readers_doc, scope, generation, public_key):
    """Who put this key in the vault, when, and who holds it: what a notice about a new key says."""
    entry = next((e for e in scopes_doc["scopes"] if e["scope"] == scope and e["generation"] == generation), {})
    commit = vault.introduced(layout.SCOPES, public_key)
    if commit:
        by, at, source = "%s <%s>" % (commit["name"], commit["email"]), commit["date"], "git author"
    else:
        by, at, source = entry.get("created_by") or "?", entry.get("created") or "?", layout.SCOPES
    return {"by": by, "at": at, "by_source": source, "holders": holders_text(vault, readers_doc, scope, generation)}


# ---------------------------------------------------------------- the pin

def diff(pinned, enc):
    """How the keys a person encrypts to differ from the pinned ones, `all` first."""
    old = dict((e["scope"], e) for e in pinned or [])
    new = dict((e["scope"], e) for e in enc)
    changes = []
    for scope in sorted(set(old) | set(new), key=lambda s: (s != ALL, s)):
        was, now = old.get(scope), new.get(scope)
        if was is None:
            kind = CREATED
        elif now is None:
            kind = RETIRED
        elif (was["generation"], was["public_key"]) == (now["generation"], now["public_key"]):
            continue
        elif now["generation"] > was["generation"] and now["public_key"] != was["public_key"]:
            kind = ROTATED
        else:
            kind = REPLACED
        changes.append({"kind": kind, "scope": scope, "from_generation": was["generation"] if was else None,
                        "generation": now["generation"] if now else None,
                        "public_key": now["public_key"] if now else ""})
    return changes


def event_text(event):
    """One event in plain words."""
    kind = event["kind"]
    who = "%s <%s>" % (event.get("name") or "?", event.get("email") or "?")
    held = ", ".join(event.get("holders") or []) or "nobody listed in readers.json"
    origin = "%s on %s (%s)" % (event.get("by") or "?", event.get("at") or "?", event.get("by_source") or "?")
    if kind == ADDED:
        return ("%s was added as a reader (%s) and can open what you publish, including what is already in "
                "the vault" % (who, ", ".join(event.get("scopes") or [])))
    if kind == REMOVED:
        return "%s is no longer a reader of your files" % who
    if kind == ROTATED:
        return ("the key of scope `%s` was rotated from generation %s to %s by %s; the new key is held by %s"
                % (event["scope"], event.get("from_generation"), event.get("generation"), origin, held))
    if kind == CREATED:
        return ("your files are now also encrypted to scope `%s` (generation %s, key added by %s), held by %s"
                % (event["scope"], event.get("generation"), origin, held))
    if kind == RETIRED:
        return "scope `%s` has no key any more, so your files are no longer encrypted to it" % event["scope"]
    return ("the public key of scope `%s` changed without a new generation (pinned generation %s, now %s). "
            "agentscan never does this: someone edited %s by hand"
            % (event["scope"], event.get("from_generation"), event.get("generation"), layout.SCOPES))


def notice_message(events):
    return "the readers of your data changed: %s. Details: agentscan.py readers list" % "; ".join(
        event_text(event) for event in events)


def _seen_key(vault, cfg):
    return {"vault": getattr(vault, "url", ""), "person": paths.person_slug((cfg.get("identity") or {}).get("email"))}


def _write_seen(vault, cfg, views):
    jsonio.write_json(paths.seen_readers_file(), dict(_seen_key(vault, cfg), readers=views))


def _reader_events(vault, cfg, views):
    """Readers who can open this person's files now and could not when the person was last told, and
    the other way round. The first look records the list and reports nothing."""
    try:
        seen = jsonio.read_json(paths.seen_readers_file())
    except (FileNotFoundError, ValueError):
        seen = None
    key = _seen_key(vault, cfg)
    if not isinstance(seen, dict) or dict((k, seen.get(k)) for k in key) != key:
        _write_seen(vault, cfg, views)
        return []
    old = dict((r.get("email"), r) for r in seen.get("readers") or [] if isinstance(r, dict))
    new = dict((r["email"], r) for r in views)
    events = []
    for email in sorted(new):
        gained = sorted(set(new[email]["scopes"]) - set((old.get(email) or {}).get("scopes") or []))
        if gained:
            events.append({"kind": ADDED, "name": new[email]["name"], "email": email, "scopes": gained})
    for email in sorted(set(old) - set(new)):
        events.append({"kind": REMOVED, "name": old[email].get("name") or "", "email": email,
                       "scopes": old[email].get("scopes") or []})
    if events:
        _write_seen(vault, cfg, views)
    return events


def pending():
    """Reader and key changes recorded and not yet shown to the person."""
    row = notices.get(notices.READERS_CHANGED)
    return list((row or {}).get("detail", {}).get("events") or [])


def _remember(events):
    everything = pending() + events
    notices.put(notices.READERS_CHANGED, notice_message(everything), {"events": everything}, once=True)


def _block_message(state, changes, aud, downgraded):
    if state == UNCONFIRMED:
        lines = ["you have not confirmed who can read what you publish to this vault."]
    else:
        lines = ["the keys your files are encrypted to are not the ones you confirmed."]
        lines += ["  " + event_text(change) for change in changes]
    if downgraded:
        lines.append("  The vault's policy for such changes went from confirm to notify. Your tool keeps asking "
                     "until you confirm.")
    lines.append("Readers who hold the current keys:")
    lines += ["  %s reads %s" % (readers.person(r), ", ".join(r["scopes"])) for r in aud["readers"]] or ["  (nobody)"]
    lines += ["  a key file exists for `%s`, who is not in readers.json" % s for s in aud["unlisted_holders"]]
    lines.append("Review the change, then run: agentscan.py readers confirm")
    return "\n".join(lines)


def review(vault, cfg, record=False):
    """Compare the keys this person would encrypt to with the pinned ones.

    `state` is `match`, `accepted` (keys changed and the policy let them through), `blocked` or
    `unconfirmed` (nothing pinned yet in a vault that has keys). With `record`, an accepted change
    becomes the new pin, reader additions and removals since the person was last told are worked
    out, and all of it goes into the one-time `readers-changed` notice; `cfg` is saved when it
    changed. Without `record` nothing is written."""
    rdoc = readers.load(vault)
    sdoc = scopekeys.load(vault)
    aud = audience(vault, config_mod.teams(cfg), rdoc, sdoc)
    enc = aud["encrypt_set"]
    effective, theirs, downgraded = policy(vault, cfg)
    pinned = cfg.get("pinned_scopes")
    changes = diff(pinned, enc)
    for change in changes:
        if change["kind"] in (ROTATED, CREATED):
            change.update(key_origin(vault, sdoc, rdoc, change["scope"], change["generation"], change["public_key"]))
    if pinned is None:
        state = UNCONFIRMED if enc else MATCH
    elif not changes:
        state = MATCH
    elif effective == CONFIRM or any(change["kind"] == REPLACED for change in changes):
        state = BLOCKED
    else:
        state = ACCEPTED
    events = []
    if record:
        dirty = False
        if theirs == CONFIRM and cfg.get("readers_changes") != CONFIRM:
            cfg["readers_changes"] = CONFIRM
            dirty = True
        if state == ACCEPTED:
            events += [dict(change) for change in changes]
            cfg["pinned_scopes"] = enc
            dirty = True
        if state != UNCONFIRMED:
            events += _reader_events(vault, cfg, aud["readers"])
        if dirty:
            config_mod.save(cfg)
        if events:
            _remember(events)
    result = {"state": state, "policy": effective, "vault_policy": theirs, "policy_downgraded": downgraded,
              "encrypt_set": enc, "pinned": pinned, "changes": changes, "events": events,
              "readers": aud["readers"], "unlisted_holders": aud["unlisted_holders"],
              "legacy": bool(rdoc["readers"]) and not sdoc["scopes"], "has_readers": bool(rdoc["readers"]),
              "message": ""}
    if state in (BLOCKED, UNCONFIRMED):
        result["message"] = _block_message(state, changes, aud, downgraded)
    return result


def pin_matches(vault, cfg):
    return review(vault, cfg)["state"] == MATCH


def check(vault, cfg):
    """Raise Blocked when the person has to confirm before anything is encrypted. Otherwise record
    what changed and return the review."""
    found = review(vault, cfg, record=True)
    if found["state"] in (BLOCKED, UNCONFIRMED):
        raise Blocked(found["message"])
    return found


def pin(vault, cfg):
    """Record the current keys, readers and policy as confirmed. Changes `cfg` in place; the caller
    saves it. Returns the audience that was pinned."""
    aud = audience(vault, config_mod.teams(cfg))
    cfg["pinned_scopes"] = aud["encrypt_set"]
    cfg["readers_changes"] = vault_policy(vault)
    _write_seen(vault, cfg, aud["readers"])
    return aud


def no_recipient_error(found, vault):
    """The message for a publish that has nobody to encrypt to, or "" when that is fine (a folder
    vault with no readers stores clear files)."""
    if found["encrypt_set"] and found["readers"]:
        return ""
    if found["legacy"]:
        return ("this vault lists readers in the earlier format and has no scope keys yet; a reader has to run: "
                "agentscan.py readers migrate")
    if found["encrypt_set"]:
        return ("the vault has a key for you to encrypt to, but nobody in readers.json holds it; a vault owner "
                "has to add a reader first (agentscan.py readers add)")
    if vault.kind != "path" or found["has_readers"]:
        return ("no reader in the vault covers you, so there is nobody to encrypt to; a vault owner has to add "
                "a reader first (agentscan.py readers add)")
    return ""


def absorb_own_change(vault, cfg):
    """After this person changed the readers or the keys themselves: take the result as pinned and as
    seen, so their own change is not announced to them. Leaves the agreed policy alone. The caller
    saves `cfg`."""
    aud = audience(vault, config_mod.teams(cfg))
    cfg["pinned_scopes"] = aud["encrypt_set"]
    _write_seen(vault, cfg, aud["readers"])
    return aud


def overview(vault, readers_doc=None, scopes_doc=None):
    """The vault's scopes for `readers list`, `vault status` and `doctor`.

    `scopes`: each scope's current generation with who holds it. `history`: every generation ever
    made, oldest first, with who created it (as keys/scopes.json says and, in a git vault, as the
    commit that added the key says). `listed_without_key`: readers.json entries that name a scope
    and have no wrapped copy of its current key, so they cannot read through it."""
    rdoc = readers_doc if readers_doc is not None else readers.load(vault)
    sdoc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    listed = dict((paths.person_slug(r["email"]), r) for r in rdoc["readers"])
    scopes, history, without = [], [], []
    for scope in scopekeys.names(sdoc):
        past = scopekeys.generations(sdoc, scope)
        for entry in past:
            commit = vault.introduced(layout.SCOPES, entry["public_key"]) or {}
            history.append({"scope": scope, "generation": entry["generation"], "created": entry["created"],
                            "created_by": entry["created_by"], "retired": entry.get("retired") or "",
                            "committed_by": "%s <%s>" % (commit["name"], commit["email"]) if commit else "",
                            "committed_at": commit.get("date") or "",
                            "holders": scopekeys.holder_slugs(vault, scope, entry["generation"])})
        entry = scopekeys.current(sdoc, scope)
        if entry is None:
            continue
        slugs = scopekeys.holder_slugs(vault, scope, entry["generation"])
        scopes.append({"scope": scope, "generation": entry["generation"], "public_key": entry["public_key"],
                       "created": entry["created"], "created_by": entry["created_by"],
                       "holders": [listed[s]["email"] for s in slugs if s in listed],
                       "unlisted_holders": [s for s in slugs if s not in listed],
                       "held_through_all": scopekeys.wrapped_to_all(vault, scope, entry["generation"])})
        without += [{"email": r["email"], "scope": scope} for s, r in sorted(listed.items())
                    if scope in r["scopes"] and s not in slugs]
    for reader in rdoc["readers"]:
        without += [{"email": reader["email"], "scope": scope} for scope in reader["scopes"]
                    if scopekeys.current(sdoc, scope) is None]
    return {"scopes": scopes, "history": history,
            "listed_without_key": sorted(without, key=lambda w: (w["email"], w["scope"]))}


def overview_lines(view):
    """`overview()` in plain lines."""
    lines = ["Scope keys (%d):" % len(view["scopes"])]
    for row in view["scopes"]:
        held = list(row["holders"]) + ["%s (not in readers.json)" % s for s in row["unlisted_holders"]]
        if row["held_through_all"]:
            held.append("every reader of `all`")
        lines.append("  %s: generation %d, held by %s" % (row["scope"], row["generation"],
                                                          ", ".join(held) or "NOBODY"))
    if not view["scopes"]:
        lines.append("  (none)")
    lines += ["  %s is listed for `%s` and holds no key for it: they cannot read through it"
              % (row["email"], row["scope"]) for row in view["listed_without_key"]]
    rotations = [row for row in view["history"] if row["generation"] > 1 or row["retired"]]
    if rotations:
        lines.append("Key history:")
        for row in view["history"]:
            lines.append("  %s generation %d: created %s by %s%s%s" % (
                row["scope"], row["generation"], row["created"], row["created_by"],
                " (commit by %s)" % row["committed_by"] if row["committed_by"] else "",
                ", retired %s" % row["retired"] if row["retired"] else ""))
    return lines
