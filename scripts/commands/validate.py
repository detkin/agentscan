"""validate: the privacy gate over local/shared/."""

import output
import validate as gate
from errors import UserError


def run(args):
    findings, files = gate.check()
    if not files:
        raise UserError("nothing to validate under local/shared/; run: agentscan.py share build")
    doc = {"ok": not findings, "files_checked": len(files), "findings": findings}
    if findings:
        lines = ["blocked: %d finding(s) in %d file(s) checked. Nothing may be published." %
                 (len(findings), len(files))]
        lines += ["  " + gate.describe(f) for f in findings]
        lines.append("Fix the local analysis the line came from, then run share build and validate again.")
        output.emit(args, doc, lines)
        return 2
    output.emit(args, doc, "ok: %d file(s) checked, no findings" % len(files))
    return 0


def register(sub):
    parser = sub.add_parser("validate", help="schema and privacy gate over local/shared/")
    output.add_json_flag(parser)
    parser.set_defaults(func=run)
