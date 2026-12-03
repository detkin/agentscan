"""config show | config set: identity and preferences."""

import config
import output
import paths
import teams as team_names
from errors import UserError

_ON = ("on", "true", "yes", "1")
_OFF = ("off", "false", "no", "0")


def _view(cfg):
    doc = dict(cfg)
    doc.pop("salt", None)      # stays in the file; it has no business in output a person may paste somewhere
    doc["person"] = paths.person_slug((cfg.get("identity") or {}).get("email"))
    doc["path"] = paths.config_file()
    return doc


def _lines(cfg):
    ident = cfg.get("identity") or {}
    vault = cfg.get("vault") or {}
    return [
        "config:   %s" % paths.config_file(),
        "email:    %s" % (ident.get("email") or "(not set)"),
        "name:     %s" % (ident.get("name") or "(not set)"),
        "role:     %s" % (ident.get("role") or "(not set)"),
        "teams:    %s" % (", ".join(ident.get("teams") or []) or "(none)"),
        "person:   %s" % (paths.person_slug(ident.get("email")) or "(not set)"),
        "vault:    %s" % ("%s %s" % (vault.get("type"), vault.get("url")) if vault.get("type") else "(none)"),
        "share project names: %s" % ("on" if (cfg.get("share") or {}).get("projects") else "off"),
        "pinned scope keys: %s" % (", ".join("%s (generation %d)" % (e["scope"], e["generation"])
                                                for e in cfg.get("pinned_scopes") or []) or "(none)"),
    ]


def _renamed_view(cfg, pairs):
    doc = _view(cfg)
    doc["team_renames"] = [{"typed": a, "stored": b} for a, b in pairs]
    return doc


def show(args):
    cfg = config.load()
    pairs = list(config.TEAM_RENAMES)
    output.emit(args, _renamed_view(cfg, pairs), _lines(cfg) + team_names.rename_lines(pairs))
    return 0


def set_(args):
    cfg = config.load()
    ident = cfg["identity"]
    changed, renamed = False, []
    if args.email is not None:
        email = args.email.strip().lower()
        if "@" not in email or not paths.person_slug(email):
            raise UserError("not an email address: %s" % args.email)
        if ident.get("email") and ident["email"] != email and (cfg.get("vault") or {}).get("type"):
            raise UserError("the email names your folder in the vault (%s); it cannot change after a vault "
                            "is configured" % paths.person_slug(ident["email"]))
        ident["email"] = email
        changed = True
    if args.name is not None:
        ident["name"] = args.name.strip()
        changed = True
    if args.role is not None:
        ident["role"] = args.role.strip()
        changed = True
    if args.team is not None:
        teams = []
        for group in args.team:
            for chunk in group:
                teams += [t.strip() for t in chunk.split(",") if t.strip()]
        kept = [team_names.normalize(t) for t in teams]
        renamed = sorted(set(team_names.renames(teams, kept)))
        ident["teams"] = sorted(set(kept))
        changed = True
    if args.share_projects is not None:
        value = args.share_projects.lower()
        if value not in _ON + _OFF:
            raise UserError("--share-projects takes on or off")
        cfg["share"]["projects"] = value in _ON
        changed = True
    if not changed:
        raise UserError("nothing to set; use --email, --name, --role, --team or --share-projects")
    config.save(cfg)
    output.emit(args, _renamed_view(cfg, renamed), _lines(cfg) + team_names.rename_lines(renamed))
    return 0


def register(sub):
    parser = sub.add_parser("config", help="identity and preferences")
    inner = parser.add_subparsers(dest="config_command")
    p_show = inner.add_parser("show", help="print the config")
    output.add_json_flag(p_show)
    p_show.set_defaults(func=show)
    p_set = inner.add_parser("set", help="set identity and preferences")
    p_set.add_argument("--email")
    p_set.add_argument("--name")
    p_set.add_argument("--role")
    p_set.add_argument("--team", action="append", nargs="+", metavar="T",
                       help="the teams you are on, e.g. --team platform web (replaces the current list). Names are "
                            "stored lowercase with `-` for spaces, so `Data Platform` is `data-platform`")
    p_set.add_argument("--share-projects", metavar="on|off",
                       help="include project and ticket names in what you share (default off)")
    output.add_json_flag(p_set)
    p_set.set_defaults(func=set_)
    output.add_json_flag(parser)
    parser.set_defaults(func=show)
