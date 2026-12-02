"""Registry of the local session stores the collector knows how to read.

SOURCES holds (source id, label, collect function). Every collect function takes the window
start (an aware datetime) and returns a list of core.Session. A source that finds nothing
returns an empty list; one that hits a format it doesn't understand skips that file.

A source id is what `collect --sources` takes. One id can write threads under more than one
thread source name (the `source` field of a Thread): `copilot` writes copilot-cli,
copilot-vscode and copilot-chat. STORES maps each id to those names and to the paths whose
existence means the store is on this machine."""

import glob
import os

from collect.core import app_data_dirs, home, xdg_data
from collect.sources import cline as _cline
from collect.sources import claude as _claude
from collect.sources import others as _others
from collect.sources.claude import collect_claude_code, collect_cowork
from collect.sources.cline import collect_cline
from collect.sources.codex import collect_codex
from collect.sources.copilot import collect_copilot
from collect.sources.cursor import collect_cursor
from collect.sources.gemini import collect_gemini, collect_qwen
from collect.sources.kiro import collect_kiro
from collect.sources.opencode import collect_kilo, collect_opencode
from collect.sources.others import collect_amp, collect_antigravity, collect_droid, collect_goose

SOURCES = [
    ("claude-code", "Claude Code", collect_claude_code),
    ("cowork", "Claude Cowork / desktop agent", collect_cowork),
    ("codex", "OpenAI Codex CLI", collect_codex),
    ("gemini", "Gemini CLI", collect_gemini),
    ("cursor", "Cursor (IDE agent and CLI)", collect_cursor),
    ("copilot", "GitHub Copilot (CLI and VS Code agent)", collect_copilot),
    ("kiro", "Kiro (IDE and CLI)", collect_kiro),
    ("opencode", "OpenCode", collect_opencode),
    ("cline", "Cline, Roo Code and Kilo Code extensions", collect_cline),
    ("kilo", "Kilo CLI", collect_kilo),
    ("qwen", "Qwen Code", collect_qwen),
    ("antigravity", "Google Antigravity", collect_antigravity),
    ("amp", "Amp", collect_amp),
    ("droid", "Factory Droid", collect_droid),
    ("goose", "Goose", collect_goose),
]

SOURCE_IDS = [sid for sid, _label, _fn in SOURCES]


def _h(*parts):
    return os.path.join(home(), *parts)


def _app(apps, *parts):
    return [os.path.join(base, *parts) for app in apps for base in app_data_dirs(app)]


def _env_or(var, *default):
    return os.environ.get(var) or os.path.join(*default)


def _opencode_paths(dirs, prefix):
    out = []
    for d in dirs:
        out += glob.glob(os.path.join(d, prefix + "*.db"))
        out.append(os.path.join(d, "storage"))
    return out


def _stores():
    """source id -> list of (thread source name, candidate paths). Built on each call because
    the paths depend on HOME and other environment variables."""
    code = ("Code", "Code - Insiders", "VSCodium")
    kiro = _env_or("KIRO_HOME", home(), ".kiro")
    opencode = [os.environ["OPENCODE_DATA_DIR"]] if os.environ.get("OPENCODE_DATA_DIR") else [xdg_data("opencode")]
    if os.environ.get("LOCALAPPDATA"):
        opencode.append(os.path.join(os.environ["LOCALAPPDATA"], "opencode"))
    amp = [os.path.join(d.strip(), "threads") for d in
           (os.environ["AMP_DATA_DIR"].split(",") if os.environ.get("AMP_DATA_DIR") else [xdg_data("amp")])]
    cline = {}
    for root, source in _cline._task_roots():
        cline.setdefault(source, []).append(root)
    return {
        "claude-code": [("claude-code", [_h(".claude", "projects")])],
        "cowork": [("claude-cowork", _claude._cowork_roots())],
        "codex": [("codex", [os.path.join(_env_or("CODEX_HOME", home(), ".codex"), "sessions")])],
        "gemini": [("gemini-cli", [_h(".gemini", "tmp")])],
        "cursor": [("cursor", _app(("Cursor",), "User", "globalStorage", "state.vscdb")),
                   ("cursor-agent", glob.glob(_h(".cursor", "projects", "*", "agent-transcripts")))],
        "copilot": [("copilot-cli", [_h(".copilot", "session-state")]),
                    ("copilot-chat", [p for base in _app(code, "User") for p in
                                      glob.glob(os.path.join(base, "workspaceStorage", "*", "chatSessions"))
                                      + [os.path.join(base, "globalStorage", "emptyWindowChatSessions")]])],
        "kiro": [("kiro-cli", [os.path.join(kiro, "sessions", "cli")]),
                 ("kiro", [p for p in glob.glob(os.path.join(kiro, "sessions", "*"))
                           if os.path.basename(p) != "cli" and os.path.isdir(p)]
                  + _app(("Kiro",), "User", "globalStorage", "kiro.kiroagent")
                  + [_h(".kiro-server", "data", "User", "globalStorage", "kiro.kiroagent")])],
        "opencode": [("opencode", _opencode_paths(opencode, "opencode"))],
        "cline": sorted(cline.items()),
        "kilo": [("kilo-code", _opencode_paths([xdg_data("kilo")], "kilo"))],
        "qwen": [("qwen-code", [_h(".qwen", "tmp"), _env_or("QWEN_DATA_DIR", home(), ".qwen", "projects")])],
        "antigravity": [("antigravity", [_h(".gemini", "antigravity", "brain"),
                                         _h(".gemini", "antigravity-ide", "brain")]),
                        ("antigravity-cli", [_h(".gemini", "antigravity-cli", "brain")])],
        "amp": [("amp", amp)],
        "droid": [("factory-droid", [os.path.join(_env_or("FACTORY_DIR", home(), ".factory"), "sessions")])],
        "goose": [("goose", [_others._goose_db()])],
    }


# Every thread source name a source id can write, whether or not its store is on this machine.
THREAD_SOURCES = {
    "claude-code": ["claude-code"], "cowork": ["claude-cowork"], "codex": ["codex"], "gemini": ["gemini-cli"],
    "cursor": ["cursor", "cursor-agent"], "copilot": ["copilot-cli", "copilot-vscode", "copilot-chat"],
    "kiro": ["kiro", "kiro-cli"], "opencode": ["opencode"], "cline": ["cline", "roo-code", "kilo-code"],
    "kilo": ["kilo-code"], "qwen": ["qwen-code"], "antigravity": ["antigravity", "antigravity-cli"],
    "amp": ["amp"], "droid": ["factory-droid"], "goose": ["goose"],
}


def present_stores(source_id):
    """Thread source names of this source id whose store exists on this machine."""
    out = []
    for name, paths in _stores().get(source_id, []):
        if any(p and os.path.exists(p) for p in paths) and name not in out:
            out.append(name)
    return out
