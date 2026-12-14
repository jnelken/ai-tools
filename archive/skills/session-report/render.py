#!/usr/bin/env python3
"""Render the session-report page from collect.py output plus the model's grouping.

Usage: render.py SESSIONS_JSON REPORT_JSON OUT_HTML

REPORT_JSON (written by the model):
  {"headline": "one-sentence finding",
   "groups": [{"goal": "...", "summary": "1-2 sentences: where this goal stands",
               "sessions": [{"terminal_id": "...", "doing": "what it is doing now"}]}]}

Layout: one foldable section per goal. Inside it, sessions form a tree from the
agent-tree spawn log (collect.py's `parent_terminal_id`): each session sits, foldable,
under the open session that started it, and a child always follows its parent's goal.
Orchestrators (a root checkout or a no-checkout session) are highlighted.

Every collected session appears exactly once: ids the model left out go to
"Unassigned", ids it invented or repeated are dropped and listed in the footer.
Prints a one-line JSON summary for notify.py.
"""

import json
import sys
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
STATE_ORDER = {"blocked": 0, "working": 1, "starting": 2, "idle": 3}
ROLE_ORDER = {"orchestrator": 0, "worker": 1, "reviewer": 2}
UNASSIGNED = "Unassigned / unclear"


def e(v):
    return escape("" if v is None else str(v), quote=True)


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def et(dt, fmt="%a %b %-d, %-I:%M %p"):
    return dt.astimezone(ET).strftime(fmt) if dt else "—"


def last_active(s):
    mx = s.get("memex") or {}
    cands = [c for c in (parse_ts(mx.get("last_at")), parse_ts(s.get("bound_last_event_at"))) if c]
    return max(cands) if cands else None


def sort_key(r):
    la = last_active(r)
    return (ROLE_ORDER.get(r.get("role"), 9), STATE_ORDER.get(r.get("state"), 9), -(la.timestamp() if la else 0))


def asks(r):
    """Waiting on Jake: a 🙏 or 🤷 sign-off (or the retired 🛑) in the tab title, or an unanswered dialog."""
    return r.get("glyph") in ("🙏", "🤷", "🛑") or bool(r.get("pending_tool_use"))


# --- Grouping -------------------------------------------------------------------

def descends(by_id, tid, ancestor):
    """True if `tid` already sits under `ancestor` (guards against a cycle)."""
    seen = set()
    while tid in by_id and tid not in seen:
        if tid == ancestor:
            return True
        seen.add(tid)
        tid = by_id[tid].get("parent_terminal_id")
    return False


def walk(r, kids):
    yield r
    for k in kids.get(r["terminal_id"], []):
        yield from walk(k, kids)


def merge(data, report):
    by_id = {s["terminal_id"]: dict(s) for s in data["sessions"]}
    goal_of, problems, summaries = {}, [], {}
    for g in report.get("groups", []):
        name = g.get("goal") or "Untitled goal"
        summaries.setdefault(name, g.get("summary"))
        for item in g.get("sessions", []):
            tid = item.get("terminal_id")
            if tid not in by_id:
                problems.append(f"unknown terminal {tid} in “{name}”")
            elif tid in goal_of:
                problems.append(f"terminal {tid} listed twice; kept the first")
            else:
                goal_of[tid] = name
                by_id[tid]["doing"] = item.get("doing")
    summaries[UNASSIGNED] = "Sessions the run could not place under a goal."
    for tid, r in by_id.items():
        if tid not in goal_of:
            goal_of[tid] = UNASSIGNED
            r["doing"] = (r.get("memex") or {}).get("label") or r.get("last_user_message")

    # Tree from the spawn log. A child follows its parent's goal.
    kids = {tid: [] for tid in by_id}
    roots = []
    for tid, r in by_id.items():
        p = r.get("parent_terminal_id")
        if p in by_id and p != tid and not descends(by_id, p, tid):
            kids[p].append(r)
        else:
            roots.append(r)
    for lst in kids.values():
        lst.sort(key=sort_key)

    out = []
    for name in summaries:
        rs = sorted([r for r in roots if goal_of[r["terminal_id"]] == name], key=sort_key)
        if not rs:
            continue
        members = [m for r in rs for m in walk(r, kids)]
        latest = [last_active(m) for m in members if last_active(m)]
        out.append({"goal": name, "summary": summaries[name], "roots": rs, "members": members,
                    "latest": max(latest) if latest else None, "unassigned": name == UNASSIGNED})
    real = [g for g in out if not g["unassigned"]]
    real.sort(key=lambda g: (-sum(asks(m) or m.get("state") in ("blocked", "working") for m in g["members"]),
                             -(g["latest"].timestamp() if g["latest"] else 0)))
    return real + [g for g in out if g["unassigned"]], kids, problems


# --- Rows -----------------------------------------------------------------------

def origin_line(r, nested):
    if nested:
        return ""
    o = r.get("origin")
    if o == "jake":
        text = "started by Jake"
    elif o == "automation":
        text = f"started by {r.get('parent_label') or 'an automation'}"
    elif o == "agent":
        label = r.get("parent_closed_label")
        text = f"spawned by closed session {(r.get('parent_session_id') or '')[:8]}" + (f": {label}" if label else "")
    else:
        text = "origin not logged"
    return f'<span class="og">{e(text)}</span>'


def cells(r, nested):
    sid = r.get("session_id")
    sid_cell = f'<code title="{e(sid)}">{e(sid[:8])}</code>' if sid else '<span class="mute">remote</span>'
    branch = r.get("branch") or ""
    wtype = r.get("workspace_type")
    place = "no checkout" if wtype == "session" else (f"root · {branch}" if wtype == "local" else branch)
    title = (r.get("title") or "untitled").strip()
    web = r.get("web_url") or r["link"]
    role = r.get("role") or "unknown"
    return (
        f'<span class="c-s"><span class="rl rl-{e(role)}">{e(role)}</span> '
        f'<a href="{e(web)}" target="_blank" rel="noopener">{e(title)}</a> '
        f'<a class="app" href="{e(r["link"])}" target="_blank" rel="noopener" title="Open in the Paradev app">app</a>'
        f'{origin_line(r, nested)}</span>'
        f'<span class="c-h" data-l="Host">{e(r.get("host"))} · {e(r.get("agent"))}</span>'
        f'<span class="c-st"><span class="st st-{e(r.get("state"))}">{e(r.get("state") or "?")}</span>'
        f'{"<span class=ask-c>needs Jake</span>" if asks(r) else ""}</span>'
        f'<span class="c-r" data-l="Repo">{e(r.get("project") or "—")}<span class="br">{e(place)}</span></span>'
        f'<span class="c-id" data-l="Session">{sid_cell}</span>'
        f'<span class="c-d">{e(r.get("doing") or "—")}</span>'
        f'<span class="c-t" data-l="Last active">{e(et(last_active(r)))}</span>'
    )


def node(r, kids, nested=False):
    cls = "row" + (" orch" if r.get("role") == "orchestrator" else "") + (" needs" if asks(r) else "")
    children = kids.get(r["terminal_id"], [])
    if not children:
        return f'<div class="{cls}">{cells(r, nested)}</div>'
    n = sum(1 for _ in walk(r, kids)) - 1
    inner = "".join(node(k, kids, True) for k in children)
    return (f'<details class="tree" open><summary class="{cls}">{cells(r, nested)}'
            f'<span class="kc">{n} child agent{"s" if n != 1 else ""}</span></summary>'
            f'<div class="kids">{inner}</div></details>')


def tally_html(groups):
    out = []
    for i, g in enumerate(groups):
        units = "".join(
            f'<i class="u u-{e(m.get("state"))}{" ask" if asks(m) else ""}{" o" if m.get("role") == "orchestrator" else ""}"'
            f' title="{e(m.get("title"))}"></i>' for m in g["members"])
        out.append(f'<a class="trow" href="#g{i}"><span class="tg">{e(g["goal"])}</span>'
                   f'<span class="tu">{units}</span><span class="tn">{len(g["members"])}</span></a>')
    return "".join(out)


HEAD = ('<div class="row hd"><span class="c-s">Session</span><span class="c-h">Host · agent</span>'
        '<span class="c-st">State</span><span class="c-r">Repo</span><span class="c-id">Session ID</span>'
        '<span class="c-d">Doing</span><span class="c-t">Last active (ET)</span></div>')


def render(data, report):
    groups, kids, problems = merge(data, report)
    rows = [m for g in groups for m in g["members"]]
    n = len(rows)
    gen = parse_ts(data.get("generated_at"))
    hosts = sorted({r["host"] for r in rows})
    goals_n = len([g for g in groups if not g["unassigned"]])
    orch = sum(r.get("role") == "orchestrator" for r in rows)
    waiting = sum(map(asks, rows))
    figures = [(n, "open sessions"), (orch, "orchestrators"), (waiting, "waiting on Jake"), (goals_n, "goals")]
    figs = "".join(f'<div class="fig"><b>{v}</b><span>{e(lbl)}</span></div>' for v, lbl in figures)
    split = " &middot; ".join(
        f'{e(h)}: {sum(r["host"] == h and r["agent"] == "claude" for r in rows)} Claude, '
        f'{sum(r["host"] == h and r["agent"] == "codex" for r in rows)} Codex' for h in hosts)
    sections = []
    for i, g in enumerate(groups):
        m = g["members"]
        o = sum(r.get("role") == "orchestrator" for r in m)
        sections.append(
            f'<details class="goal" id="g{i}" open><summary class="gh"><h2>{e(g["goal"])}</h2>'
            f'<span class="gc">{len(m)} session{"s" if len(m) != 1 else ""} &middot; {o} orchestrator{"s" if o != 1 else ""}'
            f' &middot; latest {e(et(g["latest"]))}</span></summary>'
            f'<p class="gs">{e(g.get("summary") or "")}</p>'
            f'<div class="list">{HEAD}{"".join(node(r, kids) for r in g["roots"])}</div></details>')
    notes = list(problems) + [f'{s["host"]} skipped: {s["reason"]}' for s in data.get("skipped", [])] + data.get("warnings", [])
    notes.append("Parent links come from the agent-tree spawn log on jake1. Spawns made by jake2 sessions, and "
                 "tabs opened before the log existed, show as “origin not logged”.")
    page = TEMPLATE.format(
        headline=e(report.get("headline") or f"{n} open agent sessions across {goals_n} goals"),
        stamp=e(et(gen, "%A %B %-d, %-I:%M %p ET")), split=split, figs=figs, tally=tally_html(groups),
        sections="".join(sections), notes="".join(f"<li>{e(x)}</li>" for x in notes))
    summary = {"sessions": n, "goals": goals_n, "orchestrators": orch, "waiting_on_jake": waiting,
               "working": sum(r.get("state") == "working" for r in rows), "problems": problems}
    return page, summary


TEMPLATE = """<meta charset="utf-8">
<title>Open Agent Sessions</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
/* VOICE work: a twice-weekly status sheet Jake scans in a minute
   IDEA a newspaper leader page: the finding as headline, a tally, then one ruled, foldable tree per goal
   PICTURE the tally: one unit per session per goal; orchestrators round, waiting-on-Jake ringed red
   COLOUR white ground, ink #121212, red #e3120b for blocked/needs Jake, slate #2e6f8e for orchestrators and working, pale #e3ecf0 panels
   TYPE Source Serif 4 600 display + Inter text
   LAYOUT laptop: headline left, figures right, tally full width, goal trees below; phone: stacked, rows become cards */
:root{{color-scheme:light dark;--bg:light-dark(#ffffff,#10191e);--ink:light-dark(#121212,#e9eef0);--mute:light-dark(#5b6670,#9aa8b0);--rule:light-dark(#d5dde1,#2a3a42);--panel:light-dark(#e3ecf0,#17252c);--orch:light-dark(#eef4f7,#152a33);--red:light-dark(#e3120b,#ff5a4f);--slate:light-dark(#2e6f8e,#6fb3d2);--idle:light-dark(#b8c6cd,#3c4e57);--start:light-dark(#e0a33a,#e8b65c)}}
:root[data-theme=light]{{color-scheme:light}}
:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip;margin:0}}
.band{{padding-block:clamp(24px,3.5vw,52px);padding-left:max(4vw,16px,env(safe-area-inset-left,0px));padding-right:max(4vw,16px,env(safe-area-inset-right,0px))}}
.wrap{{max-width:1400px;margin:0 auto}}
.tab{{display:inline-block;background:var(--red);color:#fff;font-weight:600;font-size:13px;padding:4px 10px;margin-bottom:14px}}
.top{{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:32px;align-items:end;border-bottom:2px solid var(--ink);padding-bottom:20px}}
h1{{font:600 clamp(30px,4vw,46px)/1.08 "Source Serif 4",Georgia,serif;letter-spacing:-.02em;margin:0 0 10px}}
.meta{{color:var(--mute);font-size:14px;margin:0}}
.figs{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}}
.fig{{border-top:1px solid var(--rule);padding-top:8px}}
.fig b{{display:block;font:600 clamp(28px,3.4vw,40px)/1 "Source Serif 4",Georgia,serif;font-variant-numeric:tabular-nums}}
.fig span{{color:var(--mute);font-size:13px}}
.tally{{margin-top:22px;background:var(--panel);padding:14px 16px}}
.tally h3{{font-size:14px;font-weight:600;margin:0 0 8px}}
.trow{{display:grid;grid-template-columns:minmax(0,22em) minmax(0,1fr) 2.5em;gap:12px;align-items:center;padding:6px 0;border-top:1px solid var(--rule);color:inherit;text-decoration:none}}
.trow:first-of-type{{border-top:0}}
.trow:hover .tg{{text-decoration:underline}}
.tg{{font-size:14px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.tu{{display:flex;flex-wrap:wrap;gap:5px}}
.u{{width:18px;height:18px;display:block;background:var(--idle)}}
.u.o{{border-radius:50%}}
.u.ask{{outline:2px solid var(--red);outline-offset:1px}}
.u-working{{background:var(--slate)}}.u-blocked{{background:var(--red)}}.u-starting{{background:var(--start)}}
.tn{{text-align:right;font-variant-numeric:tabular-nums;color:var(--mute);font-size:14px}}
.key{{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--mute);margin-top:10px}}
.key i{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px;background:var(--idle)}}
details>summary{{list-style:none;cursor:pointer}}
details>summary::-webkit-details-marker{{display:none}}
.goal{{margin-top:34px}}
.gh{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 16px;border-bottom:1px solid var(--ink);padding-bottom:6px}}
.gh h2::before{{content:"▾";display:inline-block;width:1.1em;color:var(--mute);font-size:.8em;transition:transform .15s}}
.goal:not([open])>.gh h2::before{{transform:rotate(-90deg)}}
h2{{font:600 clamp(21px,2.4vw,26px)/1.2 "Source Serif 4",Georgia,serif;letter-spacing:-.01em;margin:0}}
.gc{{color:var(--mute);font-size:13px}}
.gs{{margin:8px 0 10px;max-width:75ch}}
.list{{font-size:14px}}
.row{{display:grid;grid-template-columns:minmax(0,2.1fr) 7.5em 7em minmax(0,1fr) 5.5em minmax(0,2.6fr) 8.5em;gap:10px;padding:9px 8px 9px 22px;border-bottom:1px solid var(--rule);align-items:start;position:relative}}
.row.hd{{font-size:13px;font-weight:600;color:var(--mute);padding-block:6px}}
.row.orch{{background:var(--orch);box-shadow:inset 4px 0 0 var(--slate)}}
.row.orch .c-s>a:first-of-type{{font-weight:600}}
.tree>summary::before{{content:"▾";position:absolute;left:8px;top:10px;color:var(--mute);font-size:12px;transition:transform .15s}}
.tree:not([open])>summary::before{{transform:rotate(-90deg)}}
.kids{{margin-left:22px;border-left:2px solid var(--rule)}}
.kc{{grid-column:1;font-size:12px;color:var(--mute)}}
.c-s a{{color:var(--ink);text-decoration-color:var(--rule)}}
.c-s a:hover{{text-decoration-color:currentColor}}
.c-s a.app{{font-size:12px;color:var(--mute)}}
.og{{display:block;font-size:12px;color:var(--mute);margin-top:2px}}
.rl{{display:inline-block;font-size:11px;font-weight:600;padding:0 6px;border:1px solid var(--rule);color:var(--mute);vertical-align:1px}}
.rl-orchestrator{{background:var(--slate);border-color:var(--slate);color:#fff}}
.br{{display:block;color:var(--mute);font-size:12.5px;overflow-wrap:anywhere}}
.c-t{{white-space:nowrap}}
.mute{{color:var(--mute)}}
code{{font:13px ui-monospace,Menlo,monospace}}
.st{{display:inline-block;font-size:13px;padding:1px 8px;background:var(--panel);white-space:nowrap}}
.st-working{{background:var(--slate);color:#fff}}.st-blocked{{background:var(--red);color:#fff}}.st-starting{{background:var(--start);color:#121212}}
.ask-c{{display:block;font-size:12px;color:var(--red);font-weight:600;margin-top:3px}}
.notes{{margin-top:36px;color:var(--mute);font-size:13px;border-top:1px solid var(--rule);padding-top:10px}}
@media(max-width:1000px){{.row{{grid-template-columns:minmax(0,1fr) auto;gap:4px 12px}}.row.hd{{display:none}}.c-s,.c-d{{grid-column:1/-1}}.c-h,.c-st,.c-r,.c-id,.c-t{{font-size:13px}}.c-h::before,.c-r::before,.c-id::before,.c-t::before{{content:attr(data-l) ": ";color:var(--mute)}}.c-d{{order:9}}.kc{{grid-column:1/-1;order:10}}}}
@media(max-width:760px){{.top{{grid-template-columns:minmax(0,1fr);gap:18px}}.figs{{grid-template-columns:repeat(2,minmax(0,1fr))}}.trow{{grid-template-columns:minmax(0,1fr) 2em}}.tu{{grid-column:1/-1;grid-row:2}}.kids{{margin-left:10px}}}}
</style>
<div class="band"><div class="wrap">
<span class="tab">Open sessions</span>
<div class="top"><div><h1>{headline}</h1><p class="meta">Updated {stamp} &middot; {split}</p></div><div class="figs">{figs}</div></div>
<div class="tally"><h3>Sessions by goal</h3>{tally}
<div class="key"><span><i style="background:var(--slate)"></i>working</span><span><i style="background:var(--red)"></i>blocked</span><span><i style="background:var(--start)"></i>starting</span><span><i></i>idle</span><span><i style="border-radius:50%"></i>orchestrator</span><span><i style="outline:2px solid var(--red);outline-offset:1px"></i>waiting on Jake</span></div></div>
{sections}
<ul class="notes">{notes}</ul>
</div></div>
"""


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    data = json.load(open(sys.argv[1]))
    report = json.load(open(sys.argv[2]))
    page, summary = render(data, report)
    with open(sys.argv[3], "w") as f:
        f.write(page)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
