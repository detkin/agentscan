"""The HTML report: a self-contained page over a report document (scripts/reportdoc.py), and a paginated
index of reports. The same page serves a reader's team report and a person's private report.

Pages make no network request: CSS, JS and data are inline and a Content-Security-Policy meta tag
forbids everything else. They hold decrypted episode text, so they are as sensitive as the reader cache
(team reports) or the local data root (private reports) they are written into.
"""

import glob
import html
import os

import config as config_mod
import episodes as episodes_mod
import jsonio
import paths
import query
import reader
import reportdoc
from errors import UserError
from vault import layout

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(REPO, "templates")
INDEX_NAME = "index.html"
NOTICE = ("This page holds decrypted episode text and per-person numbers. Keep it on this machine: do not "
          "commit it, attach it, or share it with anyone who is not a reader of this vault.")
PRIVATE_NOTICE = "Your private report. It stays on this machine; nothing on this page is published."


def _template(name):
    try:
        with open(os.path.join(TEMPLATES, name), "r", encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        raise UserError("the report template is missing: %s" % os.path.join(TEMPLATES, name))


def _fill(template, title, data):
    css = _template("report.css")
    for slot in ("/*AGENTSCAN_DATA*/", "<!--AGENTSCAN_TITLE-->", "/*AGENTSCAN_CSS*/"):
        if template.count(slot) != 1:
            raise UserError("the report template is damaged (%s)" % slot)
    head, tail = template.split("/*AGENTSCAN_DATA*/")
    head = head.replace("<!--AGENTSCAN_TITLE-->", html.escape(title, quote=True)).replace("/*AGENTSCAN_CSS*/", css)
    return head + jsonio.embed_json(data) + tail


def render_report(doc):
    page = _fill(_template("report.html"), doc["meta"].get("title") or "AI Insights Report", doc)
    if page.count("/*AGENTSCAN_JS*/") != 1:
        raise UserError("the report template is damaged (/*AGENTSCAN_JS*/)")
    return page.replace("/*AGENTSCAN_JS*/", _template("report.js"))


def render_index(entries, subtitle="", empty=""):
    return _fill(_template("report_index.html"), "AI Insights Reports",
                 {"reports": entries, "subtitle": subtitle, "empty": empty})


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def entry(doc, href):
    """One row of the index."""
    meta = doc["meta"]
    return {"id": meta.get("id") or "", "title": meta.get("title") or "", "kind": meta.get("kind") or "team",
            "period_start": meta.get("period_start"), "period_end": meta.get("period_end"),
            "generated_at": meta.get("generated_at"), "people": [p["name"] for p in doc.get("people") or []],
            "sources": [dict((k, s[k]) for k in ("source", "tool_calls", "episodes")) for s in doc.get("sources") or []],
            "href": href}


# --- a reader's team report, from the cache ---

def _authored(report):
    sections = report.get("sections") if isinstance(report.get("sections"), dict) else {}
    return {key: sections.get(key) for key in ("comparison", "recommendations", "roles", "work_type_descriptions")}


def team_doc(index, report):
    """The document for a saved report: its people and window, counted from the reader cache."""
    persons = list(report.get("people") or [])
    flt = query.Filters(persons=[p for p in persons if any(x["person"] == p for x in index["people"])],
                        now=report["period_end"])
    flt.cutoff = report["period_start"]
    sc = query.scope(index, flt)
    known = dict((p["person"], p) for p in index["people"])
    people = [{"person": p, "name": known[p].get("name") or p, "role": known[p].get("role") or "",
               "teams": list(known[p].get("teams") or [])} for p in sc[reader.PUBLISHED]]
    meta = {"id": report.get("id") or "", "title": report.get("title") or "", "focus": report.get("focus") or "",
            "kind": "team", "period_start": report["period_start"], "period_end": report["period_end"],
            "generated_at": report.get("generated_at") or jsonio.now_iso(), "generated_by": report.get("generated_by") or "",
            "org": index.get("org") or "", "index_href": "../index.html", "notice": NOTICE}
    return reportdoc.report(meta, people, query.episode_rows(index, flt, sc), query.summary_docs(index, flt, sc),
                            query.coverage_rows(index, flt, sc), _authored(report))


def html_rel(report_id):
    return layout.clear(layout.report_html(report_id))


def reader_pages():
    """Write every cached report's page (rendered from the cache when the vault has none) and the index.
    Returns the result the command prints."""
    index = reader.load_index()
    entries, written = [], []
    for rid in reader.report_ids():
        report = reader.read_report(rid)["report"]
        if not isinstance(report, dict):
            continue
        doc = team_doc(index, report)
        path = reader.cache_path(html_rel(rid))
        if not os.path.isfile(path):
            write(path, render_report(doc))
            written.append(path)
        entries.append(entry(doc, layout.report_page_href(rid)))
    out = paths.reader_cache(layout.REPORTS_DIR, INDEX_NAME)
    write(out, render_index(entries, subtitle="Reports in the vault%s" % (" of " + index["org"] if index.get("org") else ""),
                            empty="Write one with the report mode, then run sync."))
    return {"index": out, "reports": len(entries), "rendered": written, "warning": NOTICE}


# --- a person's private report, from the local data root ---

def _local_summaries():
    out = []
    for path in sorted(glob.glob(paths.summary_file("*"))):
        doc = jsonio.read_json(path)
        if isinstance(doc, dict):
            out.append(doc)
    return out


def me_doc(start, end, title):
    """One person's document over their own analysed episodes in [start, end]."""
    cfg = config_mod.load()
    ident = config_mod.identity(cfg)
    person = config_mod.person(cfg)
    if not episodes_mod.exists():
        raise UserError("no episodes yet; run the analyze mode first")
    rows = [dict(e, person=person) for e in episodes_mod.load()
            if e.get("sensitivity") == "ok" and start <= (e.get("started") or "") <= end]
    summaries = [dict(s, person=person) for s in _local_summaries()
                 if start[:7] <= (s.get("period") or "") <= end[:7]]
    lines = [line for line in (jsonio.read_jsonl(paths.coverage_file()) if os.path.isfile(paths.coverage_file()) else [])
             if (line.get("captured_end") or "") >= start]
    recs = [{"title": t["title"], "person": person, "what": t["why"], "how": "", "examples": [], "tools": [],
             "evidence": "From the %s narrative." % s.get("period"), "adopters": []}
            for s in summaries for t in (s.get("narrative") or {}).get("try_next") or []]
    meta = {"id": "", "title": title, "focus": "", "kind": "individual", "period_start": start, "period_end": end,
            "generated_at": jsonio.now_iso(), "generated_by": "", "org": "", "index_href": INDEX_NAME,
            "notice": PRIVATE_NOTICE}
    people = [{"person": person, "name": ident.get("name") or person, "role": ident.get("role") or "",
               "teams": list(ident.get("teams") or [])}]
    return reportdoc.report(meta, people, rows, summaries, lines, {"recommendations": recs})


def me_page(start, end, name, title):
    """Write local/reports/html/{name}.html and the index of private reports beside it."""
    doc = me_doc(start, end, title)
    path = paths.report_pages_dir(name + ".html")
    write(path, render_report(doc))
    jsonio.write_json(paths.report_pages_dir(name + ".json"), entry(doc, name + ".html"))
    entries = [jsonio.read_json(p) for p in sorted(glob.glob(paths.report_pages_dir("*.json")))]
    index = paths.report_pages_dir(INDEX_NAME)
    write(index, render_index([e for e in entries if isinstance(e, dict)], subtitle="Your private reports",
                              empty="Run the me mode to write one."))
    totals = doc["totals"]
    return {"path": path, "index": index, "episodes": totals["episodes"], "sessions": totals["sessions"],
            "period_start": start, "period_end": end}

