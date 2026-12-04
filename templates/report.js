"use strict";
// Renders the report document (scripts/reportdoc.py) the way Pulse's AI Insights report does: header,
// role and team filters, totals, two donut charts with view toggles, then tabs of expandable cards.
// Every string reaches the page through textContent; nothing is parsed as HTML.
(function () {
  var DATA = JSON.parse(document.getElementById("report-data").textContent);
  var PALETTE = ["#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#ef4444", "#06b6d4", "#ec4899", "#84cc16",
                 "#6366f1", "#14b8a6", "#f97316", "#a855f7", "#0ea5e9", "#22c55e", "#eab308", "#64748b"];
  var SOURCE_LABELS = {"claude-code": "Claude Code (CLI)", "claude-cowork": "Claude Cowork", "codex": "Codex",
                       "gemini-cli": "Gemini CLI", "cursor": "Cursor", "cursor-agent": "Cursor agent",
                       "copilot-cli": "Copilot CLI", "copilot-vscode": "Copilot (VS Code agent)",
                       "copilot-chat": "Copilot chat", "opencode": "OpenCode", "qwen-code": "Qwen Code"};
  var KIND_CLASS = {skill: "c-green", mcp: "c-blue", agent: "c-purple", client: "c-teal"};
  var state = {role: "", team: "", personPie: "", workPie: "", tab: "", open: {}};

  // --- small helpers ---
  function h(tag, attrs) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "style") el.setAttribute("style", v);
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { add(el, c); }); return; }
    el.appendChild(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
  }
  function pct(part, total) { return total > 0 ? Math.round(part / total * 100) : 0; }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
  function fmtTokens(n) {
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
    return String(n);
  }
  function fmtDate(iso, withYear) {
    if (!iso) return "";
    var opts = {month: "short", day: "numeric", timeZone: "UTC"};
    if (withYear) opts.year = "numeric";
    return new Date(iso).toLocaleDateString(undefined, opts);
  }
  function sourceLabel(s) { return SOURCE_LABELS[s] || s; }
  function colorFor(label) {
    var hash = 0;
    for (var i = 0; i < label.length; i++) hash = (hash * 31 + label.charCodeAt(i)) >>> 0;
    return PALETTE[hash % PALETTE.length];
  }
  function badge(cls, text) { return h("span", {"class": "badge " + cls, text: text}); }
  function median(values) {
    var v = values.slice().sort(function (a, b) { return a - b; });
    if (!v.length) return 0;
    var mid = Math.floor(v.length / 2);
    return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
  }

  // --- which slice of the report is on screen (role or team filter) ---
  function current() {
    var base = DATA;
    var section = null, people = base.people;
    if (state.team) {
      section = base.team_sections.filter(function (s) { return s.name === state.team; })[0];
      people = base.people.filter(function (p) { return p.teams.indexOf(state.team) >= 0; });
    } else if (state.role) {
      section = base.role_sections.filter(function (s) { return s.category === state.role; })[0];
      people = base.people.filter(function (p) { return p.role_category === state.role; });
    }
    if (!section) return base;
    var names = {};
    people.forEach(function (p) { names[p.name] = true; });
    var out = Object.assign({}, base, section.doc, {people: people});
    if (base.comparison) {
      out.comparison = Object.assign({}, base.comparison, {summary: "", highlights: [],
        assessments: base.comparison.assessments.filter(function (a) { return names[a.name]; })});
    }
    if (base.recommendations) {
      out.recommendations = {problems: [], items: base.recommendations.items.filter(function (r) { return names[r.person]; })
        .map(function (r) { return Object.assign({}, r, {adopters: r.adopters.filter(function (a) { return names[a.name]; })}); })};
    }
    return out;
  }

  // --- header ---
  function header() {
    var m = DATA.meta;
    var subtitle = h("p", {"class": "subtitle"}, h("span", {text: m.title || ""}),
      m.kind ? badge("c-blue", m.kind === "individual" ? "Individual" : "Team") : null);
    var people = DATA.people.map(function (p) {
      return h("span", {"class": "chip-person"}, h("b", {text: p.name}), p.role ? h("span", {style: "opacity:.6", text: "· " + p.role}) : null);
    });
    var meta = h("section", {"class": "meta"},
      h("div", {"class": "row"}, "📅 ", h("b", {text: fmtDate(m.period_start, true) + " – " + fmtDate(m.period_end, true)})),
      people.length ? h("div", {"class": "row"}, "👥 ", people) : null,
      h("div", {"class": "row full"}, "🕒 Generated " + new Date(m.generated_at).toLocaleString() +
        (m.generated_by ? " by " + m.generated_by : "") + (m.org ? " · vault " + m.org : "")));
    return [h("div", {"class": "crumbs"}, m.index_href ? h("a", {href: m.index_href, text: "AI Insights reports"}) : "AI Insights", " / Report"),
      h("div", {style: "margin-bottom:24px"}, h("h1", {text: "AI Insights Report"}), subtitle,
        m.focus ? h("p", {"class": "focus"}, "🧭 ", h("b", {text: "Focus: "}), m.focus) : null), meta];
  }

  function filterChips() {
    var rows = [];
    var roles = {}, teams = {};
    DATA.people.forEach(function (p) {
      if (p.role_category) (roles[p.role_category] = roles[p.role_category] || []).push(p.name);
      p.teams.forEach(function (t) { (teams[t] = teams[t] || []).push(p.name); });
    });
    function chips(label, map, key) {
      var names = Object.keys(map).sort();
      if (!names.length) return null;
      var all = h("button", {"class": "fchip" + (state[key] ? "" : " on"), text: "All", onclick: function () { pick(key, ""); }});
      return h("div", {"class": "filters"}, h("span", {"class": "label", text: label}), all, names.map(function (n) {
        return h("button", {"class": "fchip" + (state[key] === n ? " on" : ""), title: map[n].join(", "),
          onclick: function () { pick(key, n); }}, n, h("span", {"class": "n", text: String(map[n].length)}));
      }));
    }
    if (DATA.people.length > 1) {
      rows.push(chips("Role", roles, "role"));
      rows.push(chips("Team", teams, "team"));
    }
    return rows;
  }
  function pick(key, value) {
    state.role = key === "role" ? value : "";
    state.team = key === "team" ? value : "";
    draw();
  }

  function totals(doc) {
    var t = doc.totals;
    function tile(value, label, cls, icon) {
      return h("div", {"class": "tile"}, h("div", {"class": "v", text: value}),
        h("div", {"class": "l"}, h("span", {"class": "dot " + cls, text: icon}), label));
    }
    return h("div", {"class": "totals"}, tile(String(t.episodes), "Sessions", "c-purple", "▤"),
      tile(String(t.projects), "Projects", "c-teal", "▣"), tile(String(t.tool_calls), "Tool calls", "c-amber", "⚒"),
      tile(fmtTokens(t.tokens), "Tokens", "c-green", "◈"));
  }

  // --- charts ---
  function weightOf(doc) { return doc.totals.tool_calls > 0; }
  // A breakdown is weighted by tool calls, or by episodes when its own items carry none (workflows
  // saved without their episode ids), so its bars and slices never collapse to 0/0.
  function weigher(items) {
    var byTools = items.some(function (x) { return x.tool_calls > 0; });
    return function (x) { return byTools ? x.tool_calls : x.episodes; };
  }
  function pies(doc) {
    var work = [];
    if (doc.workflows.length) work.push({key: "workflows", toggle: "Work", labels: doc.workflows.map(function (x) { return x.title; }), data: doc.workflows.map(weigher(doc.workflows))});
    if (doc.work_types.length) work.push({key: "types", toggle: "Type", labels: doc.work_types.map(function (x) { return x.label; }), data: doc.work_types.map(weigher(doc.work_types))});
    if (doc.projects.length) work.push({key: "projects", toggle: "Project", labels: doc.projects.map(function (x) { return x.name; }), data: doc.projects.map(weigher(doc.projects))});
    var people = [];
    if (doc.people.length > 1) {
      var names = doc.people.map(function (p) { return p.name; });
      var tokens = doc.people.map(function (p) { return p.doc.totals.tokens; });
      var sessions = doc.people.map(function (p) { return p.doc.totals.episodes; });
      var time = doc.people.map(function (p) { return p.doc.totals.wall_time_seconds; });
      if (tokens.some(Boolean)) people.push({key: "tokens", toggle: "Tokens", labels: names, data: tokens});
      if (sessions.some(Boolean)) people.push({key: "sessions", toggle: "Sessions", labels: names, data: sessions});
      if (time.some(Boolean)) people.push({key: "time", toggle: "Time", labels: names, data: time});
    }
    return {work: work, people: people};
  }
  function chosen(list, key) { return list.filter(function (p) { return p.key === key; })[0] || list[0] || null; }

  function donut(pie) {
    var total = pie.data.reduce(function (a, b) { return a + b; }, 0);
    var size = 300, r = 140, inner = 80, cx = size / 2, cy = size / 2;
    var NS = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + size + " " + size);
    svg.setAttribute("width", size); svg.setAttribute("height", size);
    var angle = -Math.PI / 2;
    pie.labels.forEach(function (label, i) {
      var v = pie.data[i];
      if (!(v > 0) || !(total > 0)) return;
      var sweep = v / total * Math.PI * 2;
      var path = document.createElementNS(NS, sweep >= Math.PI * 2 - 1e-6 ? "circle" : "path");
      if (path.tagName === "circle") {
        path.setAttribute("cx", cx); path.setAttribute("cy", cy); path.setAttribute("r", (r + inner) / 2);
        path.setAttribute("fill", "none"); path.setAttribute("stroke", colorFor(label)); path.setAttribute("stroke-width", r - inner);
      } else {
        var a0 = angle, a1 = angle + sweep, large = sweep > Math.PI ? 1 : 0;
        var p = function (rad, a) { return (cx + rad * Math.cos(a)).toFixed(2) + " " + (cy + rad * Math.sin(a)).toFixed(2); };
        path.setAttribute("d", "M " + p(r, a0) + " A " + r + " " + r + " 0 " + large + " 1 " + p(r, a1) +
          " L " + p(inner, a1) + " A " + inner + " " + inner + " 0 " + large + " 0 " + p(inner, a0) + " Z");
        path.setAttribute("fill", colorFor(label));
      }
      var title = document.createElementNS(NS, "title");
      title.textContent = label + " · " + pct(v, total) + "%";
      path.appendChild(title);
      svg.appendChild(path);
      if (v / total >= 0.05) {
        var mid = angle + sweep / 2, rad = (r + inner) / 2;
        var t = document.createElementNS(NS, "text");
        t.setAttribute("x", cx + rad * Math.cos(mid)); t.setAttribute("y", cy + rad * Math.sin(mid) + 4);
        t.setAttribute("text-anchor", "middle"); t.setAttribute("font-size", "12"); t.setAttribute("fill", "#fff");
        t.setAttribute("font-weight", "600");
        t.textContent = pct(v, total) + "%";
        svg.appendChild(t);
      }
      angle += sweep;
    });
    return svg;
  }
  function legend(pie) {
    var total = pie.data.reduce(function (a, b) { return a + b; }, 0);
    var entries = pie.labels.map(function (l, i) { return {label: l, value: pie.data[i]}; })
      .filter(function (e) { return e.value > 0; }).sort(function (a, b) { return b.value - a.value; }).slice(0, 12);
    return h("ul", {"class": "legend"}, entries.map(function (e) {
      return h("li", {title: e.label + " · " + pct(e.value, total) + "%"}, h("span", {"class": "sw", style: "background:" + colorFor(e.label)}),
        h("span", {"class": "t", text: e.label}));
    }));
  }
  function chartCard(title, list, pie, key) {
    var toggle = list.length > 1 ? h("div", {"class": "toggle"}, list.map(function (p) {
      return h("button", {"class": p.key === pie.key ? "on" : "", text: p.toggle, onclick: function () { state[key] = p.key; draw(); }});
    })) : null;
    return h("div", {"class": "card chart"}, h("div", {"class": "chart-head"}, h("div", {"class": "eyebrow", text: title}), toggle),
      h("div", {"class": "chart-body"}, legend(pie), h("div", {"class": "donut"}, donut(pie))));
  }

  // --- cards ---
  function expandable(id, headerKids, bodyKids, expandedKids) {
    var open = !!state.open[id];
    var chev = h("span", {"class": "chev" + (open ? " open" : ""), text: "▶"});
    var head = h("div", {"class": "xhead click", role: "button", tabindex: "0", "aria-expanded": String(open),
      onclick: function () { state.open[id] = !open; draw(); },
      onkeydown: function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); state.open[id] = !open; draw(); } }},
      chev, h("div", {"class": "xmain"}, headerKids));
    return h("div", {"class": "xcard"}, head, bodyKids ? h("div", {"class": "xbody ind"}, bodyKids) : null,
      open ? h("div", {"class": "xexp ind"}, expandedKids) : null);
  }
  function chipToggle(id, list, cls, word, prefix) {
    if (!list.length) return {chip: null, tags: null};
    var key = id + ":" + word, on = !!state.open[key];
    var chip = h("button", {"class": "badge " + cls, onclick: function (e) { e.stopPropagation(); state.open[key] = !on; draw(); },
      onkeydown: function (e) { e.stopPropagation(); }}, plural(list.length, word) + (on ? " ▾" : " ▸"));
    var tags = on ? h("div", {"class": "tags"}, list.map(function (x) { return badge(cls, prefix + x); })) : null;
    return {chip: chip, tags: tags};
  }
  // A card lists episode ids into DATA.episodes; pages saved before that embedded the episodes themselves.
  function episodesOf(items) {
    return (items || []).map(function (e) { return typeof e === "string" ? (DATA.episodes || {})[e] : e; })
      .filter(Boolean);
  }
  function evidenceList(ids, more) {
    var items = episodesOf(ids);
    if (!items.length) return h("div", {"class": "empty", text: "No session drill-down available."});
    return h("div", null, h("p", {"class": "sub", text: "Sessions"}), h("div", {"class": "ev"}, items.map(function (e) {
      return h("div", {"class": "ev-row"}, h("div", {style: "min-width:0"}, h("div", {"class": "ev-obj", text: e.objective || "(unclassified)"}),
        e.summary ? h("div", {"class": "ev-sum", text: e.summary}) : null,
        h("div", {"class": "ev-meta"}, badge("c-teal", sourceLabel(e.source)), e.activity ? badge("c-gray", e.activity) : null,
          e.project ? badge("c-gray", e.project) : null, DATA.people.length > 1 && e.author ? badge("c-purple", e.author) : null,
          h("span", {text: fmtDate(e.date)}))),
        h("div", {"class": "ev-num", text: e.tool_calls + " calls · " + fmtTokens(e.tokens)}));
    }), more ? h("div", {"class": "more", text: "and " + more + " more"}) : null));
  }
  function shareLine(people, total) {
    if (!people || !people.length) return null;
    return h("span", {text: "· " + people.map(function (p) { return p.name + " " + pct(p.tokens, total) + "%"; }).join(", ")});
  }
  function teamsOf(people) {
    var map = {};
    DATA.people.forEach(function (p) { map[p.name] = p.teams; });
    var out = {};
    (people || []).forEach(function (p) { (map[p.name] || []).forEach(function (t) { out[t] = true; }); });
    return Object.keys(out).sort();
  }
  function workCard(id, title, item, share, showPeople) {
    var skills = chipToggle(id, item.skills || [], "c-green", "skill", "skill: ");
    var mcps = chipToggle(id, item.mcp_servers || [], "c-blue", "MCP", "MCP: ");
    var projects = chipToggle(id, item.projects || [], "c-teal", "project", "project: ");
    var teams = chipToggle(id, showPeople ? teamsOf(item.people) : [], "c-purple", "team", "team: ");
    var headerKids = h("div", {"class": "xrow"}, h("div", {"class": "xtitle", text: title}),
      h("div", {"class": "xright"}, skills.chip, mcps.chip, projects.chip, teams.chip, h("span", {"class": "share", text: share + "%"})));
    var body = [item.description ? h("div", {"class": "desc", text: item.description}) : null,
      h("div", {"class": "statline"}, plural(item.sessions || 0, "session"), " · ", fmtTokens(item.tokens || 0) + " tokens",
        item.days ? " · " + plural(item.days, "day") : null, showPeople ? shareLine(item.people, item.tokens) : null),
      skills.tags, mcps.tags, projects.tags, teams.tags];
    return expandable(id, headerKids, body, evidenceList(item.evidence, item.evidence_more));
  }

  // --- tabs ---
  function peoplePane(doc, personKey) {
    var comp = doc.comparison || {assessments: [], problems: [], summary: "", highlights: []};
    function metric(p) {
      var t = p.doc.totals;
      return personKey === "sessions" ? t.episodes : personKey === "time" ? t.wall_time_seconds : t.tokens;
    }
    var total = doc.people.reduce(function (a, p) { return a + metric(p); }, 0);
    var med = median(doc.people.map(function (p) { return p.doc.totals.episodes; }));
    var sorted = doc.people.slice().sort(function (a, b) { return b.doc.totals.tokens - a.doc.totals.tokens; });
    var cards = sorted.map(function (p) {
      var a = comp.assessments.filter(function (x) { return x.name === p.name; })[0] || null;
      var aug = p.doc.augmentations;
      var id = "person:" + p.person;
      var skills = chipToggle(id, aug.filter(function (x) { return x.kind === "skill"; }).map(function (x) { return x.name; }), "c-green", "skill", "skill: ");
      var mcps = chipToggle(id, aug.filter(function (x) { return x.kind === "mcp"; }).map(function (x) { return x.name; }), "c-blue", "MCP", "MCP: ");
      var projects = chipToggle(id, p.doc.projects.map(function (x) { return x.name; }), "c-teal", "project", "project: ");
      var teams = chipToggle(id, p.teams, "c-purple", "team", "team: ");
      var low = med > 0 && p.doc.totals.episodes < med * 0.3;
      var t = p.doc.totals;
      var headerKids = h("div", {"class": "xrow"}, h("div", {"class": "xtitle"}, h("b", {text: p.name}),
        a && a.pattern ? h("span", {style: "margin-left:8px"}, "◉ ", a.pattern) : null,
        low ? h("span", {style: "margin-left:8px"}, badge("c-amber", "well below team average")) : null),
        h("div", {"class": "xright"}, skills.chip, mcps.chip, projects.chip, teams.chip,
          h("span", {"class": "share", text: pct(metric(p), total) + "%"})));
      var body = [a && a.assessment ? h("p", {"class": "desc", style: "margin:0", text: a.assessment}) : null,
        h("div", {"class": "statline", text: [plural(t.episodes, "session"), fmtTokens(t.tokens) + " tokens", plural(t.tool_calls, "tool call"),
          plural(p.doc.sources.length, "source"), plural(t.projects, "project"), plural(p.doc.workflows.length, "workflow")].join(" · ")}),
        skills.tags, mcps.tags, projects.tags, teams.tags];
      var exp = [aug.length ? h("div", null, h("p", {"class": "sub", text: "Assets used"}), h("div", {"class": "tags"},
          aug.map(function (x) { return h("span", {"class": "badge " + (KIND_CLASS[x.kind] || "c-gray")}, x.name, h("span", {style: "opacity:.7;margin-left:4px", text: "×" + x.calls})); }))) : null,
        a && a.strengths.length ? h("div", null, h("p", {"class": "sub", text: "Strengths"}), h("div", {"class": "tags"}, a.strengths.map(function (s) { return badge("c-green", s); }))) : null,
        a && a.growth_areas.length ? h("div", null, h("p", {"class": "sub", text: "Ideas to improve"}), h("ul", {"class": "plain"},
          a.growth_areas.map(function (g) { return h("li", null, "💡 ", g); }))) : null];
      if (!exp.some(Boolean)) exp = [h("div", {"class": "empty", text: "No further detail recorded."})];
      return expandable(id, headerKids, body, exp);
    });
    return [comp.problems.length ? h("div", {"class": "alert amber"}, h("b", {text: "Comparison is incomplete"}), comp.problems.join("; ")) : null,
      comp.summary ? h("p", {"class": "lead", text: comp.summary}) : null,
      comp.highlights.length ? h("ul", {"class": "hl"}, comp.highlights.map(function (x) { return h("li", {text: x}); })) : null, cards];
  }
  function recPane(recs) {
    return [h("p", {"class": "lead", text: "Tools and practices one person already uses to good effect that teammates doing similar work could pick up."}),
      recs.items.map(function (r, i) {
        var headerKids = h("div", {"class": "xrow"}, h("div", {"class": "xtitle", text: r.title}), r.person ? badge("c-blue", r.person) : null);
        var body = [r.what ? h("p", {"class": "desc", style: "margin:0", text: r.what}) : null,
          r.evidence ? h("p", {"class": "more", style: "margin:8px 0 0", text: r.evidence}) : null,
          r.tools.length ? h("div", {"class": "tags"}, r.tools.map(function (t) { return badge(KIND_CLASS[t.kind] || "c-gray", (t.kind ? t.kind + ": " : "") + t.name); })) : null];
        var exp = [r.how ? h("div", null, h("p", {"class": "sub", text: "How they do it"}), h("p", {"class": "desc", style: "margin:0", text: r.how})) : null,
          r.examples.length ? h("div", null, h("p", {"class": "sub", text: "Examples"}), h("ul", {"class": "plain"}, r.examples.map(function (e) { return h("li", null, "› ", e); }))) : null,
          r.adopters.length ? h("div", null, h("p", {"class": "sub", text: "Who else could benefit"}), h("ul", {"class": "plain"}, r.adopters.map(function (a) {
            return h("li", null, h("b", {text: a.name}), a.reason ? " — " + a.reason : "", a.first_steps ? h("div", {"class": "more", text: "First steps: " + a.first_steps}) : null);
          }))) : null];
        if (!exp.some(Boolean)) exp = [h("div", {"class": "empty", text: "No further detail recorded."})];
        return expandable("rec:" + i, headerKids, body, exp);
      })];
  }
  function detailsPane(doc) {
    var byTools = weightOf(doc), weight = byTools ? doc.totals.tool_calls : doc.totals.episodes;
    var out = [];
    if (doc.sources.length) {
      out.push(h("section", null, h("h3", {"class": "sec", text: "Where it happened"}), h("div", {"class": "srcs"}, doc.sources.map(function (s) {
        return h("div", {"class": "src"}, h("span", {"class": "d"}), h("b", {text: sourceLabel(s.source)}),
          h("span", {"class": "desc", text: pct(byTools ? s.tool_calls : s.episodes, weight) + "%"}), s.tier === "thin" ? badge("c-amber", "can't see inside") : null);
      }))));
    }
    if (DATA.coverage && DATA.coverage.sources.length) out.push(timeline(DATA.coverage));
    if (doc.private.episodes > 0) {
      out.push(h("div", {"class": "alert blue"}, h("b", {text: "🔒 Kept private"}), doc.private.episodes + " personal session(s) (" +
        doc.private.tool_calls + " tool calls) were counted in the totals but never broken out."));
    }
    if (doc.augmentations.length) out.push(augmentationsSection(doc));
    if (doc.work_mix.length) {
      out.push(h("section", null, h("h3", {"class": "sec", text: "What the AI did"}), h("div", {"class": "bars"}, doc.work_mix.map(function (b) {
        return h("div", {"class": "bar-row"}, h("div", {"class": "n", text: b.label}), h("div", {"class": "track"},
          h("div", {"class": "fill", style: "width:" + pct(b.calls, doc.totals.tool_calls) + "%"})), h("div", {"class": "c", text: String(b.calls)}));
      }))));
    }
    return out;
  }
  function timeline(cov) {
    var a = Date.parse(cov.period_start), b = Date.parse(cov.period_end), span = Math.max(1, b - a);
    return h("section", null, h("h3", {"class": "sec", text: "Data coverage"}), h("div", {"class": "card", style: "padding:16px"},
      h("div", {"class": "timeline"}, cov.sources.map(function (s) {
        return h("div", {"class": "tl-row"}, h("div", {"class": "n", text: sourceLabel(s.source)}), h("div", {"class": "track"}, s.covered.map(function (c) {
          var left = (Date.parse(c.start) - a) / span * 100, width = Math.max(0.5, (Date.parse(c.end) - Date.parse(c.start)) / span * 100);
          return h("div", {"class": "span", style: "left:" + left.toFixed(2) + "%;width:" + width.toFixed(2) + "%", title: fmtDate(c.start) + " – " + fmtDate(c.end)});
        })));
      }), h("div", {"class": "tl-axis"}, h("span", {text: fmtDate(cov.period_start, true)}), h("span", {text: fmtDate(cov.period_end, true)})))));
  }
  function augmentationsSection(doc) {
    var everyone = doc.people.map(function (p) { return p.name; });
    return h("section", null, h("h3", {"class": "sec", text: "Skills, MCP servers and agents"}), h("div", {"class": "pane", style: "padding-top:0"},
      doc.augmentations.map(function (x) {
        var id = "aug:" + x.kind + ":" + x.name;
        var headerKids = h("div", {"class": "xrow"}, h("div", {"class": "xtitle"}, badge(KIND_CLASS[x.kind] || "c-gray", x.kind), " ", x.name),
          h("div", {"class": "xright"}, h("span", {"class": "desc", text: plural(x.sessions, "session") + " · " + plural(x.calls, "call")})));
        var users = x.people.map(function (p) { return p.name; });
        var missing = everyone.filter(function (n) { return users.indexOf(n) < 0; });
        var exp = [everyone.length > 1 ? h("div", null, h("p", {"class": "sub", text: "Who uses it"}), h("div", {"class": "tags"},
            x.people.map(function (p) { return badge("c-gray", p.name + " ×" + p.calls); }))) : null,
          everyone.length > 1 && missing.length ? h("div", null, h("p", {"class": "sub", text: "Not using it yet"}), h("div", {"class": "tags"},
            missing.map(function (n) { return badge("c-amber", n); }))) : null, evidenceList(x.evidence, x.evidence_more)];
        return expandable(id, headerKids, null, exp);
      })));
  }

  function tabs(doc, personKey) {
    var items = [];
    if (doc.comparison && doc.people.length > 1) items.push({key: "people", label: "Per-person summary", render: function () { return peoplePane(doc, personKey); }});
    if (doc.workflows.length) {
      var wf = weigher(doc.workflows), wt = doc.workflows.reduce(function (a, x) { return a + wf(x); }, 0);
      items.push({key: "workflows", label: "Work in motion", render: function () {
        return doc.workflows.map(function (x, i) { return workCard("wf:" + i + x.title, x.title, x, pct(wf(x), wt), doc.people.length > 1); });
      }});
    }
    if (doc.work_types.length) {
      var ty = weigher(doc.work_types), tt = doc.work_types.reduce(function (a, x) { return a + ty(x); }, 0);
      items.push({key: "types", label: "Type of work", render: function () {
        return doc.work_types.map(function (x) { return workCard("wt:" + x.label, x.label, x, pct(ty(x), tt), doc.people.length > 1); });
      }});
    }
    if (doc.recommendations && doc.recommendations.items.length) items.push({key: "recs", label: "Recommendations", render: function () { return recPane(doc.recommendations); }});
    items.push({key: "details", label: "More detail", render: function () { return detailsPane(doc); }});
    var active = items.filter(function (i) { return i.key === state.tab; })[0] || items[0];
    return [h("div", {"class": "tabs", role: "tablist"}, items.map(function (i) {
      return h("button", {"class": i === active ? "on" : "", role: "tab", text: i.label, onclick: function () { state.tab = i.key; draw(); }});
    })), h("div", {"class": "pane", role: "tabpanel"}, active.render())];
  }

  function draw() {
    var doc = current();
    var root = document.getElementById("app");
    root.textContent = "";
    var p = pies(doc);
    var personPie = chosen(p.people, state.personPie), workPie = chosen(p.work, state.workPie);
    var charts = (personPie || workPie) ? h("section", {"class": "charts" + (personPie && workPie ? " two" : "")},
      personPie ? chartCard("Work by person", p.people, personPie, "personPie") : null,
      workPie ? chartCard("Work breakdown", p.work, workPie, "workPie") : null) : null;
    add(root, [header(), filterChips(), totals(doc), charts, tabs(doc, personPie ? personPie.key : "tokens"),
      h("p", {"class": "foot", text: DATA.meta.notice || ""})]);
  }
  draw();
})();
