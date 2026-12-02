"""Every local path agentscan uses. Nothing else builds a path under the data root."""

import os
import re


def home():
    return os.environ.get("AGENTSCAN_HOME") or os.path.join(os.path.expanduser("~"), ".agentscan")


def _p(*parts):
    return os.path.join(home(), *parts)


def config_file():
    return _p("config.json")


def reader_key():
    return _p("keys", "reader.key")


def local(*parts):
    return _p("local", *parts)


def threads_dir():
    return local("threads")


def coverage_file():
    return local("coverage.jsonl")


def inventory_file():
    return local("inventory.json")


def batches_dir():
    return local("batches")


def analysis_episodes():
    return local("analysis", "episodes.jsonl")


def narrative_file(period):
    return local("analysis", "narrative", period + ".json")


def episodes_file():
    return local("episodes.jsonl")


def summary_file(period):
    return local("summaries", period + ".json")


def reports_dir():
    return local("reports")


def shared_dir(*parts):
    return local("shared", *parts)


def cache(*parts):
    return _p("cache", *parts)


def reader_cache(*parts):
    return cache("reader", *parts)


def person_slug(email):
    """ann.lee@x.com -> ann-lee-x-com"""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]", "-", (email or "").strip().lower())).strip("-")
