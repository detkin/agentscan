"""A person's side of the scope keys: who can read what they publish, what they agreed to, and how they are told.

A person's tool pins the scope keys it encrypts to (scope, generation, age public key, signing
public key) in config `pinned_scopes`. Adding a reader never changes that set, so it never stops a
publish; the person is told. The set changes when a key is rotated or a scope gets its first key.
The tool then checks that the new key is signed by the one it replaces (rotations.py), starting
from the keys it has accepted (`seen_scopes`: the pin, plus the last key of every scope that has
since been retired). For a change that verifies, the vault's `policy.readers_changes` decides:

- `notify` (the default): the tool accepts the new keys, records a notice that names who made the
  change, when, who holds the new key and that it was signed by the previous key, and carries on.
- `confirm`: writes that encrypt stop until the person runs `readers confirm`.

Under both, these stop every write that encrypts until the person has run `readers confirm`:

- a new key that is not signed by the previous one (or, for a team's first key, by `all`): push
  access to the vault is all it takes to put such a key in;
- a key this tool cannot check because `ssh-keygen` is missing or too old;
- a generation this tool accepted that now shows a different key (a fork), or a key that changed
  without a new generation;
- a generation started with `readers recover`: that command needs no key, only push access, so
  nothing can sign its result.

Whether or not automatic mode is on, `watch()` looks at the vault at most once an hour from the
session-start hook and the router's Session start step (`auto notice`), so a change reaches a
person at their next session and not at their next publish.
A tool that has seen `confirm` keeps asking until its owner confirms, even when the manifest later
says `notify`, because anyone who can push can edit the manifest.
"""

import datetime
import json

import config as config_mod
import jsonio
import notices
import paths
import readers
import rotations
import scopekeys
import sigs
import teams as team_names
from errors import Blocked, UserError
from vault import layout, open_vault

ALL = readers.ALL
NOTIFY, CONFIRM = "notify", "confirm"
POLICIES = (NOTIFY, CONFIRM)
MATCH, ACCEPTED, BLOCKED, UNCONFIRMED = "match", "accepted", "blocked", "unconfirmed"
ADDED, REMOVED, ROTATED, CREATED, RETIRED, REPLACED = "added", "removed", "rotated", "created", "retired", "replaced"
RECOVERED, FORKED = "recovered", "forked"
STOPS_ALWAYS = (REPLACED, RECOVERED, FORKED)     # blocked under both policies
WATCH_EVERY_MINUTES = 60
WATCH_TIMEOUT_SECONDS = 5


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

def _keys(entry):
    return entry["generation"], entry["public_key"], entry.get("signing_key") or ""


def anchors(cfg):
    """The newest key of each scope this tool has accepted: `seen_scopes`, with the pin on top. A
    scope stays here after it is retired or the person leaves the team, so a key that later appears
    for it is checked against the last one accepted and not taken on first use."""
    found = {}
    for entry in list(cfg.get("seen_scopes") or []) + list(cfg.get("pinned_scopes") or []):
        if isinstance(entry, dict) and entry.get("scope") and isinstance(entry.get("generation"), int) \
                and entry.get("public_key"):
            found[entry["scope"]] = rotations.anchor_of(entry)
    return sorted(found.values(), key=lambda e: (e["scope"] != ALL, e["scope"]))


def entering(cfg, settings):
    """Before `cfg` is pointed at a vault: the keys accepted for another vault say nothing about this one."""
    if (cfg.get("vault") or {}).get("url") != settings.get("url"):
        cfg["seen_scopes"] = []


def _set_pin(cfg, enc):
    """Make `enc` the pin and remember each of its keys as accepted."""
    cfg["pinned_scopes"] = enc
    cfg["seen_scopes"] = anchors(cfg)


def verify(changes, scopes_doc, cfg):
    """Add to each new key in `changes` whether it is signed by a key this tool accepted:
    `signature` (see rotations.py), `signature_reason`, `signed_by` and `signed_links`."""
    checker = rotations.Checker(scopes_doc, anchors(cfg))
    for change in changes:
        if change["kind"] == RECOVERED:
            change.update(signature=rotations.NONE, signature_reason="", signed_by="", signed_links=0)
        elif change["kind"] in (ROTATED, CREATED):
            found = checker.check(change["scope"], change["generation"])
            change.update(signature=found["signature"], signature_reason=found["reason"],
                          signed_by=found["signed_by"], signed_links=found["links"])
    return changes


def stops_always(change):
    """True for a change no policy lets through: the person has to confirm it."""
    return change["kind"] in STOPS_ALWAYS or change.get("signature") in rotations.BLOCKING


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
        elif _keys(was) == _keys(now):
            continue
        elif now["generation"] > was["generation"] and now["public_key"] != was["public_key"]:
            kind = ROTATED
        else:
            kind = REPLACED
        changes.append({"kind": kind, "scope": scope, "from_generation": was["generation"] if was else None,
                        "generation": now["generation"] if now else None,
                        "public_key": now["public_key"] if now else ""})
    return changes


def classify(changes, scopes_doc):
    """Refine `diff()` with what keys/scopes.json says about the generations in between.

    A change that passes a generation started with `readers recover` is `recovered`, whatever came
    after it. A scope that got a key again after an earlier generation was retired (a generation
    marked `follows_retired`) is a rotation with `after_retired`: what was published before is
    encrypted to the retired key, which the new holders were never handed."""
    for change in changes:
        if change["kind"] not in (ROTATED, CREATED):
            continue
        past = scopekeys.generations(scopes_doc, change["scope"])
        since = change["from_generation"] if change["from_generation"] is not None else change["generation"] - 1
        passed = [e for e in past if since < e["generation"] <= change["generation"]]
        if any(e.get("recovered") for e in passed):
            change["kind"] = RECOVERED
            if change["from_generation"] is None:
                change["from_generation"] = change["generation"] - 1
        else:
            gaps = [e["generation"] - 1 for e in passed if e.get("follows_retired")]
            if gaps:
                change.update(kind=ROTATED, after_retired=True, retired_generation=gaps[-1])
                if change["from_generation"] is None:
                    change["from_generation"] = change["retired_generation"]
    return changes


NOT_SIGNED_ADVICE = ("Every key change made with agentscan by someone who holds the previous key is signed "
                     "with it, so this one was made without that key: by someone who can push to the vault, "
                     "or by hand. Do not confirm it until the vault's owner has told you, outside the vault, "
                     "that it was meant")


def signature_text(event):
    """What the signature check found for a new key, as the end of a sentence; "" for an event that
    has none (a reader added, a scope retired, a notice recorded by an earlier version)."""
    found, reason = event.get("signature"), event.get("signature_reason") or ""
    if found == rotations.VERIFIED:
        if event.get("signed_by") == ALL and event["scope"] != ALL:
            return "verified: signed by the `all` key"
        return "verified: signed by the previous key" + (
            " (%d key changes, each signed by the key before it)" % event["signed_links"]
            if (event.get("signed_links") or 0) > 1 else "")
    if found == rotations.STARTS:
        return ("not signed, because the key before it was made before agentscan signed key changes and could "
                "not sign. Signatures start now: the next change of this key has to be signed by this one")
    if found == rotations.FIRST:
        return ("this is the first key your tool accepts for this vault, so there is no earlier key that could "
                "have signed it")
    if found == rotations.NOT_SIGNED:
        return "%s. %s" % (reason, NOT_SIGNED_ADVICE)
    if found == rotations.FORK:
        return ("%s. Two different keys claim the same place in this scope's history, so one of them was not "
                "made by the scope's readers. Do not confirm until the vault's owner has told you, outside the "
                "vault, which one is right" % reason)
    if found == rotations.UNVERIFIABLE:
        return ("your machine cannot check its signature (%s). Install it and run this again, or check the "
                "change with the vault's owner and then run: agentscan.py readers confirm" % reason)
    return ""


def event_text(event):
    """One event in plain words."""
    text = _event_text(event)
    found = event.get("signature")
    said = signature_text(event)
    if found == rotations.NOT_SIGNED and event["kind"] == CREATED and event["scope"] == ALL:
        return ("NOT SIGNED BY A KEY YOUR TOOL ACCEPTED: %s. What the check found: %s. The vault had no `all` "
                "key when your tool last looked, and whoever holds that key can read everyone. Nothing your "
                "tool accepted signed it: do not confirm it until the vault's owner has told you, outside the "
                "vault, that it was meant" % (text, event.get("signature_reason") or ""))
    if found == rotations.NOT_SIGNED and event["kind"] == CREATED:
        # A scope this tool was not encrypting to: there is no previous key of it here. Either the
        # person has just joined the team, or someone gave the team a key `all` did not sign.
        return ("NOT SIGNED BY A KEY YOUR TOOL ACCEPTED: %s. What the check found: %s. Your tool has not "
                "encrypted to scope `%s` before, and takes a key only when its signatures lead back to one it "
                "accepted. If you have just joined this team yourself, run `agentscan.py vault join`: it shows "
                "who reads the team and takes its key as it is now. If you have not, someone gave your team a "
                "key that the `all` key did not sign, which push access to the vault is enough for: do not "
                "confirm it until the vault's owner has told you, outside the vault, that it was meant"
                % (text, event.get("signature_reason") or "", event["scope"]))
    if found == rotations.NOT_SIGNED:
        return "NOT SIGNED BY THE PREVIOUS KEY: %s. What the check found: %s" % (text, said)
    if found == rotations.FORK:
        return "A FORK IN THE KEY HISTORY: %s. %s" % (text, said[0].upper() + said[1:])
    if found == rotations.UNVERIFIABLE:
        return "NOT CHECKED: %s. It is not accepted, because %s" % (text, said)
    return "%s; %s" % (text, said) if said else text


def _event_text(event):
    kind = event["kind"]
    who = "%s <%s>" % (event.get("name") or "?", event.get("email") or "?")
    held = ", ".join(event.get("holders") or []) or "nobody listed in readers.json"
    origin = "%s on %s (%s)" % (event.get("by") or "?", event.get("at") or "?", event.get("by_source") or "?")
    if kind == ADDED:
        return ("%s was added as a reader (%s) and can open what you publish, including what is already in "
                "the vault" % (who, ", ".join(event.get("scopes") or [])))
    if kind == REMOVED:
        return "%s is no longer a reader of your files" % who
    if kind == ROTATED and event.get("after_retired"):
        return ("scope `%s` has a key again (generation %s, added by %s) after generation %s was retired; the "
                "new key is held by %s. What you published before is not readable with the new key until your "
                "next publish, which re-encrypts your files to it"
                % (event["scope"], event.get("generation"), origin,
                   event.get("retired_generation") or event.get("from_generation"), held))
    if kind == ROTATED:
        return ("the key of scope `%s` was rotated from generation %s to %s by %s; the new key is held by %s"
                % (event["scope"], event.get("from_generation"), event.get("generation"), origin, held))
    if kind == RECOVERED:
        return ("THE KEY OF SCOPE `%s` WAS REPLACED WITHOUT THE OLD KEY: generation %s was declared lost and "
                "generation %s was started with `readers recover` by %s; the new key is held by %s. It carries "
                "no signature of the previous key, because the previous key is the one that was lost. Anyone "
                "who can push to the vault can do this, so check with the vault's owner that it was meant before "
                "you confirm. Readers cannot open what you published before until your next publish "
                "re-encrypts it to the new key"
                % (event["scope"], event.get("from_generation"), event.get("generation"), origin, held))
    if kind == CREATED:
        return ("your files are now also encrypted to scope `%s` (generation %s, key added by %s), held by %s"
                % (event["scope"], event.get("generation"), origin, held))
    if kind == RETIRED:
        return "scope `%s` has no key any more, so your files are no longer encrypted to it" % event["scope"]
    if kind == FORKED:
        return ("A FORK IN THE KEY HISTORY: %s lists generation %s of scope `%s` more than once, so two keys "
                "claim the same generation and one of them was not made by the scope's readers. agentscan never "
                "writes this. Nothing of yours is published until the vault's owner has removed the wrong "
                "entry; confirming does not clear it" % (layout.SCOPES, event.get("generation"), event["scope"]))
    return ("the public key of scope `%s` changed without a new generation (pinned generation %s, now %s): "
            "your tool accepted one key for that generation and the vault now shows another, a fork in the "
            "key's history. agentscan never does this: someone edited %s by hand"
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
    old = dict((r.get("email"), dict(r, scopes=team_names.stored_list(r.get("scopes"))))
               for r in seen.get("readers") or [] if isinstance(r, dict))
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
    if any(change.get("signature") == rotations.UNVERIFIABLE for change in changes):
        lines.append("Your machine cannot check the signature of the new key: %s. Then publish again. If you "
                     "cannot install it, check the change with the vault's owner first." % sigs.INSTALL)
    lines.append("Review the change, then run: agentscan.py readers confirm")
    return "\n".join(lines)


def review(vault, cfg, record=False):
    """Compare the keys this person would encrypt to with the pinned ones.

    `state` is `match`, `accepted` (keys changed and the policy let them through), `blocked` or
    `unconfirmed` (nothing pinned yet in a vault that has keys). A new key is `accepted` only when
    it is signed by a key this tool already accepted (`verify`). With `record`, an accepted change
    becomes the new pin, reader additions and removals since the person was last told are worked
    out, and all of it goes into the one-time `readers-changed` notice; `cfg` is saved when it
    changed. Without `record` nothing is written."""
    rdoc = readers.load(vault)
    sdoc = scopekeys.load(vault)
    aud = audience(vault, config_mod.teams(cfg), rdoc, sdoc)
    enc = aud["encrypt_set"]
    effective, theirs, downgraded = policy(vault, cfg)
    pinned = cfg.get("pinned_scopes")
    changes = classify(diff(pinned, enc), sdoc)
    for change in changes:
        if change["kind"] in (ROTATED, CREATED, RECOVERED):
            change.update(key_origin(vault, sdoc, rdoc, change["scope"], change["generation"], change["public_key"]))
    if pinned is not None:
        verify(changes, sdoc, cfg)
        mine = set(e["scope"] for e in enc) | set(e["scope"] for e in pinned)
        changes += [{"kind": FORKED, "scope": scope, "from_generation": generation, "generation": generation,
                     "public_key": ""} for scope, generation in scopekeys.duplicates(sdoc) if scope in mine]
    if pinned is None:
        state = UNCONFIRMED if enc else MATCH
    elif not changes:
        state = MATCH
    elif effective == CONFIRM or any(stops_always(change) for change in changes):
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
            _set_pin(cfg, enc)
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
    waiting = notices.get(notices.READERS_BLOCKED)
    if waiting and (waiting.get("detail") or {}).get("source") == "watch":
        # The session-start look found a change it could not accept (no ssh-keygen then, say), and
        # this check accepts it: the stop is over.
        notices.clear(notices.READERS_BLOCKED)
    return found


def pin(vault, cfg):
    """Record the current keys, readers and policy as confirmed. Changes `cfg` in place; the caller
    saves it. Returns the audience that was pinned."""
    aud = audience(vault, config_mod.teams(cfg))
    _set_pin(cfg, aud["encrypt_set"])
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
    _set_pin(cfg, aud["encrypt_set"])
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
            claim = rotations.claim(sdoc, entry)
            commit = vault.introduced(layout.SCOPES, entry["public_key"]) or {}
            history.append({"scope": scope, "generation": entry["generation"], "created": entry["created"],
                            "created_by": entry["created_by"], "retired": entry.get("retired") or "",
                            "lost": bool(entry.get("lost")), "recovered": bool(entry.get("recovered")),
                            "signed": claim[1], "signature_state": claim[0],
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
                       "held_through_all": scopekeys.wrapped_to_all(vault, scope, entry["generation"]),
                       "recovered": bool(entry.get("recovered"))})
        # One holder and no `all` key above: one lost key file locks the scope for good.
        scopes[-1]["single_holder"] = len(slugs) == 1 and not scopes[-1]["held_through_all"]
        without += [{"email": r["email"], "scope": scope} for s, r in sorted(listed.items())
                    if scope in r["scopes"] and s not in slugs]
    for reader in rdoc["readers"]:
        without += [{"email": reader["email"], "scope": scope} for scope in reader["scopes"]
                    if scopekeys.current(sdoc, scope) is None]
    return {"scopes": scopes, "history": history,
            "single_holder": [row["scope"] for row in scopes if row["single_holder"]],
            "listed_without_key": sorted(without, key=lambda w: (w["email"], w["scope"]))}


def single_holder_text(row):
    who = (row["holders"] + row["unlisted_holders"] + ["?"])[0]
    return ("scope `%s` has exactly one holder (%s): add a second reader so a lost key does not lock the vault "
            "(agentscan.py readers add --scope %s)" % (row["scope"], who, row["scope"]))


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
    lines += ["  Warning: " + single_holder_text(row) for row in view["scopes"] if row.get("single_holder")]
    rotations = [row for row in view["history"] if row["generation"] > 1 or row["retired"]]
    if rotations:
        lines.append("Key history:")
        for row in view["history"]:
            lines.append("  %s generation %d: created %s by %s%s%s%s%s%s" % (
                row["scope"], row["generation"], row["created"], row["created_by"],
                " (commit by %s)" % row["committed_by"] if row["committed_by"] else "",
                ", %s" % row["signed"] if row.get("signed") else "",
                " WITH `readers recover`, without the key before it" if row.get("recovered") else "",
                ", retired %s" % row["retired"] if row["retired"] else "",
                " (declared lost)" if row.get("lost") else ""))
    return lines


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


# ---------------------------------------------------------------- the session-start look at the vault

def _watch_key(cfg):
    return {"vault": (cfg.get("vault") or {}).get("url") or "",
            "person": paths.person_slug((cfg.get("identity") or {}).get("email"))}


def watch_due(cfg, now=None):
    """True when a vault and an identity are configured and the last look was an hour or more ago."""
    key = _watch_key(cfg)
    if not key["vault"] or not key["person"] or not (cfg.get("vault") or {}).get("type"):
        return False
    try:
        seen = jsonio.read_json(paths.readers_watch_file())
    except (FileNotFoundError, ValueError):
        return True
    if not isinstance(seen, dict) or dict((k, seen.get(k)) for k in key) != key:
        return True
    try:
        last = datetime.datetime.strptime(seen.get("checked_at") or "", "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return True
    now = now or datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    age = (now - last).total_seconds() / 60.0
    return age < 0 or age >= WATCH_EVERY_MINUTES


def watch(force=False):
    """Look at the vault for changes to who can read this person's files, at most once an hour.

    What it finds goes where every other check puts it: reader additions, removals and accepted key
    changes into the one-time `readers-changed` notice, and a change that needs the person's
    confirmation into the `readers` notice, which stays until `readers confirm`. Works whether or
    not automatic mode is on. A vault that cannot be reached within a few seconds is skipped
    silently and tried again an hour later. Returns {"checked", "ok", "state"}."""
    cfg = config_mod.load()
    if not force and not watch_due(cfg):
        return {"checked": False, "ok": True, "state": ""}
    key = _watch_key(cfg)
    if not key["vault"] or not key["person"]:
        return {"checked": False, "ok": True, "state": ""}
    stamp = dict(key, checked_at=jsonio.now_iso(), ok=False)
    jsonio.write_json(paths.readers_watch_file(), stamp)      # first: a look that hangs is not repeated
    try:
        vault = open_vault(cfg)
        vault.timeout = WATCH_TIMEOUT_SECONDS
        vault.sync()
        if not vault.exists(layout.MANIFEST):
            return {"checked": True, "ok": False, "state": ""}
        found = review(vault, cfg, record=True)
    except (UserError, OSError, NotImplementedError, ValueError):
        return {"checked": True, "ok": False, "state": ""}
    waiting = notices.get(notices.READERS_BLOCKED)
    ours = bool(waiting) and (waiting.get("detail") or {}).get("source") == "watch"
    if found["state"] == BLOCKED:
        if not waiting or ours:
            notices.put(notices.READERS_BLOCKED,
                        "the keys your files are encrypted to changed and need your confirmation: %s. Review "
                        "(agentscan.py readers list), then confirm (agentscan.py readers confirm); nothing of "
                        "yours is published until you do."
                        % "; ".join(event_text(change) for change in found["changes"]),
                        {"source": "watch", "kinds": sorted(set(c["kind"] for c in found["changes"])),
                         "signatures": sorted(set(c["signature"] for c in found["changes"] if c.get("signature")))})
    elif ours and found["state"] in (MATCH, ACCEPTED):
        notices.clear(notices.READERS_BLOCKED)
    jsonio.write_json(paths.readers_watch_file(), dict(stamp, ok=True, state=found["state"]))
    return {"checked": True, "ok": True, "state": found["state"]}
