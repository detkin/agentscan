"""Change who holds which scope key: add a reader, remove one, rotate a key, convert an older vault.

Every function edits the vault's working copy and returns what it did, with `changed`: the vault
paths to pass to `vault.commit()`. Nothing here commits.

What needs what:

- Giving an existing scope to a reader needs that scope's private key, so only someone who holds
  it can: they unwrap their own copy and wrap it to the new reader's public key. Someone who holds
  `all` holds every team scope through it.
- Creating a scope that has no key yet needs the `all` key once the vault has one; in a vault with
  no `all` key (one being set up) it needs nothing. A new key pair is made and wrapped to the
  reader being added. Under the `notify` policy the people it covers are told; under `confirm`
  they have to agree.
- Removing a reader and rotating a key need the current key too, to check the sealed holder list
  the next generation is wrapped to.
- Every new generation is signed with the key that vouches for it (scopekeys.endorse): the
  generation before it, or the `all` key for a team scope that has none that could sign. The
  caller holds that key in each of the cases above, so a person's tool can check that a new key
  came from someone who held the old one (rotations.py). Making a key needs `ssh-keygen`.
- Recovering a scope whose key is lost (`recover`) needs no key at all, only push access. That is
  why it is loud: the new generation is marked `recovered`, and every person's tool refuses to
  encrypt to it until its owner has confirmed, under both policies (access.py).

Every function takes `dry_run=True` to work out the result without writing anything.
"""

import agecrypt
import jsonio
import paths
import readers
import scopekeys
from errors import UserError
from vault import layout

ALL = readers.ALL


class _Staged(object):
    """A vault whose writes wait in memory until `apply()`. A grant that fails half way (a holder
    list that does not verify, a key the caller does not hold) then leaves the working copy as it was."""

    def __init__(self, vault):
        self.vault, self.kind, self.url = vault, vault.kind, getattr(vault, "url", "")
        self.writes, self.removed = {}, set()

    def actor(self):
        return self.vault.actor()

    def introduced(self, rel, text):
        return self.vault.introduced(rel, text)

    def read(self, rel):
        if rel in self.writes:
            return self.writes[rel]
        if rel in self.removed:
            raise FileNotFoundError(rel)
        return self.vault.read(rel)

    def exists(self, rel):
        return rel in self.writes or (rel not in self.removed and self.vault.exists(rel))

    def list(self, rel_dir):
        found = set(name for name in self.vault.list(rel_dir) if layout.join(rel_dir, name) not in self.removed)
        found.update(layout.child_of(rel_dir, rel) for rel in self.writes)
        found.discard("")
        return sorted(found)

    def write(self, rel, data):
        self.removed.discard(rel)
        self.writes[rel] = bytes(data)

    def remove(self, rel):
        self.writes.pop(rel, None)
        self.removed.add(rel)

    def apply(self):
        for rel in sorted(self.removed):
            self.vault.remove(rel)
        for rel, data in sorted(self.writes.items()):
            self.vault.write(rel, data)
        return sorted(self.removed | set(self.writes))


def _staged(function):
    """Run a grant against a staged vault and write everything at the end, or nothing."""
    def run(vault, *args, **kwargs):
        dry_run = kwargs.pop("dry_run", False)
        stage = _Staged(vault)
        result = function(stage, *args, **kwargs)
        result["changed"] = [] if dry_run else stage.apply()
        return result
    run.__doc__ = function.__doc__
    return run


def _order(scopes):
    return sorted(scopes, key=lambda s: (s != ALL, s))


def _need(ring, scope, generation, what):
    if ring.holds(scope, generation):
        return
    why = "there is no reader key on this machine" if ring.identity is None else \
        "your reader key does not open generation %d of it" % generation
    who = "someone who reads `all`" if scope == ALL else "someone who reads `%s`, or a reader of `all`," % scope
    raise UserError("only a current reader of `%s` can %s (%s). Ask %s to run this command."
                    % (scope, what, why, who))


def _own_public_key(ring):
    """The public key of this machine's reader key, "" when there is none."""
    if ring.identity is None:
        return ""
    try:
        return ring.public_key or agecrypt.public_key(ring.identity)
    except agecrypt.CryptError:
        return ""


def _may_create(ring, sdoc, scope):
    """Once a vault has an `all` key, only its holders give further scopes a key. Otherwise anyone
    with push access could make a key for a team, hand it to themselves and read that team's
    future publishes. A vault with no `all` key yet is being set up, and its first keys are open."""
    top = scopekeys.current(sdoc, ALL)
    if top is None or ring.holds(ALL, top["generation"]):
        return
    why = "there is no reader key on this machine" if ring.identity is None else "your reader key does not hold `all`"
    raise UserError("scope `%s` has no key yet, and only a current reader of `all` can create one (%s). Ask a "
                    "reader of `all` to run this command." % (scope, why))


def _made(scope, generation, entry=None):
    """A `created` row. `previous_generation` is there when the scope had a key before that was retired:
    what was published then is not readable with the new key. `unsigned` is there when such a key
    could be signed by nothing (no `all` key to vouch for it): people's tools then stop until
    confirmed, under both policies."""
    row = {"scope": scope, "generation": generation}
    if generation > 1:
        row["previous_generation"] = generation - 1
        if entry is not None and not entry.get("endorsement") and not entry.get("unsigned_predecessor"):
            row["unsigned"] = True
    return row


def _current_teams(sdoc):
    return [team for team in scopekeys.names(sdoc) if team != ALL and scopekeys.current(sdoc, team)]


NOT_THROUGH_ALL = ("Scope `%s` has a key that is not held through the new `all` key (it could not be opened here), "
                   "so readers of `all` cannot add readers to it. A reader of `%s` fixes that with: agentscan.py "
                   "readers rotate --scope %s")


def _put_holder(holders, reader_slug, key):
    return [h for h in holders if h["reader"] != reader_slug] + [{"reader": reader_slug, "key": key}]


def is_legacy(vault):
    """True for a vault written before scope keys: readers are listed and no scope has a key."""
    return bool(readers.load(vault)["readers"]) and not scopekeys.load(vault)["scopes"]


def _migrate(vault):
    """Give a vault from before scope keys its keys: one per scope named in readers.json, wrapped to
    the readers listed for it. This trusts readers.json as it stands, which is what such a vault's
    people pinned. Files already published stay encrypted to the readers directly and still open
    with their personal keys; each person's next publish re-encrypts to the scope keys."""
    rdoc, legacy = readers.load_with_format(vault)
    sdoc = scopekeys.load(vault)
    if sdoc["scopes"] or not rdoc["readers"]:
        return {"migrated": False, "created": [], "changed": [readers.save(vault, rdoc)] if legacy else []}
    now, actor, changed, created = jsonio.now_iso(), vault.actor(), set(), []
    wanted = _order(set(scope for reader in rdoc["readers"] for scope in reader["scopes"]))
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    for scope in wanted:
        entry, secret = scopekeys.create(sdoc, scope, actor, now)
        ring.add(scope, entry["generation"], secret)
        scopekeys.endorse(sdoc, entry, ring)      # `all` comes first and signs the team keys
        holders = []
        for reader in rdoc["readers"]:
            if scope in reader["scopes"]:
                reader_slug = paths.person_slug(reader["email"])
                changed.add(scopekeys.wrap(vault, scope, 1, secret, reader_slug, reader["key"]))
                holders = _put_holder(holders, reader_slug, reader["key"])
        changed.add(scopekeys.write_holders(vault, scope, 1, secret, holders))
        top = scopekeys.current(sdoc, ALL)
        if scope != ALL and top:
            changed.add(scopekeys.wrap_to_all(vault, scope, 1, secret, top["public_key"]))
        created.append({"scope": scope, "generation": entry["generation"]})
    changed.add(readers.save(vault, rdoc))
    changed.add(scopekeys.save(vault, sdoc))
    return {"migrated": True, "created": created, "changed": sorted(changed)}


migrate = _staged(_migrate)


@_staged
def add(vault, name, email, key, scope):
    """Add a reader, or give an existing reader more scopes.

    A scope with no key gets one, wrapped to this reader (and, for a team scope, to the `all` key).
    A scope that has a key is wrapped by the caller, who must hold it; every generation the caller
    holds is wrapped, so the reader opens the scope's whole history at once. Nothing is re-encrypted."""
    email = (email or "").strip().lower()
    key = (key or "").strip()
    if not email:
        raise UserError("a reader needs an email")
    if not agecrypt.is_public_key(key):
        raise UserError("not an age public key (expected age1...): %s" % key)
    wanted = readers.parse_scopes(scope)
    changed = set()
    migrated = _migrate(vault) if is_legacy(vault) else None
    if migrated:
        changed.update(migrated["changed"])
    rdoc, sdoc = readers.load(vault), scopekeys.load(vault)
    existing = readers.find(rdoc, email)
    if existing and existing["key"] != key:
        raise UserError("%s is already a reader with a different key. A new key means the old one must lose "
                        "access: run `agentscan.py readers remove --email %s`, then add them again." % (email, email))
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    new_slug = paths.person_slug(email)
    mine = _own_public_key(ring)
    now, actor = jsonio.now_iso(), vault.actor()
    created, granted, notes = [], [], []
    for scope_name in _order(wanted):
        entry = scopekeys.current(sdoc, scope_name)
        if entry is None:
            _may_create(ring, sdoc, scope_name)
            entry, secret = scopekeys.create(sdoc, scope_name, actor, now)
            generation = entry["generation"]
            ring.add(scope_name, generation, secret)
            scopekeys.endorse(sdoc, entry, ring)
            changed.add(scopekeys.wrap(vault, scope_name, generation, secret, new_slug, key))
            changed.add(scopekeys.write_holders(vault, scope_name, generation, secret,
                                                [{"reader": new_slug, "key": key}]))
            top = scopekeys.current(sdoc, ALL)
            if scope_name != ALL and top:
                changed.add(scopekeys.wrap_to_all(vault, scope_name, generation, secret, top["public_key"]))
            if scope_name == ALL:
                # Team scopes made before this `all` key: wrap the ones the caller holds to the new key.
                through = set()
                for team, team_generation in sorted(ring.secrets):
                    team_secret = ring.secret(team, team_generation)
                    now_current = team != ALL and (scopekeys.current(sdoc, team) or {}).get("generation") \
                        == team_generation
                    if team != ALL and (now_current or not scopekeys.wrapped_to_all(vault, team, team_generation)):
                        changed.add(scopekeys.wrap_to_all(vault, team, team_generation, team_secret,
                                                          entry["public_key"]))
                    if now_current:
                        through.add(team)
                notes += [NOT_THROUGH_ALL % (team, team, team) for team in _current_teams(sdoc)
                          if team not in through]
            created.append(_made(scope_name, generation, entry))
            also = " and readers of `all`" if scope_name != ALL and top else ""
            if key == mine:
                notes.append("Scope `%s` is new and its key is wrapped to your reader key (%s): you hold it and "
                             "can add further readers to it%s." % (
                                 scope_name, email, ", and so can readers of `all`" if also else ""))
            elif not also:
                notes.append("Scope `%s` is new and its key is wrapped to %s only: you do not hold it, so only "
                             "%s can add further readers to it." % (scope_name, email, email))
            else:
                notes.append("Scope `%s` is new and its key is wrapped to %s and to the `all` key: %s%s can add "
                             "further readers to it." % (scope_name, email, email, also))
        else:
            _need(ring, scope_name, entry["generation"], "grant it")
            for past in scopekeys.generations(sdoc, scope_name):
                generation = past["generation"]
                if not ring.holds(scope_name, generation):
                    continue
                secret = ring.secret(scope_name, generation)
                holders = scopekeys.verified_holders(vault, scope_name, generation, secret)
                changed.add(scopekeys.wrap(vault, scope_name, generation, secret, new_slug, key))
                changed.add(scopekeys.write_holders(vault, scope_name, generation, secret,
                                                    _put_holder(holders, new_slug, key)))
        granted.append(scope_name)
    scopes = set(wanted) | set(existing["scopes"] if existing else [])
    rdoc = readers.upsert(rdoc, name if (name or "").strip() or not existing else existing["name"], email, key,
                          scopes)
    changed.add(readers.save(vault, rdoc))
    changed.add(scopekeys.save(vault, sdoc))
    return {"email": email, "granted": granted, "created": created, "notes": notes,
            "migrated": bool(migrated and migrated["migrated"]), "changed": sorted(changed)}


@_staged
def add_scope(vault, scope):
    """Give teams a key before they have a reader of their own. The key is wrapped to the `all` key
    only, so readers of `all` hold it. People on the team start encrypting to it at their next
    publish, and a team reader added later (by a reader of `all`) then opens everything published
    since, at once."""
    wanted = [name for name in readers.parse_scopes(scope) if name != ALL]
    if not wanted:
        raise UserError("name one or more teams: --scope TEAM[,TEAM]. `all` gets its key with its first reader")
    sdoc = scopekeys.load(vault)
    top = scopekeys.current(sdoc, ALL)
    if top is None:
        raise UserError("the vault has no `all` key yet, so nobody could hold a team key that has no reader; "
                        "add a reader of `all` first (agentscan.py readers add --scope all)")
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc)
    now, actor, changed, created, existing = jsonio.now_iso(), vault.actor(), set(), [], []
    for name in wanted:
        if scopekeys.current(sdoc, name):
            existing.append(name)
            continue
        _may_create(ring, sdoc, name)
        entry, secret = scopekeys.create(sdoc, name, actor, now)
        ring.add(name, entry["generation"], secret)
        scopekeys.endorse(sdoc, entry, ring)
        changed.add(scopekeys.write_holders(vault, name, entry["generation"], secret, []))
        changed.add(scopekeys.wrap_to_all(vault, name, entry["generation"], secret, top["public_key"]))
        created.append(_made(name, entry["generation"], entry))
    if created:
        changed.add(scopekeys.save(vault, sdoc))
    return {"created": created, "existing": existing, "changed": sorted(changed)}


def _rotate(vault, sdoc, ring, scope, actor, now, changed):
    """Retire the current generation of a scope and, unless nobody is left to hold it, make the next
    one: wrapped to the sealed holder list of the generation it replaces."""
    entry = scopekeys.current(sdoc, scope)
    if entry is None:
        raise UserError("scope `%s` has no current key to rotate" % scope)
    _need(ring, scope, entry["generation"], "rotate it")
    holders = scopekeys.verified_holders(vault, scope, entry["generation"], ring.secret(scope, entry["generation"]))
    top = scopekeys.current(sdoc, ALL) if scope != ALL else None
    entry["retired"] = now
    if not holders and top is None:
        return {"scope": scope, "from_generation": entry["generation"], "generation": None, "retired": True,
                "holders": []}
    fresh, secret = scopekeys.create(sdoc, scope, actor, now, successor=True)
    generation = fresh["generation"]
    ring.add(scope, generation, secret)
    scopekeys.endorse(sdoc, fresh, ring)          # signed with the key it replaces
    for holder in holders:
        changed.add(scopekeys.wrap(vault, scope, generation, secret, holder["reader"], holder["key"]))
    changed.add(scopekeys.write_holders(vault, scope, generation, secret, holders))
    if top:
        changed.add(scopekeys.wrap_to_all(vault, scope, generation, secret, top["public_key"]))
    return {"scope": scope, "from_generation": entry["generation"], "generation": generation, "retired": False,
            "holders": [h["reader"] for h in holders], "signed": bool(fresh.get("endorsement")),
            "signatures_start": bool(fresh.get("unsigned_predecessor"))}


def _with_teams_under_all(vault, sdoc, scopes):
    """Whoever held `all` could open every team key wrapped to it, so rotating `all` rotates those too."""
    found = set(scopes)
    if ALL in found:
        for team in scopekeys.names(sdoc):
            entry = scopekeys.current(sdoc, team)
            if team != ALL and entry and scopekeys.wrapped_to_all(vault, team, entry["generation"]):
                found.add(team)
    return _order(scope for scope in found if scopekeys.current(sdoc, scope))


@_staged
def rotate(vault, scope):
    """Give a scope a new key. Rotating `all` also rotates every team scope wrapped to it."""
    scope = readers.parse_scopes(scope)
    if len(scope) != 1:
        raise UserError("rotate one scope at a time: --scope all, or --scope TEAM")
    rdoc, sdoc = readers.load(vault), scopekeys.load(vault)
    if scopekeys.current(sdoc, scope[0]) is None:
        raise UserError("scope `%s` has no current key to rotate" % scope[0])
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    now, actor, changed = jsonio.now_iso(), vault.actor(), set()
    rotated = [_rotate(vault, sdoc, ring, name, actor, now, changed) for name in _with_teams_under_all(vault, sdoc, scope)]
    changed.add(scopekeys.save(vault, sdoc))
    return {"rotated": rotated, "changed": sorted(changed)}


def _left_without_holder(vault, sdoc, ring, held, gone):
    """The scopes that removing reader `gone` would leave with nobody to hold them: a scope whose
    sealed holder list has only them, with no `all` key above it that still has a holder."""
    empty, all_goes = [], False
    for scope in _order(held):
        current = scopekeys.current(sdoc, scope)
        if current is None or not ring.holds(scope, current["generation"]):
            continue
        holders = scopekeys.verified_holders(vault, scope, current["generation"],
                                             ring.secret(scope, current["generation"]))
        if any(h["reader"] != gone for h in holders):
            continue
        top = scopekeys.current(sdoc, ALL) if scope != ALL else None
        if scope == ALL:
            all_goes = True
        elif top and not all_goes and scopekeys.wrapped_to_all(vault, scope, current["generation"]):
            continue
        empty.append(scope)
    if all_goes:
        # Team keys held only through `all` go with it.
        for team in scopekeys.names(sdoc):
            current = scopekeys.current(sdoc, team)
            if team == ALL or team in empty or current is None or not ring.holds(team, current["generation"]):
                continue
            if not scopekeys.wrapped_to_all(vault, team, current["generation"]):
                continue
            holders = scopekeys.verified_holders(vault, team, current["generation"],
                                                 ring.secret(team, current["generation"]))
            if not any(h["reader"] != gone for h in holders):
                empty.append(team)
    return _order(empty)


@_staged
def remove(vault, email, rotate_keys=True, retire_scope=False):
    """Remove a reader: their entry, their wrapped copies, and (unless `rotate_keys` is off) the keys
    they held, which get a new generation wrapped to the readers who remain.

    Removing the last holder of a scope that has no `all` key above it would retire the scope: nobody
    could open what is published to it, and nobody added later could either. That is refused unless
    `retire_scope` says it is meant.

    What was published before stays encrypted to the old generation. A removed reader who kept a
    copy of the vault and their key can still open that; they cannot open anything encrypted to
    the new generation."""
    email = (email or "").strip().lower()
    rdoc, sdoc = readers.load(vault), scopekeys.load(vault)
    entry = readers.find(rdoc, email)
    if entry is None:
        raise UserError("no reader with email %s" % email)
    if is_legacy(vault):
        raise UserError("this vault lists readers in the earlier format and has no scope keys yet; run: "
                        "agentscan.py readers migrate")
    gone = paths.person_slug(email)
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    held = set(scope for scope in entry["scopes"] if scopekeys.generations(sdoc, scope))
    for past in sdoc["scopes"]:
        if vault.exists(layout.scope_key(scopekeys.slug(past["scope"]), past["generation"], gone)):
            held.add(past["scope"])
    for scope in _order(held):
        current = scopekeys.current(sdoc, scope)
        if current:
            _need(ring, scope, current["generation"], "remove a reader of it")
    retiring = _left_without_holder(vault, sdoc, ring, held, gone)
    if retiring and not retire_scope:
        first, rest = retiring[0], retiring[1:]
        raise UserError(
            "%s is the last reader of `%s`%s. Removing them retires %s: people stop encrypting to %s, nobody "
            "is left who can open what is already published to %s, and a reader added later cannot open it "
            "either. Once a new key exists, each person's next publish re-encrypts their files to it, and "
            "only then are they readable again.\nAdd the successor first (agentscan.py readers add --scope "
            "%s), then remove this reader. To retire the scope anyway, run this again with --retire-scope."
            % (email, first, " (and with it of %s)" % ", ".join("`%s`" % s for s in rest) if rest else "",
               "those keys" if rest else "the key", "them" if rest else "it", "them" if rest else "it", first))
    if retiring and not rotate_keys:
        raise UserError("--no-rotate cannot leave `%s` with a key nobody holds; drop --no-rotate (with "
                        "--retire-scope the scope is retired)" % retiring[0])
    now, actor, changed = jsonio.now_iso(), vault.actor(), set()
    for past in sdoc["scopes"]:
        scope, generation = past["scope"], past["generation"]
        if scope not in held:
            continue
        rel = layout.scope_key(scopekeys.slug(scope), generation, gone)
        if vault.exists(rel):
            vault.remove(rel)
            changed.add(rel)
        if ring.holds(scope, generation):
            secret = ring.secret(scope, generation)
            holders = scopekeys.verified_holders(vault, scope, generation, secret)
            if any(h["reader"] == gone for h in holders):
                changed.add(scopekeys.write_holders(vault, scope, generation, secret,
                                                    [h for h in holders if h["reader"] != gone]))
    rdoc = readers.remove(rdoc, email)
    rotated = []
    if rotate_keys:
        rotated = [_rotate(vault, sdoc, ring, scope, actor, now, changed)
                   for scope in _with_teams_under_all(vault, sdoc, held)]
    changed.add(readers.save(vault, rdoc))
    changed.add(scopekeys.save(vault, sdoc))
    return {"email": email, "held": _order(held), "rotated": rotated, "rotate": bool(rotate_keys),
            "retired": retiring, "changed": sorted(changed)}


@_staged
def recover(vault, scope, name, email, key):
    """Start a new generation of a scope whose current key nobody can open any more, held by the
    reader given. It needs no key, only push access, so it proves nothing about who ran it: the new
    generation is marked `recovered` and every person's tool stops until its owner confirms.

    Recovering `all` also starts a new generation of every team scope that only readers of `all`
    held (wrapped to the lost `all` key, with no reader of its own): that key is lost with it. A
    team scope that has a reader of its own keeps its key, which that reader still opens; its copy
    for the lost `all` key is removed, and the team reader brings it back under `all` with a
    rotation. Readers listed for a recovered scope lose that listing, because they hold no copy of
    the new key.
    What was encrypted to the lost generation stays unreadable; each person's next publish
    re-encrypts their own files from the plaintext on their machine."""
    wanted = readers.parse_scopes(scope)
    if len(wanted) != 1:
        raise UserError("recover one scope at a time: --scope all, or --scope TEAM")
    scope = wanted[0]
    email = (email or "").strip().lower()
    key = (key or "").strip()
    if not email:
        raise UserError("the new holder needs an email")
    if not agecrypt.is_public_key(key):
        raise UserError("not an age public key (expected age1...): %s" % key)
    if is_legacy(vault):
        raise UserError("this vault lists readers in the earlier format and has no scope keys yet; run: "
                        "agentscan.py readers migrate")
    rdoc, sdoc = readers.load(vault), scopekeys.load(vault)
    lost = scopekeys.current(sdoc, scope)
    if lost is None:
        raise UserError("scope `%s` has no current key, so there is nothing to recover; the next `agentscan.py "
                        "readers add --scope %s` creates one" % (scope, scope))
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    if ring.holds(scope, lost["generation"]):
        raise UserError("the reader key on this machine opens the current key of `%s`, so nothing is lost. Add "
                        "a reader with `agentscan.py readers add`, or replace the key with `agentscan.py "
                        "readers rotate --scope %s`." % (scope, scope))
    top = scopekeys.current(sdoc, ALL) if scope != ALL else None
    if top is not None and scopekeys.wrapped_to_all(vault, scope, lost["generation"]):
        raise UserError("a reader of `all` can still open or replace the key of `%s` (agentscan.py readers "
                        "rotate --scope %s, or readers add). Only when the `all` key itself is lost: recover "
                        "`all`, which also starts new generations for the team scopes held through it."
                        % (scope, scope))
    if top is not None:
        _may_create(ring, sdoc, scope)
    now, actor, changed, recovered = jsonio.now_iso(), vault.actor(), set(), []
    new_slug = paths.person_slug(email)
    teams, kept_teams = [], []
    for team in (_current_teams(sdoc) if scope == ALL else []):
        generation = scopekeys.current(sdoc, team)["generation"]
        if not scopekeys.wrapped_to_all(vault, team, generation):
            kept_teams.append(team)                      # was never held through `all`
        elif scopekeys.holder_slugs(vault, team, generation):
            kept_teams.append(team)                      # its own reader still opens it
            rel = layout.scope_all_key(scopekeys.slug(team), generation)
            vault.remove(rel)                            # the copy for the lost `all` key opens nothing now
            changed.add(rel)
        else:
            teams.append(team)                           # only readers of `all` held it: lost too
    listed_before = dict((name_, access_holders(vault, rdoc, name_, scopekeys.current(sdoc, name_)["generation"]))
                         for name_ in [scope] + teams)
    all_key = ""
    for name_ in [scope] + teams:
        old = scopekeys.current(sdoc, name_)
        old["retired"], old["lost"] = now, True
        fresh, secret = scopekeys.create(sdoc, name_, actor, now, successor=True)
        fresh["recovered"] = True
        scopekeys.endorse(sdoc, fresh, ring)      # nothing signs it: the key that could is the one that is lost
        generation = fresh["generation"]
        if name_ == scope:
            changed.add(scopekeys.wrap(vault, name_, generation, secret, new_slug, key))
            changed.add(scopekeys.write_holders(vault, name_, generation, secret, [{"reader": new_slug, "key": key}]))
            if scope == ALL:
                all_key = fresh["public_key"]
            elif top is not None:
                changed.add(scopekeys.wrap_to_all(vault, name_, generation, secret, top["public_key"]))
        else:
            changed.add(scopekeys.write_holders(vault, name_, generation, secret, []))
            changed.add(scopekeys.wrap_to_all(vault, name_, generation, secret, all_key))
        recovered.append({"scope": name_, "from_generation": old["generation"], "generation": generation})
    gone_scopes, dropped, kept = set([scope] + teams), [], []
    existing = readers.find(rdoc, email)
    for reader in rdoc["readers"]:
        if reader["email"] == email:
            continue
        lost_here = sorted(set(reader["scopes"]) & gone_scopes)
        left = [s for s in reader["scopes"] if s not in gone_scopes]
        if lost_here:
            dropped.append({"name": reader.get("name") or "", "email": reader["email"], "scopes": lost_here,
                            "removed_entry": not left})
        if left:
            kept.append(dict(reader, scopes=left))
    mine = [scope]
    if existing and existing["key"] == key:
        mine += [s for s in existing["scopes"] if s not in gone_scopes]
    elif existing:
        dropped.append({"name": existing.get("name") or "", "email": email,
                        "scopes": sorted(set(existing["scopes"]) - set([scope])), "removed_entry": False,
                        "key_replaced": True})
    rdoc = readers.upsert({"schema_version": 1, "readers": kept},
                          name if (name or "").strip() or not existing else existing["name"], email, key, mine)
    changed.add(readers.save(vault, rdoc))
    changed.add(scopekeys.save(vault, sdoc))
    apart = kept_teams
    return {"scope": scope, "holder": email, "recovered": recovered, "dropped": dropped,
            "holders_before": listed_before, "not_through_all": apart,
            "notes": [NOT_THROUGH_ALL % (team, team, team) for team in apart], "changed": sorted(changed)}


def access_holders(vault, rdoc, scope, generation):
    """Emails (or slugs, when unlisted) of whoever has a wrapped copy of one generation."""
    listed = dict((paths.person_slug(r["email"]), r["email"]) for r in rdoc["readers"])
    return [listed.get(s, s) for s in scopekeys.holder_slugs(vault, scope, generation)]
