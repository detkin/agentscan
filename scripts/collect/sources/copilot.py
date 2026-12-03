"""GitHub Copilot.

- Copilot CLI, and VS Code's agent host (which runs the same engine):
  ~/.copilot/session-state/<id>/events.jsonl (or <id>.jsonl in older builds), with
  workspace.yaml naming the cwd and the client. Events: user.message, assistant.message
  (toolRequests), subagent.started, session.compaction_complete.
- VS Code chat (Code, Code - Insiders, VSCodium):
  User/workspaceStorage/<hash>/chatSessions/*.jsonl, a journal where kind 0 sets the root,
  kind 1 sets a value at path k and kind 2 appends to the array at path k; older sessions are
  flat *.json. Plus User/globalStorage/emptyWindowChatSessions/.

Both can fork a session from a checkpoint into a new one that keeps the history. How the copy is
stored is not documented, so a request (VS Code) or event (CLI) whose id an earlier session
already holds is left to that session."""

import json
import os
import re

from collect.core import Session, app_data_dirs, home, iter_jsonl, mtime, parse_ts
from collect.lineage import Lineage

_EDITORS = ("Code", "Code - Insiders", "VSCodium")


def _yaml_value(path, key):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^\s*%s:\s*(.+?)\s*$" % re.escape(key), line)
                if m:
                    return m.group(1).strip("'\"")
    except OSError:
        pass
    return ""


def _cli_files(root, since):
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p):
            path, sid, ws = os.path.join(p, "events.jsonl"), name, os.path.join(p, "workspace.yaml")
        elif name.endswith(".jsonl"):
            path, sid, ws = p, name[:-6], ""
        else:
            continue
        if os.path.isfile(path) and (mtime(path) or since) >= since:
            yield path, sid, ws


def _cli(since):
    root = os.path.join(home(), ".copilot", "session-state")
    if not os.path.isdir(root):
        return []
    files = list(_cli_files(root, since))
    lineage = Lineage()
    for path, sid, _ws in files:
        events = list(iter_jsonl(path))
        started = next((parse_ts(e.get("timestamp")) for e in events if e.get("timestamp")), None)
        for e in events:
            lineage.claim(e.get("id"), sid, started)
    for path, sid, ws in files:
        client = _yaml_value(ws, "client_name") if ws else ""
        source = "copilot-vscode" if "vscode" in client else "copilot-cli"
        s = Session(sid, source, project=_yaml_value(ws, "cwd") if ws else "")
        for e in iter_jsonl(path):
            if lineage.copied(lineage.owner(e.get("id")), sid):
                continue
            ts = parse_ts(e.get("timestamp"))
            data = e.get("data") if isinstance(e.get("data"), dict) else {}
            t = e.get("type")
            if t == "user.message":
                s.add_prompt(data.get("content") or "", ts)
            elif t == "assistant.message":
                s.touch(ts)
                if data.get("model"):
                    s.models.add(data["model"])
                for tr in data.get("toolRequests") or []:
                    if isinstance(tr, dict):
                        s.add_tool(tr.get("name") or tr.get("toolName") or "", tr.get("arguments"), ts=ts)
            elif t == "subagent.started":
                s.add_subagent(data.get("agentName") or "", "")
            elif t == "session.compaction_complete" and data.get("success"):
                s.signals["compact"] += 1
            elif t == "session.start" and data.get("selectedModel"):
                s.models.add(data["selectedModel"])
                s.touch(ts)
            else:
                s.touch(ts)
        lineage.add(s)
    return lineage.sessions()


def _path(k):
    if isinstance(k, list):
        return k
    if isinstance(k, str):
        return [int(x) if x.isdigit() else x for x in k.split(".")]
    return None


def _container_for(seg):
    return [] if isinstance(seg, int) else {}


def _get(c, seg):
    if isinstance(c, list):
        return c[seg] if isinstance(seg, int) and 0 <= seg < len(c) else None
    return c.get(seg) if isinstance(c, dict) else None


def _put(c, seg, v):
    if isinstance(c, list) and isinstance(seg, int):
        while len(c) <= seg:
            c.append(None)
        c[seg] = v
    elif isinstance(c, dict):
        c[seg] = v


def _parent(root, path):
    cur = root
    for i, seg in enumerate(path[:-1]):
        nxt = _get(cur, seg)
        if not isinstance(nxt, (dict, list)):
            nxt = _container_for(path[i + 1])
            _put(cur, seg, nxt)
        cur = nxt
    return cur


def replay_journal(path):
    root = {}
    for e in iter_jsonl(path):
        kind = e.get("kind")
        if kind == 0:
            root = e.get("v") if isinstance(e.get("v"), (dict, list)) else {}
        elif kind == 1:
            p = _path(e.get("k"))
            if p:
                _put(_parent(root, p), p[-1], e.get("v"))
        elif kind == 2:
            p = _path(e.get("k")) if "k" in e else ["requests"]
            items = e.get("v") if isinstance(e.get("v"), list) else []
            if p:
                par = _parent(root, p)
                arr = _get(par, p[-1])
                if not isinstance(arr, list):
                    arr = []
                    _put(par, p[-1], arr)
                arr.extend(items)
    return root


def _chat_session(data, sid, project, lineage):
    s = Session(data.get("sessionId") or sid, "copilot-chat", project=project)
    created = parse_ts(data.get("creationDate"))
    s.touch(created)
    clock = created
    for req in data.get("requests") or []:
        if not isinstance(req, dict) or lineage.copied(lineage.owner(req.get("requestId")), s.id):
            continue
        ts = parse_ts(req.get("timestamp")) or clock
        clock = ts or clock
        msg = req.get("message")
        text = msg if isinstance(msg, str) else (msg or {}).get("text", "") if isinstance(msg, dict) else ""
        s.add_prompt(text, ts)
        result = req.get("result") if isinstance(req.get("result"), dict) else {}
        meta = result.get("metadata") if isinstance(result.get("metadata"), dict) else {}
        rounds = meta.get("toolCallRounds") or result.get("toolCallRounds") or []
        named = False
        for rnd in rounds if isinstance(rounds, list) else []:
            for tc in (rnd or {}).get("toolCalls") or [] if isinstance(rnd, dict) else []:
                if isinstance(tc, dict) and tc.get("name"):
                    s.add_tool(tc["name"], tc.get("arguments"), ts=ts)
                    named = True
        if not named:
            for part in req.get("response") or []:
                if isinstance(part, dict) and part.get("kind") == "toolInvocationSerialized" and part.get("toolId"):
                    s.add_tool(part["toolId"], None, ts=ts)
        model = req.get("modelId")
        if isinstance(model, str) and model:
            s.models.add(model)
    return s


def _workspace_folder(ws_dir):
    d = None
    try:
        with open(os.path.join(ws_dir, "workspace.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        pass
    folder = (d or {}).get("folder") or (d or {}).get("workspace") or ""
    return folder.rstrip("/").split("/")[-1] if isinstance(folder, str) else ""


def _vscode(since):
    found = []  # (data, file stem, project)
    for editor in _EDITORS:
        for base in app_data_dirs(editor):
            user = os.path.join(base, "User")
            dirs = []
            wsroot = os.path.join(user, "workspaceStorage")
            if os.path.isdir(wsroot):
                for h in sorted(os.listdir(wsroot)):
                    dirs.append((os.path.join(wsroot, h, "chatSessions"), _workspace_folder(os.path.join(wsroot, h))))
            dirs.append((os.path.join(user, "globalStorage", "emptyWindowChatSessions"), ""))
            for cdir, project in dirs:
                if not os.path.isdir(cdir):
                    continue
                names = sorted(os.listdir(cdir))
                stems_with_journal = {n[:-6] for n in names if n.endswith(".jsonl")}
                for name in names:
                    path = os.path.join(cdir, name)
                    if (mtime(path) or since) < since:
                        continue
                    if name.endswith(".jsonl"):
                        data = replay_journal(path)
                    elif name.endswith(".json") and name[:-5] not in stems_with_journal:
                        try:
                            with open(path, encoding="utf-8", errors="replace") as f:
                                data = json.load(f)
                        except (OSError, ValueError):
                            continue
                    else:
                        continue
                    if isinstance(data, dict):
                        found.append((data, os.path.splitext(name)[0], project))
    lineage = Lineage()
    for data, stem, _project in found:
        for req in data.get("requests") or []:
            if isinstance(req, dict):
                lineage.claim(req.get("requestId"), data.get("sessionId") or stem, parse_ts(data.get("creationDate")))
    for data, stem, project in found:
        lineage.add(_chat_session(data, stem, project, lineage))
    return lineage.sessions()


def collect_copilot(since):
    return _cli(since) + _vscode(since)
