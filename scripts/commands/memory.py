"""memory add | list | forget: durable facts readers keep about the org, a team or a person."""

import memory
import output
import query


def add(args):
    result = memory.add(args.subject_type, args.subject, args.fact, args.source)
    fact = result["fact"]
    output.emit(args, result, "Remembered %s (%s %s): %s" % (fact["id"], fact["subject_type"],
                                                              fact["subject"] or "-", fact["fact"]))
    return 0


def list_(args):
    facts = memory.listing(args.subject_type, args.subject, include_deleted=args.all)
    output.emit(args, {"facts": facts},
                query.table(facts, ["id", "subject_type", "subject", "fact", "source", "created", "created_by"]))
    return 0


def forget(args):
    result = memory.forget(args.id)
    output.emit(args, result, "Forgot %s" % result["fact"]["id"])
    return 0


def register(sub):
    parser = sub.add_parser("memory", help="reader: durable facts (encrypted in the vault)")
    inner = parser.add_subparsers(dest="memory_command")
    p_add = inner.add_parser("add", help="remember a fact")
    p_add.add_argument("--subject-type", dest="subject_type", choices=memory.SUBJECT_TYPES, required=True)
    p_add.add_argument("--subject", default="", help="team name, or a person's slug or email; optional for org")
    p_add.add_argument("--fact", required=True)
    p_add.add_argument("--source", default="chat", help="where the fact came from (default: chat)")
    output.add_json_flag(p_add)
    p_add.set_defaults(func=add)
    p_list = inner.add_parser("list", help="current facts")
    p_list.add_argument("--subject-type", dest="subject_type", choices=memory.SUBJECT_TYPES)
    p_list.add_argument("--subject")
    p_list.add_argument("--all", action="store_true", help="include forgotten facts")
    output.add_json_flag(p_list)
    p_list.set_defaults(func=list_, subject_type=None, subject=None, all=False)
    p_forget = inner.add_parser("forget", help="mark a fact as forgotten")
    p_forget.add_argument("id")
    output.add_json_flag(p_forget)
    p_forget.set_defaults(func=forget)
    output.add_json_flag(parser)
    parser.set_defaults(func=list_, subject_type=None, subject=None, all=False)
