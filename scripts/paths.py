"""Every local path agentscan uses. Nothing else builds a path under the data root.

The data root is `AGENTSCAN_HOME`, or `~/.agentscan` when that is unset. It can never be inside
this repository: `home()` refuses, so no command can write user data into the system layer.
"""

import os
import re

from errors import UserError

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_checked = {}


def inside(child, parent):
    """True when `child` is `parent` or lies under it, with symlinks resolved."""
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def home():
    """The data root as an absolute path. Raises UserError when it would be inside the repository."""
    raw = os.environ.get("AGENTSCAN_HOME") or os.path.join(os.path.expanduser("~"), ".agentscan")
    root = os.path.abspath(os.path.expanduser(raw))
    if root not in _checked:
        _checked[root] = inside(root, REPO)
    if _checked[root]:
        raise UserError("the data root %s is inside the agentscan repository; point AGENTSCAN_HOME at a "
                        "folder outside it (the default is ~/.agentscan)" % root)
    return root


def _p(*parts):
    return os.path.join(home(), *parts)


def config_file():
    return _p("config.json")


def reader_key():
    return _p("keys", "reader.key")


def keys_dir():
    """Where the reader key lives, and where unwrapped scope keys are handed to `age` for the length
    of one decryption (a 0600 file that is deleted straight after)."""
    return _p("keys")


def local(*parts):
    return _p("local", *parts)


def threads_dir():
    return local("threads")


def thread_file(source, thread):
    return local("threads", source, thread + ".json")


def coverage_file():
    return local("coverage.jsonl")


def inventory_file():
    return local("inventory.json")


def batches_dir():
    return local("batches")


def batch_file(number):
    return local("batches", "%03d.json" % number)


def analysis_episodes():
    return local("analysis", "episodes.jsonl")


def analysis_dir():
    """Folder the analyze mode writes into: the episodes file and the narratives."""
    return local("analysis")


def narrative_dir():
    """Folder of the narratives; its parent is the folder of the analysis file."""
    return local("analysis", "narrative")


def narrative_file(period):
    return local("analysis", "narrative", period + ".json")


def episodes_file():
    return local("episodes.jsonl")


def summaries_dir():
    return local("summaries")


def summary_file(period):
    return local("summaries", period + ".json")


def reports_dir():
    return local("reports")


def report_pages_dir(*parts):
    """The person's private report pages (`report me`) and their index."""
    return local("reports", "html", *parts)


def shared_dir(*parts):
    return local("shared", *parts)


def publish_state_file():
    """What the last publish from this data root wrote (plaintext hashes, scope-key fingerprint)."""
    return local("publish-state.json")


def published_dir(*parts):
    """Plaintext copy of what the last publish sent, kept to show what changed since."""
    return local("published", *parts)


def auto_state_file():
    """What the last automatic tick did, step by step. Counts, names and times only."""
    return local("auto.json")


def auto_log_file():
    """Human-readable lines appended by every automatic tick."""
    return local("auto.log")


def auto_lock_file():
    """Held exclusively while a tick runs, so only one does."""
    return local("auto.lock")


def auto_notice_file():
    """Things automatic mode needs the person for, shown at their next session start."""
    return local("auto-notice.json")


def auto_work_file():
    """The work order for one unattended analysis run: thread hashes and paths, never prompt text."""
    return local("auto-analyze.json")


def auto_publishes_file():
    """One line per automatic publish: what was sent, for `auto log`."""
    return local("auto-publishes.jsonl")


def cache(*parts):
    return _p("cache", *parts)


def seen_readers_file():
    """Who could read this person's files when they were last told, kept to name additions and removals."""
    return cache("seen-readers.json")


def readers_watch_file():
    """When `auto notice` last looked at the vault for reader changes (at most once an hour)."""
    return cache("readers-watch.json")


def reader_cache(*parts):
    return cache("reader", *parts)


def reader_cache_building():
    """Where `sync` builds the next reader cache before swapping it in."""
    return cache("reader.building-%d" % os.getpid())


def reader_index_file():
    return reader_cache("index.json")


def person_slug(email):
    """ann.lee@x.com -> ann-lee-x-com"""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]", "-", (email or "").strip().lower())).strip("-")
