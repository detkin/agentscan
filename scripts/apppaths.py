"""Every path of an installed copy of agentscan: the app layer. Nothing else builds one.

The app is the tool's own code at one fixed place in the person's home folder, put there by
`install.sh`. It holds no user data. Hooks and the scheduled job record the absolute path of
`scripts/agentscan.py`, so that path has to stay the same from one update to the next; a coding
agent's plugin cache does not qualify. `scripts/paths.py` is the data root and knows nothing of this.

Where things go (docs/install.md has the table and how each agent's location was verified):

    <data home>/agentscan/app/          the code: a git checkout          (AGENTSCAN_APP, or --dir)
    <data home>/agentscan/install.json  what the installer created        (always beside the app)
    ~/.local/bin/agentscan              the launcher
    ~/.agents/skills/agentscan          the skill, for every agent that reads the shared location
    ~/.claude/skills/agentscan, ...     the skill, for agents that read only their own folder

`<data home>` is `XDG_DATA_HOME` when that is an absolute path, else `~/.local/share`.
"""

import os

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_NAME = "agentscan"
LAUNCHER_NAME = "agentscan"
STATE_NAME = "install.json"
INSTALLER_URL = "https://raw.githubusercontent.com/detkin/agentscan/main/install.sh"
INSTALL_ONE_LINER = "curl -fsSL %s | sh" % INSTALLER_URL
# A copy of the repository inside a coding agent's plugin cache moves on every plugin update.
PLUGIN_CACHE_MARK = "/.claude/plugins/"
SYMLINK, COPY = "symlink", "copy"
SHARED = "agents"


def user_home():
    return os.path.expanduser("~")


def _under_home(*parts):
    return os.path.join(user_home(), *parts)


def data_home():
    """XDG_DATA_HOME when it is an absolute path (the XDG rule), else ~/.local/share."""
    value = os.environ.get("XDG_DATA_HOME") or ""
    return value if os.path.isabs(value) else _under_home(".local", "share")


def config_home():
    value = os.environ.get("XDG_CONFIG_HOME") or ""
    return value if os.path.isabs(value) else _under_home(".config")


def default_app():
    """Where the installer puts the code when nobody says otherwise."""
    chosen = os.environ.get("AGENTSCAN_APP")
    if chosen:
        return os.path.abspath(os.path.expanduser(chosen))
    return os.path.join(data_home(), "agentscan", "app")


def app():
    """The copy of the code that is running now."""
    return APP


def state_file(root=None):
    """The record of what the installer created, kept beside the app directory and never inside it:
    a file inside would make the git checkout dirty and stop `update apply`."""
    return os.path.join(os.path.dirname(root or APP), STATE_NAME)


def default_state_file():
    return state_file(default_app())


def cli(root=None):
    return os.path.join(root or APP, "scripts", "agentscan.py")


def skill_source(root=None):
    return os.path.join(root or APP, ".agents", "skills", SKILL_NAME)


def skill_file(root=None):
    return os.path.join(skill_source(root), "SKILL.md")


def bin_dir():
    return _under_home(".local", "bin")


def launcher():
    return os.path.join(bin_dir(), LAUNCHER_NAME)


def plugin_cache(path):
    """True when `path` lies inside a coding agent's plugin cache."""
    return PLUGIN_CACHE_MARK in os.path.abspath(path).replace(os.sep, "/") + "/"


def unstable_reason(path=None):
    """Why hooks and scheduled jobs must not record `path` (default: the running copy), or ""."""
    path = path or cli()
    if plugin_cache(path) or plugin_cache(os.path.realpath(path)):
        return ("%s is inside a coding agent's plugin cache, a folder that is replaced whenever the plugin "
                "updates" % path)
    return ""


# ---------------------------------------------------------------- where each coding agent finds user-level skills

def _env_dir(name, *default):
    return os.environ.get(name) or _under_home(*default)


def shared_skills_dir():
    """The vendor-neutral user-level location most agents read."""
    return _under_home(".agents", "skills")


def agents():
    """One row per coding agent, in a stable order.

    detect   folders whose presence means the agent is installed (any one of them)
    shared   True when the vendor documents reading ~/.agents/skills at user level
    own      the agent's own user-level skills folder to write as well, or None when the shared
             location is enough
    method   how the skill is put into `own`: a symlink, or a copy where a symlink was reported not to load
    basis    how the row was established: "vendor docs", "vendor forum" or "third-party table"
    """
    gemini = _under_home(".gemini")
    return [
        {"name": "claude", "label": "Claude Code", "detect": [_under_home(".claude")], "shared": False,
         "own": _under_home(".claude", "skills"), "method": SYMLINK, "basis": "vendor docs"},
        {"name": "codex", "label": "OpenAI Codex CLI", "detect": [_env_dir("CODEX_HOME", ".codex")], "shared": True,
         "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "gemini", "label": "Gemini CLI", "detect": [gemini], "shared": True,
         "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "cursor", "label": "Cursor", "detect": [_under_home(".cursor")], "shared": True,
         "own": _under_home(".cursor", "skills"), "method": COPY, "basis": "vendor forum"},
        {"name": "copilot", "label": "GitHub Copilot", "detect": [_env_dir("COPILOT_HOME", ".copilot")],
         "shared": True, "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "kiro", "label": "Kiro", "detect": [_env_dir("KIRO_HOME", ".kiro")], "shared": True,
         "own": os.path.join(_env_dir("KIRO_HOME", ".kiro"), "skills"), "method": SYMLINK, "basis": "vendor docs"},
        {"name": "opencode", "label": "OpenCode", "detect": [os.path.join(config_home(), "opencode"),
                                                       os.path.join(data_home(), "opencode")],
         "shared": True, "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "cline", "label": "Cline", "detect": [_under_home(".cline")], "shared": False,
         "own": _under_home(".cline", "skills"), "method": SYMLINK, "basis": "vendor docs"},
        {"name": "roo", "label": "Roo Code", "detect": [_under_home(".roo")], "shared": False,
         "own": _under_home(".roo", "skills"), "method": SYMLINK, "basis": "third-party table"},
        {"name": "kilo", "label": "Kilo Code", "detect": [_under_home(".kilo"), os.path.join(config_home(), "kilo"),
                                                         _under_home(".kilocode")],
         "shared": True, "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "qwen", "label": "Qwen Code", "detect": [_under_home(".qwen")], "shared": True,
         "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "antigravity", "label": "Google Antigravity",
         "detect": [os.path.join(gemini, name) for name in ("config", "antigravity", "antigravity-ide",
                                                            "antigravity-cli")],
         "shared": False, "own": os.path.join(gemini, "config", "skills"), "method": SYMLINK,
         "basis": "vendor docs"},
        {"name": "amp", "label": "Amp", "detect": [os.path.join(config_home(), "amp"), _under_home(".amp"),
                                             os.path.join(data_home(), "amp")],
         "shared": True, "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "goose", "label": "Goose", "detect": [os.path.join(config_home(), "goose"),
                                                 os.path.join(data_home(), "goose")], "shared": True,
         "own": None, "method": SYMLINK, "basis": "vendor docs"},
        {"name": "droid", "label": "Factory Droid", "detect": [_under_home(".factory")], "shared": False,
         "own": _under_home(".factory", "skills"), "method": SYMLINK, "basis": "third-party table"},
    ]


def shared_root():
    """The folder that holds the shared skills location. It belongs to no single agent."""
    return _under_home(".agents")


def skill_entry(skills_dir):
    """The path of our skill inside a skills folder."""
    return os.path.join(skills_dir, SKILL_NAME)


# ---------------------------------------------------------------- PATH

ZSH, BASH, FISH, OTHER = "zsh", "bash", "fish", "sh"
PATH_MARK = "# added by agentscan install (agentscan uninstall removes this line)"


def shell_name(shell=None):
    name = os.path.basename(shell if shell is not None else os.environ.get("SHELL") or "")
    return name if name in (ZSH, BASH, FISH) else OTHER


def _bin_for_shell():
    """The launcher folder as a shell would write it: $HOME-relative when it is under the home folder."""
    folder, home = bin_dir(), user_home().rstrip(os.sep)
    if folder.startswith(home + os.sep):
        return "$HOME/" + folder[len(home) + 1:].replace(os.sep, "/")
    return folder


def profile(shell=None, platform=None):
    """(shell, profile file, the exact line) that puts the launcher folder on PATH for this shell."""
    import sys  # noqa: PLC0415
    name = shell_name(shell)
    folder = _bin_for_shell()
    if name == FISH:
        return name, os.path.join(config_home(), "fish", "config.fish"), \
            'set -gx PATH "%s" $PATH  %s' % (folder, PATH_MARK)
    line = 'export PATH="%s:$PATH"  %s' % (folder, PATH_MARK)
    if name == ZSH:
        return name, os.path.join(os.environ.get("ZDOTDIR") or user_home(), ".zshrc"), line
    if name == BASH:
        # macOS terminals start login shells, which read .bash_profile and not .bashrc.
        login = (platform or sys.platform) == "darwin"
        return name, _under_home(".bash_profile" if login else ".bashrc"), line
    return name, _under_home(".profile"), line
