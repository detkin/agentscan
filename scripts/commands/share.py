"""share build | show | publish."""

import json

import audit
import config
import jsonio
import output
import readers
import share
import store
import validate as gate
from errors import Blocked, UserError
from vault import layout, open_vault
from vault.base import Conflict


def build(args):
    result = share.build(args.period)
    lines = ["Built the shareable copy for %s in %s" % (result["person"], result["shared_dir"])]
    lines += ["  %s: %d record(s)" % (rel, n) for rel, n in sorted(result["files"].items())]
    lines += ["  removed %s" % rel for rel in result["removed"]]
    lines.append("Sensitive episodes held back: %d" % result["sensitive_held_back"])
    lines.append("Project and ticket names: %s" % ("included" if result["projects_shared"] else "left out"))
    lines.append("Next: agentscan.py validate, then agentscan.py share show")
    output.emit(args, result, lines)
    return 0


# ---------------------------------------------------------------- show

def _reader_view(reader):
    return {"name": reader.get("name") or "", "email": reader.get("email") or "", "scope": reader.get("scope")}


def _scope_text(scope):
    return scope if isinstance(scope, str) else ",".join(scope or [])


def _reader_lines(views):
    return ["  %s <%s> scope=%s" % (r["name"] or "?", r["email"], _scope_text(r["scope"])) for r in views]


def _require_shared():
    files = share.shared_files()
    if not [rel for rel in files if rel != layout.REL_STATUS]:
        raise UserError("nothing has been built under local/shared/; run: agentscan.py share build")
    return files


def _load(rel):
    text = share.read_shared(rel).decode("utf-8")
    return jsonio.loads_jsonl(text) if rel.endswith(".jsonl") else json.loads(text)


def _pairs(mapping):
    return ", ".join("%s=%s" % (k, mapping[k]) for k in sorted(mapping)) or "none"


def show(args):
    cfg = config.load()
    person = config.person(cfg)
    period = args.period
    files = _require_shared()

    def of(kind):
        return [rel for rel in files if share.kind_of(rel) == kind and (not period or period in rel)]

    try:
        episodes = [e for rel in of("episode") for e in _load(rel)]
        coverage = [c for rel in of("coverage") for c in _load(rel)]
        summaries = [_load(rel) for rel in of("summary")]
        inventory = _load(layout.REL_INVENTORY) if layout.REL_INVENTORY in files else None
    except ValueError as exc:
        raise UserError("a file under local/shared/ is not valid JSON (%s); run: agentscan.py share build" % exc)

    vault_view = {"configured": False, "type": "", "encrypted": False}
    who, pin_matches = [], None
    if (cfg.get("vault") or {}).get("type"):
        vault = open_vault(cfg)
        vault.sync()
        doc = readers.load(vault)
        who = [_reader_view(r) for r in readers.readers_for(doc, config.teams(cfg))]
        pin_matches = readers.pin_matches(doc, cfg)
        vault_view = {"configured": True, "type": vault.kind, "encrypted": bool(who)}

    result = {"person": person, "period": period or "", "episodes": episodes, "coverage": coverage,
              "summaries": summaries, "inventory": inventory, "sensitive_held_back": share.held_back(period),
              "projects_shared": share.projects_shared(cfg), "readers": who, "pin_matches": pin_matches,
              "vault": vault_view, "files": [rel for rel in files if not period or period in rel
                                             or "/" not in rel]}

    lines = ["What would be shared for %s%s" % (person, " (%s)" % period if period else ""), ""]
    lines.append("Episodes (%d):" % len(episodes))
    for e in episodes:
        lines.append("- %s  [%s | %s]" % (e.get("objective"), e.get("work_type"), e.get("activity")))
        lines.append("    %s" % e.get("summary"))
        lines.append("    %s, %s; started %s; %s active min, %s prompts, %s tool calls, %s tokens, %s sub-agents"
                     % (e.get("source"), ", ".join(e.get("models") or []) or "no model recorded", e.get("started"),
                        e.get("active_minutes"), e.get("prompts"), e.get("tool_calls"), e.get("tokens"),
                        e.get("subagents")))
        lines.append("    work: %s; signals: %s; skills: %s; MCP servers: %s"
                     % (_pairs(e.get("work_mix") or {}), _pairs(e.get("signals") or {}),
                        ", ".join(e.get("skills") or []) or "none", ", ".join(e.get("mcp_servers") or []) or "none"))
        if e.get("project") or e.get("ticket"):
            lines.append("    project: %s; ticket: %s" % (e.get("project") or "-", e.get("ticket") or "-"))
    for s in summaries:
        lines += ["", "Summary %s:" % s.get("period")]
        lines.append("  totals: %s" % _pairs(s.get("totals") or {}))
        lines.append("  held back as private (counts only): %s" % _pairs(s.get("private") or {}))
        lines.append("  habits: %s" % _pairs(s.get("habits") or {}))
        lines.append("  work mix: %s" % _pairs(s.get("work_mix") or {}))
        for row in s.get("sources") or []:
            lines.append("  source %s: %s" % (row.get("source"), _pairs(dict((k, v) for k, v in row.items()
                                                                           if k != "source"))))
        for row in s.get("work_types") or []:
            lines.append("  work type %s: %s episodes, %s tool calls, %s active min"
                         % (row.get("label"), row.get("episodes"), row.get("tool_calls"), row.get("active_minutes")))
        for row in s.get("task_types") or []:
            lines.append("  activity %s: %s episodes, %s tool calls, %s active min"
                         % (row.get("activity"), row.get("episodes"), row.get("tool_calls"),
                            row.get("active_minutes")))
        for row in s.get("augmentations") or []:
            lines.append("  %s %s: %s calls in %s sessions" % (row.get("kind"), row.get("name"), row.get("calls"),
                                                             row.get("sessions")))
        narrative = s.get("narrative") or {}
        for row in narrative.get("workflows") or []:
            lines.append("  workflow: %s (%s episodes): %s" % (row.get("title"), row.get("episodes"),
                                                             row.get("description")))
        for row in narrative.get("patterns") or []:
            lines.append("  pattern: %s: %s" % (row.get("name"), row.get("evidence")))
        for row in narrative.get("try_next") or []:
            lines.append("  try next: %s: %s" % (row.get("title"), row.get("why")))
    lines += ["", "Scan windows (%d):" % len(coverage)]
    for c in coverage:
        lines.append("  %s: %s to %s, %s sessions (%s automated)" % (c.get("source"), c.get("captured_start"),
                                                                    c.get("captured_end"), c.get("sessions"),
                                                                    c.get("automated_sessions")))
    if inventory is not None:
        lines += ["", "Inventory (names only):"]
        for key in ("skills", "commands", "mcp_servers"):
            for tool in sorted(inventory.get(key) or {}):
                lines.append("  %s (%s): %s" % (key, tool, ", ".join(inventory[key][tool]) or "none"))
        lines.append("  agents: %s" % (", ".join(inventory.get("agents") or []) or "none"))
    lines += ["", "Sensitive episodes held back (never shared, count only): %d" % result["sensitive_held_back"],
              "Project and ticket names: %s" % ("included" if result["projects_shared"] else "left out"), ""]
    if not vault_view["configured"]:
        lines.append("No vault is configured, so there are no readers yet.")
    elif who:
        lines.append("Readers who will be able to open this (%d):" % len(who))
        lines += _reader_lines(who)
    elif vault_view["type"] == "path":
        lines.append("No reader covers you. In this folder vault the files are stored unencrypted: anyone who "
                     "can open the folder can read them.")
    else:
        lines.append("No reader covers you, so a publish to this vault will be refused.")
    if pin_matches is False:
        lines.append("The vault's readers list is not the one you confirmed. A publish will stop until you "
                     "review it (agentscan.py readers list) and confirm.")
    lines.append("Everyone with access to the vault can also see, unencrypted: that you published, when, "
                 "which months, and the number and size of your files.")
    output.emit(args, result, lines)
    return 0


# ---------------------------------------------------------------- publish

def _publish_once(cfg, person):
    vault = open_vault(cfg)
    vault.sync()
    if not vault.exists(layout.MANIFEST):
        raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    doc = readers.load(vault)
    readers.check_pin(doc, cfg)

    findings, _ = gate.check()
    if findings:
        shown = ["  " + gate.describe(f) for f in findings[:20]]
        if len(findings) > 20:
            shown.append("  ... and %d more" % (len(findings) - 20))
        raise Blocked("the privacy gate found %d problem(s); nothing was written.\n%s\n"
                      "Run: agentscan.py validate" % (len(findings), "\n".join(shown)))

    plain = share.publishable_files()
    if not plain:
        raise UserError("nothing has been built under local/shared/; run: agentscan.py share build")
    covering = readers.readers_for(doc, config.teams(cfg))
    if not covering and (vault.kind != "path" or doc.get("readers")):
        raise UserError("no reader in the vault covers you, so there is nobody to encrypt to; a vault owner "
                        "has to add a reader first (agentscan.py readers add)")

    state = share.read_state()
    if state["vault"] != vault.url or state["person"] != person:
        state = dict(state, files={}, readers_fingerprint="", last_published="")
    fingerprint = readers.fingerprint(doc)
    first = not state["files"]
    full = not first and state["readers_fingerprint"] != fingerprint
    hashes = dict((rel, share.sha256(data)) for rel, data in plain.items())

    def in_vault(rel):
        return (vault.exists(layout.person_file(person, rel, encrypt=True))
                or vault.exists(layout.person_file(person, rel, encrypt=False)))

    to_write = sorted(rel for rel in plain if full or state["files"].get(rel) != hashes[rel] or not in_vault(rel))
    to_remove = sorted(rel for rel in state["files"] if rel not in plain)
    periods = share.status_periods()
    result = {"person": person, "written": [], "removed": [], "files_written": 0, "files_removed": 0,
              "reencrypted_all": bool(full and to_write), "encrypted": bool(covering), "committed": False,
              "periods": periods, "last_published": state["last_published"],
              "readers": [_reader_view(r) for r in covering]}
    if not to_write and not to_remove:
        return result

    changed = set()
    for rel in to_write:
        written = store.write_person_file(vault, cfg, rel, plain[rel], check_pin=False)
        result["written"].append(written)
        changed.update((layout.encrypted(written), layout.clear(written)))
    for rel in to_remove:
        gone = store.remove_person_file(vault, cfg, rel)
        result["removed"].append(layout.person_file(person, rel, encrypt=bool(covering)))
        changed.update(gone)
    now = jsonio.now_iso()
    changed.add(store.write_status(vault, cfg, periods, now))
    changed.add(audit.append(vault, "share.publish", person, {"files": len(to_write), "periods": periods}, ts=now))
    vault.commit("chore: share.publish %s" % person, sorted(changed))

    share.write_status(person, now)
    jsonio.write_json(share.state_file(), {"version": share.STATE_VERSION, "vault": vault.url, "person": person,
                                           "readers_fingerprint": fingerprint, "last_published": now,
                                           "files": hashes})
    result.update(files_written=len(to_write), files_removed=len(to_remove), committed=True, last_published=now)
    return result


def publish(args):
    if not args.yes:
        raise UserError("refusing to publish without --yes. Show the user the output of `agentscan.py share "
                        "show` first, and pass --yes only after they have read it and said yes.")
    cfg = config.load()
    person = config.person(cfg)
    config.vault_settings(cfg)
    try:
        result = _publish_once(cfg, person)
    except Conflict:
        result = _publish_once(cfg, person)
    if not result["committed"]:
        lines = ["Nothing to publish: the vault already holds everything in local/shared/."]
    else:
        lines = ["Published %d file(s) for %s, removed %d." % (result["files_written"], person,
                                                              result["files_removed"])]
        lines += ["  wrote %s" % rel for rel in result["written"]]
        lines += ["  removed %s" % rel for rel in result["removed"]]
        if result["reencrypted_all"]:
            lines.append("The readers list changed since your last publish, so every file was re-encrypted.")
    if result["readers"]:
        lines.append("Readers who can open your files:")
        lines += _reader_lines(result["readers"])
    else:
        lines.append("No readers: the files are stored unencrypted in this folder vault.")
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("share", help="build, review and publish the shareable copy")
    inner = parser.add_subparsers(dest="share_command")
    p_build = inner.add_parser("build", help="write the shareable plaintext to local/shared/")
    p_build.add_argument("--period", help="only this month (YYYY-MM)")
    output.add_json_flag(p_build)
    p_build.set_defaults(func=build)
    p_show = inner.add_parser("show", help="print exactly what would be shared and who can open it")
    p_show.add_argument("--period", help="only this month (YYYY-MM)")
    output.add_json_flag(p_show)
    p_show.set_defaults(func=show)
    p_publish = inner.add_parser("publish", help="validate, encrypt, write to the vault, commit, audit")
    p_publish.add_argument("--yes", action="store_true", help="the user has read `share show` and agreed")
    output.add_json_flag(p_publish)
    p_publish.set_defaults(func=publish)
    parser.set_defaults(func=lambda args: parser.print_help() or 0)
