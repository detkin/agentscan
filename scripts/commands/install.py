"""install | install status | uninstall | root: the user-level pieces around an installed app directory.

`install.sh` puts the code in place and runs `install`. Nothing here reads or writes the data root,
except `uninstall --purge-data`, which deletes it after a second, explicit flag.
"""

import install as installer
import output
from errors import UserError

VERBS = {"create": "created", "update": "updated", "unchanged": "already in place", "kept": "kept",
         "skipped": "NOT touched"}


def _link_lines(result, dry_run):
    lines = []
    for row in result["links"]:
        verb = VERBS.get(row["action"], row["action"])
        if dry_run and row["action"] in ("create", "update"):
            verb = "would be " + verb
        serves = " (for %s)" % ", ".join(row["serves"]) if row.get("serves") else ""
        lines.append("  %s %s: %s%s" % (row["method"], verb, row["path"], serves))
        if row.get("note"):
            lines.append("      " + row["note"])
    missing = [person["label"] for person in result["agents"] if not person["present"]]
    if not result["links"]:
        lines.append("  none: no coding agent this installer knows was found on this machine")
    if missing:
        lines.append("  not installed, so nothing was written for: %s" % ", ".join(missing))
    return lines


def _path_lines(view, change=None):
    if change and change["action"] != "unchanged":
        return ["  added one line to %s:" % change["file"], "      " + change["line"],
                "  Open a new terminal for it to take effect. `agentscan uninstall` removes that line."]
    if view["on_path"]:
        return ["  %s is on your PATH." % view["folder"]]
    if view["added"]:
        return ["  %s is not on PATH in this shell; the line is in %s, so a new terminal has it."
                % (view["folder"], view["entry"]["file"])]
    return ["  %s is not on your PATH. Add this line to %s (%s):" % (view["folder"], view["profile"], view["shell"]),
            "      " + view["line"],
            "  or let the installer add exactly that line: %s %s install --add-to-path"
            % (installer.interpreter(), installer.apppaths.cli())]


def _binary_lines(rows):
    missing = [row for row in rows if not row["found"]]
    old = [row for row in rows if row["found"] and row.get("problem")]
    if not missing and not old:
        return ["  age and ssh-keygen are installed (needed for team vaults only)."]
    return (["  %s is not installed. It is needed for team vaults only, and nothing was installed for you: %s"
             % (row["binary"], row["install"]) for row in missing]
            + ["  %s. Nothing was installed for you." % row["problem"] for row in old])


def install(args):
    if args.refresh:
        result = installer.refresh()
        if result is None:
            raise UserError("no install is recorded for this copy, so there is nothing to refresh")
        changed = [row for row in result["links"] if row["action"] in ("create", "update")]
        output.emit(args, result, ["Refreshed: %s" % (", ".join(row["path"] for row in changed) or "nothing changed")])
        return 0
    only = [name.strip() for name in (args.agents or "").split(",") if name.strip()] or None
    result = installer.install(dry_run=args.dry_run, no_path=args.no_path, only=only,
                               add_to_path=args.add_to_path, copy=args.copy, ref=args.ref, here=args.here)
    dry = args.dry_run
    lines = ["Dry run. Nothing was written." if dry else "Installed agentscan.",
             "App: %s (%s, commit %s)" % (result["app"], result["ref"] or "no branch",
                                          (result["commit"] or "unknown")[:7]),
             "", "The skill, at user level:"] + _link_lines(result, dry)
    launcher = result["launcher"]
    lines += ["", "The `agentscan` command:"]
    if launcher is None:
        lines.append("  not installed (--no-path). Run the tool as: python3 %s" % installer.apppaths.cli())
    else:
        verb = VERBS[launcher["action"]]
        lines.append("  %s: %s" % ("would be " + verb if dry and launcher["action"] != "unchanged" else verb,
                                   launcher["path"]))
        if launcher.get("note"):
            lines.append("      " + launcher["note"])
        lines += _path_lines(result["path"], result["path_change"])
    lines += ["", "Optional:"] + _binary_lines(result["binaries"])
    lines += [""] + result["notes"] if result["notes"] else []
    if not dry:
        lines += ["", "Record of what was created: %s" % result["state_file"],
                  "Next: open your coding agent in any project and run the setup mode (/agentscan setup).",
                  "Update with `agentscan update apply`; remove with `agentscan uninstall`."]
    output.emit(args, result, lines)
    return 0


def status(args):
    result = installer.status()
    lines = ["agentscan at %s (%s, commit %s)" % (result["app"], result["ref"] or "no branch",
                                                 (result["commit"] or "unknown")[:7])]
    if not result["installed"]:
        lines.append("Not installed from this copy: no record at %s. This is a plain checkout%s."
                     % (result["state_file"], "" if result["stable"] else " in a plugin cache"))
    else:
        lines.append("Installed %s, last refreshed %s." % (result["installed_at"], result["updated_at"]))
    if result["unstable_reason"]:
        lines.append("Not a stable home for hooks: %s." % result["unstable_reason"])
    lines.append("Launcher: %s (%s)" % (result["launcher"]["path"], result["launcher"]["state"]))
    lines += _path_lines(result["path"]) if result["launcher"]["state"] == installer.OK else []
    lines.append("The skill, per coding agent:")
    where = dict((row["id"], row["path"]) for row in result["links"])
    for person in result["agents"]:
        via = ", ".join(where.get(name, name) for name in person["via"])
        lines.append("  %-20s %s%s" % (person["label"], person["state"], " (%s)" % via if via else ""))
    for row in result["links"]:
        if row["state"] == installer.FOREIGN:
            lines.append("  %s holds an `agentscan` skill this installer did not create; it is left alone" % row["path"])
    if not result["auto"]:
        lines.append("Hooks and scheduled job: none installed.")
    else:
        lines.append("Hooks and scheduled job:")
        lines += ["  %s: %s (%s)" % (row["where"], row["script"], "this app" if row["here"] else "ANOTHER copy")
                  for row in result["auto"]]
    lines += result["notes"]
    output.emit(args, result, lines)
    return 0


def uninstall(args):
    result = installer.uninstall(dry_run=args.dry_run, purge_data=args.purge_data,
                                 yes_delete=args.yes_delete_my_data, with_auto=args.with_auto)
    dry = args.dry_run
    lines = ["Dry run. Nothing was removed." if dry else "Uninstalled."]
    lines += ["  %s: %s" % ("would remove" if dry else "removed", path) for path in result["removed"]]
    lines += ["  left alone: %s (%s)" % (row["path"], row["why"]) for row in result["left"]]
    line = result["path_line"]
    if line:
        lines.append("  %s the PATH line in %s" % (("would remove" if dry else "removed") if line["removed"]
                                                   else "did not find", line["file"]))
    if result["auto"]:
        lines.append("  turned automatic mode off and removed its hooks and scheduled entry")
    if result["hooks_remaining"]:
        lines.append("  hooks or a scheduled job still run this install; the real run stops until you run "
                     "`agentscan auto disable` or pass --with-auto")
    if result["data"]["purged"]:
        lines.append("  deleted the data root %s" % result["data"]["path"])
    else:
        lines.append("  your data root was not touched: %s" % result["data"]["path"])
    lines.append(result["app_note"])
    output.emit(args, result, lines)
    return 0


def root(args):
    result = installer.root_view()
    output.emit(args, result, [result["root"]] + ([result["hint"]] if result["hint"] else []))
    return 0


def register(sub):
    parser = sub.add_parser("install", help="link the skill for every coding agent and add the `agentscan` command")
    inner = parser.add_subparsers(dest="install_command")
    p_status = inner.add_parser("status", help="the app, the launcher, PATH, each agent's skill entry, the hooks")
    output.add_json_flag(p_status)
    p_status.set_defaults(func=status)
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", help="print what would be created and change nothing")
    parser.add_argument("--no-path", dest="no_path", action="store_true",
                        help="do not install the launcher and say nothing about PATH")
    parser.add_argument("--add-to-path", dest="add_to_path", action="store_true",
                        help="append one marked line to your shell's profile so the launcher is on PATH")
    parser.add_argument("--agents", metavar="A,B", help="only these coding agents (default: every one found)")
    parser.add_argument("--copy", action="store_true",
                        help="copy the skill everywhere, for a coding agent that does not follow links")
    parser.add_argument("--here", action="store_true",
                        help="use the checkout this runs from as the app directory (install.sh passes it)")
    parser.add_argument("--refresh", action="store_true",
                        help="redo the links and the launcher with the choices of the last install "
                             "(what `update apply` runs)")
    parser.add_argument("--ref", metavar="REF", help="the branch or tag the installer checked out (recorded only)")
    output.add_json_flag(parser)
    parser.set_defaults(func=install)

    # No abbreviations here: `--yes` must not stand in for the full confirmation flag.
    p_un = sub.add_parser("uninstall", help="remove exactly what `install` created; your data stays",
                          allow_abbrev=False)
    p_un.add_argument("--dry-run", dest="dry_run", action="store_true", help="print what would be removed")
    p_un.add_argument("--with-auto", dest="with_auto", action="store_true",
                      help="also turn automatic mode off and remove the hooks and the scheduled entry")
    p_un.add_argument("--purge-data", dest="purge_data", action="store_true",
                      help="also delete your data root; needs --yes-delete-my-data")
    p_un.add_argument("--yes-delete-my-data", dest="yes_delete_my_data", action="store_true",
                      help="the confirmation --purge-data asks for")
    output.add_json_flag(p_un)
    p_un.set_defaults(func=uninstall)

    p_root = sub.add_parser("root", help="print the directory the router skill should use as its project root")
    output.add_json_flag(p_root)
    p_root.set_defaults(func=root)
