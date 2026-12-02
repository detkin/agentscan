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
        stage = _Staged(vault)
        result = function(stage, *args, **kwargs)
        result["changed"] = stage.apply()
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
    raise UserError("only a current reader of `%s` can %s (%s). Ask someone who reads `%s`, or `all`, to run "
                    "this command." % (scope, what, why, scope))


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
    for scope in wanted:
        entry, secret = scopekeys.create(sdoc, scope, actor, now)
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
    now, actor = jsonio.now_iso(), vault.actor()
    created, granted, notes = [], [], []
    for scope_name in _order(wanted):
        entry = scopekeys.current(sdoc, scope_name)
        if entry is None:
            _may_create(ring, sdoc, scope_name)
            entry, secret = scopekeys.create(sdoc, scope_name, actor, now)
            generation = entry["generation"]
            ring.add(scope_name, generation, secret)
            changed.add(scopekeys.wrap(vault, scope_name, generation, secret, new_slug, key))
            changed.add(scopekeys.write_holders(vault, scope_name, generation, secret,
                                                [{"reader": new_slug, "key": key}]))
            top = scopekeys.current(sdoc, ALL)
            if scope_name != ALL and top:
                changed.add(scopekeys.wrap_to_all(vault, scope_name, generation, secret, top["public_key"]))
            if scope_name == ALL:
                # Team scopes made before `all` existed: wrap the ones the caller holds to the new key.
                for (team, team_generation), team_secret in sorted(ring.secrets.items()):
                    if team != ALL and not scopekeys.wrapped_to_all(vault, team, team_generation):
                        changed.add(scopekeys.wrap_to_all(vault, team, team_generation, team_secret,
                                                          entry["public_key"]))
            created.append({"scope": scope_name, "generation": generation})
            if new_slug not in ring.slugs and not (scope_name != ALL and top):
                notes.append("Scope `%s` is new and its key is wrapped to %s only: you do not hold it, so only "
                             "%s%s can add further readers to it." % (
                                 scope_name, email, email,
                                 " and readers of `all`" if scope_name != ALL and top else ""))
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
        changed.add(scopekeys.write_holders(vault, name, entry["generation"], secret, []))
        changed.add(scopekeys.wrap_to_all(vault, name, entry["generation"], secret, top["public_key"]))
        created.append({"scope": name, "generation": entry["generation"]})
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
    fresh, secret = scopekeys.create(sdoc, scope, actor, now)
    generation = fresh["generation"]
    ring.add(scope, generation, secret)
    for holder in holders:
        changed.add(scopekeys.wrap(vault, scope, generation, secret, holder["reader"], holder["key"]))
    changed.add(scopekeys.write_holders(vault, scope, generation, secret, holders))
    if top:
        changed.add(scopekeys.wrap_to_all(vault, scope, generation, secret, top["public_key"]))
    return {"scope": scope, "from_generation": entry["generation"], "generation": generation, "retired": False,
            "holders": [h["reader"] for h in holders]}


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


@_staged
def remove(vault, email, rotate_keys=True):
    """Remove a reader: their entry, their wrapped copies, and (unless `rotate_keys` is off) the keys
    they held, which get a new generation wrapped to the readers who remain.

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
            "changed": sorted(changed)}
