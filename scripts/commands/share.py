"""share build | show | publish."""

import json

import access
import config
import jsonio
import notices
import output
import publish as publish_mod
import share
import shareview
from errors import UserError
from vault import layout, open_vault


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

def _require_shared():
    files = share.shared_files()
    if not [rel for rel in files if rel != layout.REL_STATUS]:
        raise UserError("nothing has been built under local/shared/; run: agentscan.py share build")
    return files


def _load(rel):
    text = share.read_shared(rel).decode("utf-8")
    return jsonio.loads_jsonl(text) if rel.endswith(".jsonl") else json.loads(text)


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
    who, pin_matches, pin, reader_changes, pin_changes, scopes, unlisted = [], None, "", [], [], [], []
    policy, problem = "", ""
    if (cfg.get("vault") or {}).get("type"):
        vault = open_vault(cfg)
        vault.sync()
        # This is the person looking: record what changed, then show it and take it off the list.
        found = access.review(vault, cfg, record=True)
        who, scopes, unlisted = found["readers"], found["encrypt_set"], found["unlisted_holders"]
        pin, pin_changes = found["state"], found["changes"]
        pin_matches = pin in (access.MATCH, access.ACCEPTED)
        reader_changes = access.pending()
        notices.clear(notices.READERS_CHANGED)
        vault_view = {"configured": True, "type": vault.kind, "encrypted": bool(scopes)}
        policy, problem = found["policy"], access.no_recipient_error(found, vault)

    projects = shareview.projects_view(cfg)
    result = {"person": person, "period": period or "", "episodes": episodes, "coverage": coverage,
              "summaries": summaries, "inventory": inventory, "sensitive_held_back": share.held_back(period),
              "projects_shared": projects["shared"], "projects": projects, "readers": who,
              "pin_matches": pin_matches, "pin": pin, "pin_changes": pin_changes, "scopes": scopes,
              "reader_changes": reader_changes, "unlisted_holders": unlisted, "vault": vault_view,
              "readers_changes_policy": policy, "publish_problem": problem,
              "totals": shareview.totals(episodes, summaries),
              "automatic_sharing": bool(config.auto(cfg)["enabled"] and config.auto(cfg)["share"]),
              "files": [rel for rel in files if not period or period in rel or "/" not in rel]}
    if args.since_last_publish:
        result["changes"] = shareview.changes()
        last = result["changes"]["last_published"]
        lines = ["What changed for %s since %s" % (person, "the last publish (%s)" % last if last
                                                    else "nothing was published yet: everything is new"), ""]
        lines += shareview.changes_lines(result["changes"])
        lines += [""] + shareview.audience_lines(result) + [""] + shareview.private_lines(result)
        lines += ["", "See everything that is shared, not only the changes: agentscan.py share show"]
    else:
        lines = shareview.show_lines(result)
    if result["automatic_sharing"]:
        lines += ["", "Automatic sharing is on: this is published without asking each time, after the same "
                      "privacy gate. Turn it off with: agentscan.py auto disable"]
    output.emit(args, result, lines)
    return 0


# ---------------------------------------------------------------- publish

def publish(args):
    if not args.yes:
        raise UserError("refusing to publish without --yes. Show the user the output of `agentscan.py share "
                        "show` first, and pass --yes only after they have read it and said yes.")
    result = publish_mod.publish(publish_mod.INTERACTIVE)
    person = result["person"]
    if not result["committed"]:
        lines = ["Nothing to publish: the vault already holds everything in local/shared/."]
    else:
        lines = ["Published %d file(s) for %s, removed %d." % (result["files_written"], person,
                                                              result["files_removed"])]
        lines += ["  wrote %s" % rel for rel in result["written"]]
        lines += ["  removed %s" % rel for rel in result["removed"]]
        if result["reencrypted_all"]:
            lines.append("The keys your files are encrypted to changed since your last publish, so every file "
                         "was re-encrypted.")
    if result["readers"]:
        lines.append("Readers who can open your files:")
        lines += shareview.reader_lines(result["readers"])
    else:
        lines.append("No readers: the files are stored unencrypted in this folder vault.")
    if result["reader_changes"]:
        lines.append("Since you last looked:")
        lines += ["  " + access.event_text(event) for event in result["reader_changes"]]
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
    p_show.add_argument("--since-last-publish", dest="since_last_publish", action="store_true",
                        help="only what changed since the last publish")
    output.add_json_flag(p_show)
    p_show.set_defaults(func=show)
    p_publish = inner.add_parser("publish", help="validate, encrypt, write to the vault, commit, audit")
    p_publish.add_argument("--yes", action="store_true", help="the user has read `share show` and agreed")
    output.add_json_flag(p_publish)
    p_publish.set_defaults(func=publish)
    parser.set_defaults(func=lambda args: parser.print_help() or 0)
