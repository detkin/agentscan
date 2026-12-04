"""sync: pull the vault and decrypt what the reader key opens into cache/reader/."""

import output
import paths
import reader


def sync(args):
    index = reader.sync()
    result = {"synced_at": index["synced_at"], "vault": index["vault"], "org": index["org"],
              "reader_key": index["reader_key"], "scope_keys": index.get("scope_keys") or [],
              "counts": index["counts"],
              "people": [dict((k, p[k]) for k in ("person", "name", "email", "role", "teams", "state", "periods",
                                                  "last_published")) for p in index["people"]],
              "shared": index["shared"], "files": index["files"], "cache": paths.reader_cache()}
    if index.get("note"):
        result["note"] = index["note"]
    counts = index["counts"]
    lines = ["Synced %s (%s): %d published, %d unreadable, %d missing, %d readers who do not publish"
             % (index["org"], index["vault"]["type"], counts[reader.PUBLISHED], counts[reader.UNREADABLE],
                counts[reader.MISSING], counts[reader.READERS])]
    lines += ["  %-28s %-10s last %s periods %s" % (p["person"], p["state"], p["last_published"] or "-",
                                                    ",".join(p["periods"]) or "-") for p in index["people"]]
    shared = index["shared"]
    lines.append("Reports %d, trend files %d, facts %s" % (len(shared["reports"]), len(shared["trends"]),
                                                            shared["facts"]))
    if index["reader_key"]:
        lines.append("Files decrypted: %d; unchanged since the last sync: %d"
                     % (index["files"]["decrypted"], index["files"]["reused"]))
        held = ", ".join("%s (generation %d)" % (k["scope"], k["generation"]) for k in result["scope_keys"])
        lines.append("Your reader key holds: %s" % (held or "no scope key; a reader of the scope has to add you "
                                                            "(agentscan.py readers add)"))
    if index.get("note"):
        lines.append(index["note"])
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("sync", help="reader: pull the vault and decrypt what your key opens")
    output.add_json_flag(parser)
    parser.set_defaults(func=sync)
