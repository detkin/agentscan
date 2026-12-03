"""Cline, Roo Code, and older Kilo Code builds: VS Code extensions that keep one folder per task,
User/globalStorage/<extension id>/tasks/<task id>/ui_messages.json, in whichever editor they
were installed (VS Code, Cursor, Windsurf, Kiro, VSCodium). The Cline CLI uses ~/.cline/data/tasks.

ui_messages.json is a list of {ts, type: say|ask, say|ask: <subtype>, text}. The first
say:text is the task; say:user_feedback is a later prompt; tool use arrives as ask|say "tool"
(text is JSON with a "tool" key), "command" (text is the shell command) or "use_mcp_server".

Roo Code's orchestrator starts subtasks in task folders of their own; a subtask's
history_item.json names its parentTaskId, and its first say:text is the instruction the parent
wrote. Subtasks are folded into the task that started them."""

import json
import os

from collect.core import Session, app_data_dirs, home, mtime, parse_ts, read_json
from collect.lineage import Lineage

_EXTENSIONS = {
    "saoudrizwan.claude-dev": "cline",
    "rooveterinaryinc.roo-cline": "roo-code",
    "kilocode.kilo-code": "kilo-code",
}
_EDITORS = ("Code", "Code - Insiders", "VSCodium", "Cursor", "Windsurf", "Kiro", "Trae")


def _task_roots():
    roots = []
    for editor in _EDITORS:
        for base in app_data_dirs(editor):
            for ext, source in _EXTENSIONS.items():
                roots.append((os.path.join(base, "User", "globalStorage", ext, "tasks"), source))
    roots.append((os.path.join(home(), ".cline", "data", "tasks"), "cline"))
    return [(r, s) for r, s in roots if os.path.isdir(r)]


def _task(path, tid, source):
    msgs = read_json(path)
    if not isinstance(msgs, list):
        return None
    s = Session(tid, source)
    first = True
    for m in msgs:
        if not isinstance(m, dict):
            continue
        ts = parse_ts(m.get("ts"))
        kind = m.get("say") if m.get("type") == "say" else m.get("ask")
        text = m.get("text") or ""
        if m.get("type") == "say" and kind == "text" and first:
            s.add_prompt(text, ts)
            first = False
        elif kind == "user_feedback":
            s.add_prompt(text, ts)
        elif kind == "tool":
            try:
                d = json.loads(text)
            except ValueError:
                d = {}
            if isinstance(d, dict) and d.get("tool"):
                s.add_tool(d["tool"], d, ts=ts)
        elif kind == "command" and text:
            s.add_tool("execute_command", {"command": text}, ts=ts)
        elif kind == "use_mcp_server":
            try:
                d = json.loads(text)
            except ValueError:
                d = {}
            s.add_tool("use_mcp_tool", d if isinstance(d, dict) else {}, ts=ts)
        else:
            s.touch(ts)
    return s


def _parent_task(task_dir):
    item = read_json(os.path.join(task_dir, "history_item.json"))
    return (item.get("parentTaskId") or "") if isinstance(item, dict) else ""


def collect_cline(since):
    out = []
    for root, source in _task_roots():
        lineage = Lineage()
        for tid in sorted(os.listdir(root)):
            lineage.know(tid, _parent_task(os.path.join(root, tid)))
        for tid in sorted(os.listdir(root)):
            path = os.path.join(root, tid, "ui_messages.json")
            if not os.path.isfile(path) or (mtime(path) or since) < since:
                continue
            s = _task(path, tid, source)
            if s is None:
                continue
            if tid in lineage.parent:
                lineage.add_child(s, "subtask")
            else:
                lineage.add(s)
        out += lineage.sessions()
    return out
