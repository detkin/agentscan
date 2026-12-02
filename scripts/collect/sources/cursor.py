"""Cursor: the editor's agent chats in its SQLite store (User/globalStorage/state.vscdb,
cursorDiskKV rows composerData:<id> and bubbleId:<composer>:<bubble>), plus the transcripts the
Cursor CLI and newer editor builds write under ~/.cursor/projects/*/agent-transcripts."""

import json
import os
import re
from datetime import datetime, timedelta, timezone

from collect.core import (Session, SqliteSnapshot, app_data_dirs, blocks_to_session, home, iter_jsonl, mtime,
                  parse_ts, warn)

_USER, _ASSISTANT = 1, 2
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_PROMPT_TS = re.compile(r"<timestamp>[A-Za-z]+, ([A-Za-z]{3}) (\d{1,2}), (\d{4}), (\d{1,2}):(\d{2}) (AM|PM) "
                        r"\(UTC(?:([+-]\d{1,2})(?::(\d{2}))?)?\)</timestamp>")


def _bubble_ts(b):
    ti = b.get("timingInfo")
    if isinstance(ti, dict):
        t = parse_ts(ti.get("clientRpcSendTime") or ti.get("clientSettleTime") or ti.get("clientEndTime"))
        if t:
            return t
    return parse_ts(b.get("createdAt"))


def _tool_args(tfd):
    for src in (tfd.get("rawArgs"), tfd.get("params")):
        args = src
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                continue
        if isinstance(args, dict):
            return args
    return {}


def _composer_session(cid, comp, bubbles):
    s = Session(cid, "cursor")
    clock = parse_ts(comp.get("createdAt")) or parse_ts(comp.get("lastUpdatedAt"))
    s.touch(clock)
    s.touch(parse_ts(comp.get("lastUpdatedAt")))
    mc = comp.get("modelConfig")
    if isinstance(mc, dict) and mc.get("modelName") not in (None, "", "default", "auto"):
        s.models.add(mc["modelName"])
    dirs = set()
    for b in bubbles:
        ts = _bubble_ts(b) or clock
        clock = ts or clock
        if b.get("type") == _USER:
            s.add_prompt(b.get("text") or "", ts)
        elif b.get("type") == _ASSISTANT:
            s.touch(ts)
            tfd = b.get("toolFormerData")
            if isinstance(tfd, dict) and tfd.get("name"):
                args = _tool_args(tfd)
                s.add_tool(tfd["name"], args, ts=ts)
                p = args.get("target_file") or args.get("path") or ""
                if isinstance(p, str) and os.path.isabs(p):
                    dirs.add(os.path.dirname(p))
    if dirs:
        try:
            s.project = os.path.commonpath(sorted(dirs))
        except ValueError:
            pass
    return s


def _ordered(comp, bubbles_by_id):
    headers = comp.get("fullConversationHeadersOnly")
    if isinstance(headers, list) and headers:
        seq = [bubbles_by_id.pop(h["bubbleId"]) for h in headers
               if isinstance(h, dict) and h.get("bubbleId") in bubbles_by_id]
        return seq + list(bubbles_by_id.values())
    return list(bubbles_by_id.values())


def _collect_ide(since):
    out, ids = [], set()
    for base in app_data_dirs("Cursor"):
        db_path = os.path.join(base, "User", "globalStorage", "state.vscdb")
        if not os.path.isfile(db_path):
            continue
        try:
            snap = SqliteSnapshot(db_path)
        except Exception as exc:  # noqa: BLE001 - one unreadable store must not stop the rest
            warn("could not open Cursor store: %s" % exc)
            continue
        try:
            if "cursorDiskKV" not in snap.tables():
                continue
            rows = snap.conn.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'")
            for key, value in rows.fetchall():
                try:
                    comp = json.loads(value)
                except (TypeError, ValueError):
                    continue
                if not isinstance(comp, dict):
                    continue
                cid = comp.get("composerId") or key.split(":", 1)[1]
                last = parse_ts(comp.get("lastUpdatedAt")) or parse_ts(comp.get("createdAt"))
                if last is not None and last < since:
                    continue
                by_id = {}
                if isinstance(comp.get("conversation"), list):  # older builds kept bubbles inline
                    for b in comp["conversation"]:
                        if isinstance(b, dict):
                            by_id[b.get("bubbleId") or str(len(by_id))] = b
                for bkey, bval in snap.conn.execute(
                        "SELECT key, value FROM cursorDiskKV WHERE key LIKE ?", ("bubbleId:%s:%%" % cid,)):
                    try:
                        b = json.loads(bval)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(b, dict):
                        by_id[bkey.rsplit(":", 1)[1]] = b
                s = _composer_session(cid, comp, _ordered(comp, by_id))
                ids.add(cid)
                out.append(s)
        except Exception as exc:  # noqa: BLE001
            warn("Cursor store read stopped early: %s" % exc)
        finally:
            snap.close()
    return out, ids


def _prompt_time(text):
    m = _PROMPT_TS.search(text or "")
    if not m:
        return None
    mon, day, year, hh, mm, ampm, off_h, off_m = m.groups()
    try:
        hour = int(hh) % 12 + (12 if ampm == "PM" else 0)
        local = datetime(int(year), _MONTHS.index(mon) + 1, int(day), hour, int(mm))
        sign = -1 if (off_h or "").startswith("-") else 1
        off = timedelta(hours=int(off_h or 0), minutes=sign * int(off_m or 0))
        return (local - off).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _transcript_files(tdir):
    """<id>.jsonl, <id>.txt, or <id>/<id>.jsonl with sub-agent transcripts in <id>/subagents/."""
    for name in sorted(os.listdir(tdir)):
        p = os.path.join(tdir, name)
        if os.path.isfile(p) and (name.endswith(".jsonl") or name.endswith(".txt")):
            yield os.path.splitext(name)[0], p, []
        elif os.path.isdir(p):
            main = [os.path.join(p, f) for f in sorted(os.listdir(p))
                    if f.endswith(".jsonl") and os.path.isfile(os.path.join(p, f))]
            subdir = os.path.join(p, "subagents")
            subs = [os.path.join(subdir, f) for f in sorted(os.listdir(subdir))
                    if f.endswith(".jsonl")] if os.path.isdir(subdir) else []
            if main:
                yield name, main[0], subs


def _read_transcript(s, path, fallback_ts, subagent=False):
    clock = fallback_ts
    if path.endswith(".txt"):
        buf = []
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            return
        for line in lines:
            if re.match(r"^\s*user:\s*", line, re.I):
                buf = [re.sub(r"^\s*user:\s*", "", line, flags=re.I)]
            elif re.match(r"^\s*A:\s*", line) and buf:
                s.add_prompt(" ".join(buf), clock)
                buf = []
            elif buf:
                buf.append(line)
            m = re.match(r"^\s*\[Tool call\]\s*(.+?)\s*$", line, re.I)
            if m:
                s.add_tool(m.group(1), None, subagent=subagent, ts=clock)
        if buf:
            s.add_prompt(" ".join(buf), clock)
        return
    for e in iter_jsonl(path):
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        content = msg.get("content")
        if e.get("role") == "user" and not subagent:
            raw = content if isinstance(content, str) else " ".join(
                b.get("text", "") for b in content or [] if isinstance(b, dict))
            clock = _prompt_time(raw) or clock
            blocks_to_session(s, "user", content, clock)
        elif e.get("role") == "assistant":
            blocks_to_session(s, "assistant", content, clock, subagent=subagent)


def _collect_transcripts(since, skip_ids):
    out = []
    root = os.path.join(home(), ".cursor", "projects")
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        tdir = os.path.join(root, proj, "agent-transcripts")
        if not os.path.isdir(tdir):
            continue
        for sid, path, subs in _transcript_files(tdir):
            if sid in skip_ids:
                continue  # already read, with better timing, from the editor's store
            when = mtime(path)
            if when is None or when < since:
                continue
            s = Session(sid, "cursor-agent", project=proj.split("-")[-1])
            _read_transcript(s, path, when)
            for sp in subs:
                _read_transcript(s, sp, when, subagent=True)
                s.add_subagent("cursor-subagent", "")
            out.append(s)
    return out


def collect_cursor(since):
    ide, ids = _collect_ide(since)
    return ide + _collect_transcripts(since, ids)
