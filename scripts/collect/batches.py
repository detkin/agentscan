"""Turn the human threads in local/threads into batch files sized for an agent to read.

Each batch is {"batch": i, "of": n, "sessions": [...]}. A session entry carries its `thread`
hash (what the analyze mode refers to), source, project, started, active_minutes and numbered
prompts; a prompt has text and, when they apply, gap_before ("12m", "3h"), marker ("clear")
and work ("bash:test×1 edit:code×3"). Sessions longer than WINDOW_PROMPTS prompts are cut
into windows marked "1/3", "2/3", ... Automated threads are left out."""

import json
import os
import re

import paths
from collect.core import parse_ts
from collect.run import _write_json, load_threads

BATCH_CHARS = 60000      # about 15k tokens per batch file: comfortable to read in one go
WINDOW_PROMPTS = 40      # long sessions are sliced into windows of this many prompts
_BATCH_FILE = re.compile(r"^\d{3,}\.json$")
_EXTRAS = ("subagents", "skills", "mcp_servers", "signals")


def digest(thread):
    """One Thread as the compact form the analysis reads."""
    prompts, prev = [], None
    for p in thread.get("prompts") or []:
        d = {"n": p.get("n"), "text": p.get("text") or ""}
        ts = parse_ts(p.get("ts"))
        if prev is not None and ts is not None:
            gap = (ts - prev).total_seconds()
            if gap >= 3600:
                d["gap_before"] = "%dh" % round(gap / 3600)
            elif gap >= 60:
                d["gap_before"] = "%dm" % round(gap / 60)
        if d["text"].startswith("/clear"):
            d["marker"] = "clear"
        if p.get("work"):
            d["work"] = " ".join("%s×%d" % (k, v) for k, v in sorted(p["work"].items()))
        prompts.append(d)
        prev = ts or prev
    out = {"thread": thread["thread"], "source": thread.get("source") or "",
           "project": thread.get("project") or "", "started": thread.get("started") or "",
           "active_minutes": thread.get("active_minutes") or 0, "prompts": prompts}
    for key in _EXTRAS:
        if thread.get(key):
            out[key] = thread[key]
    return out


def windows(thread):
    """The digest of a thread, split into entries of at most WINDOW_PROMPTS prompts."""
    d = digest(thread)
    prompts = d["prompts"]
    chunks = [prompts[i:i + WINDOW_PROMPTS] for i in range(0, len(prompts), WINDOW_PROMPTS)] or [[]]
    out = []
    for i, chunk in enumerate(chunks):
        part = dict(d)
        part["prompts"] = chunk
        if len(chunks) > 1:
            part["window"] = "%d/%d" % (i + 1, len(chunks))
            if i > 0:  # only the first window carries session-level extras
                for key in _EXTRAS:
                    part.pop(key, None)
        out.append(part)
    return out


def pack(items):
    """Group entries into batches of about BATCH_CHARS characters, keeping their order."""
    batches, cur, size = [], [], 0
    for it in items:
        n = len(json.dumps(it, ensure_ascii=False))
        if cur and size + n > BATCH_CHARS:
            batches.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += n
    if cur:
        batches.append(cur)
    return batches


def write_batches(since=None, only=None):
    """(Re)write local/batches/NNN.json from the human threads active at or after `since`
    (an aware datetime; None means every thread). `only`, a collection of thread hashes, limits
    the batches to those threads. Returns counts, no prompt text."""
    threads = load_threads(since=since, include_automated=False)
    if only is not None:
        threads = [t for t in threads if t.get("thread") in only]
    items = [w for t in threads for w in windows(t)]
    batches = pack(items)
    bdir = paths.batches_dir()
    os.makedirs(bdir, exist_ok=True)
    for name in os.listdir(bdir):
        if _BATCH_FILE.match(name):
            os.remove(os.path.join(bdir, name))
    for i, b in enumerate(batches, 1):
        _write_json(paths.batch_file(i), {"batch": i, "of": len(batches), "sessions": b})
    return {"batches": len(batches), "sessions": len(threads), "windows": len(items),
            "prompts": sum(len(t.get("prompts") or []) for t in threads), "batches_dir": bdir}
