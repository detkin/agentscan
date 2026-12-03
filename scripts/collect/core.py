"""Shared pieces for the collector: redaction, prompt cleanup, tool classification, and the
Session timeline every source fills in. Standard library only.

Import as `from collect.core import ...` with scripts/ on sys.path."""

import json
import os
import re
import shutil
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timezone

# ---------------------------------------------------------------- redaction

_PLACEHOLDER = "[REDACTED]"
REDACTION_RULES = [
    ("private-key-block",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "[REDACTED PRIVATE KEY]"),
    ("sk-key", re.compile(r"sk-[A-Za-z0-9_-]{16,}"), _PLACEHOLDER),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"), _PLACEHOLDER),
    ("aws-access-key-id", re.compile(r"AKIA[0-9A-Z]{16}"), _PLACEHOLDER),
    # A standalone 40-character token mixing upper case, lower case and digits, the shape of an AWS
    # secret access key. A git commit hash is lower-case hex and is left alone.
    ("aws-secret-access-key",
     re.compile(r"(?<![A-Za-z0-9/+=])(?=[A-Za-z0-9/+]*[A-Z])(?=[A-Za-z0-9/+]*[a-z])(?=[A-Za-z0-9/+]*[0-9])"
                r"[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"),
     _PLACEHOLDER),
    ("slack-token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), _PLACEHOLDER),
    ("google-api-key", re.compile(r"AIza[0-9A-Za-z_-]{35}"), _PLACEHOLDER),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), _PLACEHOLDER),
    ("bearer-token", re.compile(r"(?i)(bearer )[A-Za-z0-9._-]{20,}"), r"\1" + _PLACEHOLDER),
    # Before the email rule, which would otherwise take "password@host" and leave the user name.
    ("url-credentials", re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@"), r"\1[REDACTED]@"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED EMAIL]"),
    ("secret-assignment-json",
     re.compile(r'(?i)("[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|CREDENTIAL|PRIVATE_?KEY)'
                r'[A-Z0-9_]*"\s*:\s*)"[^"]*"'),
     r'\1"' + _PLACEHOLDER + '"'),
    # "the secret is ...", "password: ...": a value someone typed after naming it.
    ("secret-phrase",
     re.compile(r"(?i)\b((?:secret|password|passwd|passphrase|token|api key|access key)\s+(?:is|=|:)\s+)"
                r"(?!\[REDACTED)[^\s,;]{8,}"),
     r"\1" + _PLACEHOLDER),
    ("secret-assignment-env",
     re.compile(r"(?i)\b([A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|CREDENTIAL|PRIVATE_?KEY)"
                r"[A-Z0-9_]*=)[^\s\"']+"),
     r"\1" + _PLACEHOLDER),
]
REDACTION_COUNTS = Counter()   # rule name -> hits, reset by run.collect at the start of a run
NOTES = []                     # things the user should know about a run (unreadable stores); no prompt text


def redact(text):
    """Strip obvious secrets. Conservative: when a pattern looks like a secret, it goes."""
    if not text:
        return text
    for name, rx, repl in REDACTION_RULES:
        text, n = rx.subn(repl, text)
        if n:
            REDACTION_COUNTS[name] += n
    return text


# ---------------------------------------------------------------- prompt cleanup

_DROP_TAGS = ("local-command-caveat", "command-name", "command-message", "command-args", "command-stdout",
              "system-reminder", "local-command-stdout", "timestamp", "environment_details",
              "environment_context", "user_info", "attached_files", "additional_data", "rules")


def _extract_tag(s, tag):
    m = re.search("<" + tag + r">([\s\S]*?)</" + tag + ">", s)
    return m.group(1).strip() if m else ""


def scrub_prompt(s):
    """Reduce a raw user message to the person's actual intent: drop injected context and
    system reminders, unwrap the tags some agents put around the real request, and turn
    slash-command wrappers into "/name args"."""
    s = (s or "").strip()
    for wrapper in ("user_query", "USER_REQUEST", "task", "user_request"):
        inner = _extract_tag(s, wrapper)
        if inner:
            s = inner
            break
    cmd_name = _extract_tag(s, "command-name")
    cmd_args = _extract_tag(s, "command-args")
    for tag in _DROP_TAGS:
        s = re.sub("<" + tag + r"[^>]*>[\s\S]*?</" + tag + ">", "", s)
    if s.startswith("Caveat:"):
        idx = s.find("\n\n")
        s = s[idx + 2:] if idx >= 0 else ""
    s = " ".join(s.split())
    if cmd_name:
        label = "/" + cmd_name.lstrip("/")
        if cmd_args:
            label += " " + " ".join(cmd_args.split())
        return label + (" - " + s if s else "")
    return s


# The first line of the prompt agentscan's own unattended analysis run starts with (modes/auto-analyze.md).
# A session whose first prompt starts with it is the tool's own work, never a person's.
AUTO_MARKER = "[agentscan:auto]"
MAX_PROMPT_CHARS = 500
MAX_GOAL_CHARS = 300


def clip(s, n):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + "..."


# ---------------------------------------------------------------- tool classification

_CODE_EXT = set(".go .ts .tsx .js .jsx .mjs .py .rb .rs .java .kt .c .h .cpp .cc .hpp .cs .php .swift .scala "
                ".m .vue .svelte .html .css .scss .sql .graphql .proto .lua .ex .exs .sh .dart .zig".split())
_DOCS_EXT = set(".md .mdx .txt .rst .adoc .pptx .ppt .key .docx .doc .pages .odt .tex".split())
_CONFIG_EXT = set(".yaml .yml .toml .ini .tf .tfvars .env .conf .json .bash .zsh .cfg .lock".split())
_DATA_EXT = set(".csv .tsv .parquet .xlsx .xls .ndjson".split())
_CONFIG_BASE = {"dockerfile", "makefile", "jenkinsfile", ".gitignore", ".dockerignore"}


def file_class(path):
    if not path:
        return "other"
    base = os.path.basename(str(path)).lower()
    if base in _CONFIG_BASE:
        return "config"
    ext = os.path.splitext(base)[1]
    for cls, exts in (("code", _CODE_EXT), ("docs", _DOCS_EXT), ("config", _CONFIG_EXT), ("data", _DATA_EXT)):
        if ext in exts:
            return cls
    return "other"


def _norm(name):
    """Normalize a tool name across agents: lowercase letters only, vendor prefixes removed."""
    n = name.lower()
    for prefix in ("copilot_", "functions.", "default_api:"):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return re.sub(r"[^a-z]", "", n)


# Every agent names its tools differently; these sets map them onto a few kinds of work.
EDIT_TOOLS = set("""edit write multiedit notebookedit update editfile writefile replace createfile applypatch
searchreplace fswrite fsappend strreplace create strreplaceeditor applydiff writetofile replaceinfile
insertcontent patch replacestring multireplacestring inserteditintofile insertedit editnotebook deletefile
reapply editedexistingfile newfilecreated filedeleted applieddiff searchandreplace textedit""".split())
SHELL_TOOLS = set("""bash bashoutput killshell shell runshellcommand runterminalcmd runcommand execute
executebash executecommand execcommand runinterminal developershell command localshell terminal
runterminalcommand writestdin""".split())
READ_TOOLS = set("""read readfile grep glob ls listdir listdirectory searchfilecontent grepsearch
codebasesearch filesearch websearch webfetch fsread view find search fetch listfiles searchfiles
readmanyfiles googlewebsearch readmultiplefiles findtextinfiles findfiles semanticsearch
listcodedefinitionnames notebookread readlints geterrors viewimage listfilestoplevel listfilesrecursive
lookup readurl browseraction""".split())
SUBAGENT_TOOLS = set("task agent subagent runsubagent delegate newtask spawnagent".split())
PLAN_MODE_TOOLS = set("exitplanmode enterplanmode".split())
TODO_TOOLS = set("todowrite todo todoread updateplan writetodos updatetodolist managetodolist taskcreate".split())
SKILL_TOOLS = set("skill activateskill".split())

_TEST_RX = re.compile(
    r"\b(pytest|py\.test|go test|go vet|cargo test|cargo clippy|npm (run )?test|yarn test|pnpm (run )?test|"
    r"jest|vitest|mocha|rspec|phpunit|mvn (-\S+ )*test|gradle(w)? test|\./gradlew test|tox|nox|bazel test|"
    r"make (test|check|lint|prepush|ci)|ruff|mypy|pyright|eslint|tsc( |$)|golangci-lint|playwright test|"
    r"swift test|dotnet test|ctest|bun test|deno test)\b")
_BUILD_RX = re.compile(r"\b(go build|cargo build|npm run build|yarn build|pnpm build|make( build)?$|"
                       r"bazel build|mvn (-\S+ )*package|gradle(w)? build|docker build|tsc -b|bun build)\b")
_COMMIT_RX = re.compile(r"\bgit commit\b")
_PR_RX = re.compile(r"\bgh pr create\b|\bgh pr merge\b")
# The names GitHub's MCP server gives the same two actions (`mcp__github__create_pull_request`).
_PR_MCP_TOOLS = ("create_pull_request", "merge_pull_request")


def mcp_pr(name):
    """True for an MCP tool call that opens or merges a pull request."""
    low = (name or "").lower()
    return any(part in low for part in _PR_MCP_TOOLS)


def shell_kind(cmd):
    cmd = cmd or ""
    if _TEST_RX.search(cmd):
        return "test"
    if _BUILD_RX.search(cmd):
        return "build"
    if _PR_RX.search(cmd):
        return "pr"
    if _COMMIT_RX.search(cmd):
        return "commit"
    return "shell"


def _arg(inp, *keys):
    if not isinstance(inp, dict):
        return ""
    for k in keys:
        v = inp.get(k)
        if isinstance(v, list):
            v = " ".join(str(x) for x in v)
        if isinstance(v, str) and v:
            return v
    return ""


def mcp_server_of(name, inp):
    """The MCP server behind a tool call, or "" when it isn't one."""
    if name.startswith("mcp__"):
        rest = name[5:]
        return rest.split("__", 1)[0]
    if name.startswith("mcp_") and len(name) > 4:
        return name[4:].split("_", 1)[0]
    if _norm(name) in ("usemcptool", "accessmcpresource", "usemcpserver"):
        return _arg(inp, "serverName", "server_name", "server") or "unknown"
    return ""


def classify_tool(name, inp):
    """Map one tool call onto a kind of work. Inputs are read only to classify; never stored.
    Returns (kind, detail) where detail is a skill or MCP server name when relevant."""
    if isinstance(inp, str):
        try:
            inp = json.loads(inp)
        except (json.JSONDecodeError, ValueError):
            inp = {"_raw": inp}
    n = _norm(name)
    server = mcp_server_of(name, inp)
    if server:
        return "mcp", server
    if n in SKILL_TOOLS:
        return "skill", _arg(inp, "skill", "name", "skill_name") or "unknown"
    if n in SUBAGENT_TOOLS:
        return "subagent", _arg(inp, "subagent_type", "agent_type", "agentType", "agent_role")
    if n in PLAN_MODE_TOOLS:
        return "plan", ""
    if n in TODO_TOOLS:
        return "todo", ""
    if n in EDIT_TOOLS or n == "texteditor" and _arg(inp, "command") in ("write", "str_replace", "insert", "create"):
        path = _arg(inp, "file_path", "path", "target_file", "filePath", "absolute_path", "notebook_path",
                    "relativeWorkspacePath", "filename", "file", "TargetFile", "AbsolutePath")
        if not path and isinstance(inp, dict) and isinstance(inp.get("_raw"), str):
            m = re.search(r"\*\*\* (?:Update|Add|Delete) File: (.+)", inp["_raw"])
            path = m.group(1).strip() if m else ""
        return "edit:" + file_class(path), ""
    if n in SHELL_TOOLS:
        cmd = _arg(inp, "command", "cmd", "CommandLine", "commandLine", "_raw")
        sk = shell_kind(cmd)
        return ("bash" if sk == "shell" else "bash:" + sk), ""
    if n in READ_TOOLS or n == "texteditor":
        return "read", ""
    return "other", ""


# ---------------------------------------------------------------- time and file helpers

def parse_ts(value):
    """ISO strings, or epoch seconds / milliseconds, to an aware UTC datetime."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value <= 0:
            return None
        if value > 1e14:      # microseconds
            value /= 1e6
        elif value > 1e11:    # milliseconds
            value /= 1000.0
        try:
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value:
        if value.isdigit():
            return parse_ts(int(value))
        v = value.strip().replace("Z", "+00:00")
        # Python 3.9's fromisoformat wants exactly 3 or 6 fractional digits.
        v = re.sub(r"(\.\d+)", lambda m: (m.group(1) + "000000")[:7], v, count=1)
        try:
            ts = datetime.fromisoformat(v)
        except ValueError:
            return None
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    return None


def mtime(path):
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
    except OSError:
        return None


def iter_jsonl(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def read_json(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def home():
    return os.path.expanduser("~")


def app_data_dirs(app):
    """Candidate per-OS application data folders for an Electron/VS Code style app."""
    h = home()
    out = [os.path.join(h, "Library", "Application Support", app),
           os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(h, ".config"), app)]
    if os.environ.get("APPDATA"):
        out.append(os.path.join(os.environ["APPDATA"], app))
    return [p for p in out if os.path.isdir(p)]


def xdg_data(*parts):
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share")
    return os.path.join(base, *parts)


class SqliteSnapshot:
    """Open a copy of a SQLite file (and its WAL) so a running app is never disturbed."""

    def __init__(self, path):
        self.dir = tempfile.mkdtemp(prefix="agentscan-")
        dst = os.path.join(self.dir, "db.sqlite")
        shutil.copy2(path, dst)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(path + suffix):
                shutil.copy2(path + suffix, dst + suffix)
        self.conn = sqlite3.connect(dst)
        self.conn.text_factory = lambda b: b.decode("utf-8", errors="replace")

    def tables(self):
        return {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def columns(self, table):
        return {r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table)}

    def close(self):
        try:
            self.conn.close()
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)


def warn(msg):
    """Record a note about a store that could not be read. The run carries on."""
    NOTES.append(msg)


def reset_run_state():
    REDACTION_COUNTS.clear()
    del NOTES[:]


def iso_z(ts):
    """An aware datetime as an ISO 8601 UTC string ending in Z, or "" for None."""
    if ts is None:
        return ""
    return ts.astimezone(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


# ---------------------------------------------------------------- the normalized session

class Session:
    """One session as a timeline: prompts, and per prompt a tally of what the AI did."""

    def __init__(self, sid, source, project=""):
        self.id = sid
        self.source = source
        self.project = project
        self.start = None
        self.end = None
        self.timestamps = []
        self.models = set()
        self.prompts = []          # dicts: ts, text, work Counter
        self.subagents = []        # dicts: type, goal
        self.tools = Counter()
        self.skills = Counter()
        self.mcp = Counter()
        self.slash = Counter()
        self.signals = Counter()
        self.tokens = Counter()    # input, output, cache_read, cache_create
        self.seen_ids = set()
        self.mcp_tools = {}        # MCP server -> Counter of its tool names, to label unnamed connectors
        self._cur = None

    def touch(self, ts):
        if ts is None:
            return
        self.timestamps.append(ts)
        if self.start is None or ts < self.start:
            self.start = ts
        if self.end is None or ts > self.end:
            self.end = ts

    def add_prompt(self, raw_text, ts):
        self.touch(ts)
        if "[Request interrupted by user" in (raw_text or ""):
            self.signals["interrupt"] += 1
            return
        text = scrub_prompt(raw_text)
        if not text:
            return
        if text.startswith("/"):
            cmd = text.split()[0]
            self.slash[cmd] += 1
            if cmd == "/clear":
                self.signals["clear"] += 1
            if cmd == "/compact":
                self.signals["compact"] += 1
        self._cur = {"ts": ts, "text": clip(redact(text), MAX_PROMPT_CHARS), "work": Counter(), "uses": Counter()}
        self.prompts.append(self._cur)

    def prompt_at(self, ts):
        if not self.prompts:
            return None
        if ts is None:
            return self.prompts[-1]
        best = self.prompts[0]
        for p in self.prompts:
            if p["ts"] is not None and p["ts"] <= ts:
                best = p
        return best

    def add_tool(self, name, inp=None, subagent=False, ts=None):
        """Record one tool call against the prompt it belongs to."""
        if not name:
            return None
        self.touch(ts)
        self.tools[name] += 1
        if subagent:
            target = self.prompt_at(ts)
        else:
            target = self._cur
        work = target["work"] if target is not None else None
        kind, detail = classify_tool(name, inp)
        use = None  # the skill, MCP server or agent type this call used, counted on its prompt
        if kind == "skill":
            self.skills[detail] += 1
            use = "skill:" + detail
        elif kind == "mcp":
            self.mcp[detail] += 1
            self.mcp_tools.setdefault(detail, Counter())[name.rsplit("__", 1)[-1]] += 1
            use = "mcp:" + detail
            if mcp_pr(name):
                # Counted with `gh pr create` and `gh pr merge`; the work kind says where it came from.
                self.signals["pr"] += 1
                kind = "mcp:pr"
        elif kind == "subagent":
            self.signals["subagent"] += 1
            use = "agent:" + (detail or "subagent")
        elif kind == "plan":
            self.signals["plan_mode"] += 1
        elif kind == "todo":
            self.signals["todo"] += 1
        elif kind.startswith("bash:"):
            self.signals[kind[5:]] += 1
        rec = kind
        if subagent:
            rec = "sub:" + kind
        if work is not None:
            work[rec] += 1
            if use:
                target.setdefault("uses", Counter())[use] += 1
        return work, rec

    def add_subagent(self, agent_type, goal):
        self.subagents.append({"type": agent_type or "", "goal": clip(redact(goal or ""), MAX_GOAL_CHARS)})


def active_minutes(timestamps, idle_cap_s=900):
    """Minutes of activity, ignoring idle gaps longer than 15 minutes."""
    ts = sorted(t for t in timestamps if t is not None)
    total = 0.0
    for a, b in zip(ts, ts[1:]):
        gap = (b - a).total_seconds()
        if 0 < gap <= idle_cap_s:
            total += gap
    return total / 60.0


def blocks_to_session(s, role, content, ts, subagent=False):
    """Feed Anthropic-style content (a string, or text and tool_use blocks) into a session.
    Used by Claude Code, Cowork, Factory Droid, Amp and Cursor transcripts."""
    if role in ("user", "human"):
        if isinstance(content, str):
            if content.strip():
                s.add_prompt(content, ts)
            return
        texts = [b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") in ("text", "input_text")]
        text = "\n".join(t for t in texts if t)
        if text.strip():
            s.add_prompt(text, ts)
    elif role in ("assistant", "model", "bot"):
        for b in content or [] if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") in ("tool_use", "tool-call", "tool_call") and b.get("name"):
                s.add_tool(b["name"], b.get("input") or b.get("args"), subagent=subagent, ts=ts)
