"""Count each session once, whatever an agent copies between its sessions.

Agents copy history in two ways, and every source meets one or both:
- A fork, branch or resume writes a new session that starts with a copy of its parent's history.
  The copy belongs to the parent, which is collected on its own: a copied line is dropped when
  the session it came from is on disk, and kept when it is gone, so nothing is lost.
- A sub-agent, dispatched task or best-of-N attempt is a child session the agent started. It is
  not a person's session: its work is folded into the session that started it, as sub-agent
  work, and a child whose session is not collected is left out.

A source tells its Lineage which sessions are on disk and how they relate, reads each in-window
session into a core.Session, and hands it over with add() or add_child(). sessions() returns the
person's sessions with their children folded in.

Import as `from collect.lineage import Lineage` with scripts/ on sys.path."""

import json
from collections import Counter

from collect.core import iter_jsonl


class Lineage:
    """One source's sessions: which are on disk, which were collected, and which is whose child."""

    def __init__(self):
        self.on_disk = set()  # every session id the store holds, in or out of the window
        self.parent = {}      # child id -> parent id, for every child the store holds
        self._roots = {}      # id -> Session, collected this run
        self._children = []   # (child Session, agent type)
        self._owner = {}      # message id -> (session start, session id): who wrote it first

    def claim(self, key, sid, started):
        """Record that message `key` is in session `sid`, which started at `started`. For a store
        whose copies keep their message ids and name no parent: the earliest session holding an
        id owns it, and copied() is true for it in every other session."""
        if not key or not sid:
            return
        self.know(sid)
        mine = (started is None, started, str(sid))
        if key not in self._owner or mine < self._owner[key]:
            self._owner[key] = mine

    def owner(self, key):
        """The session that wrote message `key` first, or ""."""
        return self._owner[key][2] if key in self._owner else ""

    def know(self, sid, parent=None):
        """Record a session the store holds, read or not. `parent` makes it a child."""
        if not sid:
            return
        sid = str(sid)
        self.on_disk.add(sid)
        if parent and str(parent) != sid:
            self.parent[sid] = str(parent)

    def copied(self, origin, own):
        """True for a line that came from session `origin` into session `own`, when the origin's
        own record is on disk to count it."""
        return bool(origin) and str(origin) != str(own) and str(origin) in self.on_disk

    def add(self, s):
        """A person's session. The same session found twice (two stores, or an old file and the
        file it was continued in) is kept once: the copy that runs later holds the other."""
        sid = str(s.id)
        prev = self._roots.get(sid)
        if prev is None or _later(s, prev):
            self._roots[sid] = s

    def add_child(self, s, agent_type, parent=None):
        """A child session, folded into its parent by sessions()."""
        if parent:
            self.know(s.id, parent)
        self._children.append((s, agent_type or "subagent"))

    def sessions(self):
        """The person's sessions, each with the work of its children (and theirs) folded in."""
        children = {str(c.id): (c, t) for c, t in self._children}
        # Deepest first, so a grandchild is inside its parent before that parent is folded.
        for cid in sorted(children, key=lambda c: -self._depth(c)):
            child, agent_type = children[cid]
            target = self._collected_parent(cid, children)
            if target is not None:
                fold(target, child, agent_type)
        return list(self._roots.values())

    def _depth(self, sid):
        depth, seen = 0, set()
        while sid in self.parent and sid not in seen:
            seen.add(sid)
            sid = self.parent[sid]
            depth += 1
        return depth

    def _collected_parent(self, sid, children):
        """The Session this child folds into: its parent, wherever it was collected."""
        pid = self.parent.get(sid)
        if pid is None:
            return None
        if pid in self._roots:
            return self._roots[pid]
        return children[pid][0] if pid in children else None


def _later(a, b):
    if a.end is None:
        return False
    return b.end is None or a.end > b.end or (a.end == b.end and len(a.prompts) > len(b.prompts))


def fold(parent, child, agent_type):
    """Fold a child session's work into `parent` as sub-agent work. The child's first prompt is
    the instruction it was given: it becomes the sub-agent's goal, never a prompt of the person's.
    The child's own sub-agents come along. Tokens stay out, as for every source's sub-agents."""
    for ts in child.timestamps:
        parent.touch(ts)
    parent.models |= child.models
    for mine, theirs in ((parent.tools, child.tools), (parent.skills, child.skills),
                         (parent.mcp, child.mcp), (parent.signals, child.signals)):
        mine.update(theirs)
    for p in child.prompts:
        target = parent.prompt_at(p["ts"])
        if target is not None:
            for kind, n in p["work"].items():
                target["work"][_sub(kind)] += n  # a grandchild's sub: work adds up with the child's own
            uses = target.setdefault("uses", Counter())
            for name, n in (p.get("uses") or {}).items():
                uses[name] += n
    for server, tools in child.mcp_tools.items():
        parent.mcp_tools.setdefault(server, Counter()).update(tools)
    goal = child.prompts[0]["text"] if child.prompts else ""
    parent.add_subagent(agent_type, goal)
    parent.subagents.extend(child.subagents)


def _sub(kind):
    return kind if kind.startswith("sub:") else "sub:" + kind


def line_key(e):
    """A store line without its timestamp: a fork re-stamps the lines it copies."""
    return json.dumps({k: v for k, v in e.items() if k != "timestamp"}, sort_keys=True)


def own_lines(lines, header_id, lineage, path_of):
    """Yield (line, copied) for a session file whose fork copies its parent inline: the file's own
    header, then the parent's header and the parent's lines, then its own. `header_id(line)` is
    the session id a header line names, else "". The copy starts at a later header naming a
    session whose file is on disk (`path_of`: id -> path) and ends at the first line that file
    does not hold. A later header never names this session."""
    own, parent_lines = None, None
    for e in lines:
        if parent_lines is not None:
            if line_key(e) in parent_lines:
                yield e, True
                continue
            parent_lines = ()  # the copy is over; nothing after it is skipped
        sid = header_id(e)
        if sid and own is None:
            own = sid
            yield e, False
        elif sid:
            if parent_lines is None and lineage.copied(sid, own) and sid in path_of:
                parent_lines = {line_key(x) for x in iter_jsonl(path_of[sid])}
                yield e, True
        else:
            yield e, False
