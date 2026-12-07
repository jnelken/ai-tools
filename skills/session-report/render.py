#!/usr/bin/env python3
"""Render the session-report page from collect.py output plus the model's grouping.

Usage: render.py SESSIONS_JSON REPORT_JSON OUT_HTML

REPORT_JSON (written by the model):
  {"headline": "one-sentence finding",
   "groups": [{"goal": "...", "summary": "1-2 sentences: where this goal stands",
               "sessions": [{"terminal_id": "...", "doing": "what it is doing now"}]}]}

Every collected session lands in exactly one group: ids the model left out go to
"Unassigned", ids it invented or repeated are dropped and listed in the footer.
Prints a one-line JSON summary (sessions, goals, blocked, problems) for notify.py.
"""

import json
import sys
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
STATE_ORDER = {"blocked": 0, "working": 1, "starting": 2, "idle": 3}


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
    cands = [parse_ts(mx.get("last_at")), parse_ts(s.get("bound_last_event_at"))]
    cands = [c for c in cands if c]
    return max(cands) if cands else None


def merge(data, report):
    by_id = {s["terminal_id"]: s for s in data["sessions"]}
    used, problems, groups = set(), [], []
    for g in report.get("groups", []):
        rows = []
        for item in g.get("sessions", []):
            tid = item.get("terminal_id")
            if tid not in by_id:
                problems.append(f"unknown terminal {tid} in “{g.get('goal')}”")
                continue
            if tid in used:
                problems.append(f"terminal {tid} listed twice; kept the first")
                continue
            used.add(tid)
            rows.append({**by_id[tid], "doing": item.get("doing")})
        if rows:
            groups.append({"goal": g.get("goal") or "Untitled goal", "summary": g.get("summary"), "rows": rows})
    left = [s for tid, s in by_id.items() if tid not in used]
    if left:
        groups.append({"goal": "Unassigned / unclear", "summary": "Sessions the run could not place under a goal.",
                       "rows": [{**s, "doing": (s.get("memex") or {}).get("label")} for s in left],
                       "unassigned": True})
    for g in groups:
        g["rows"].sort(key=lambda r: (STATE_ORDER.get(r.get("state"), 9),
                                      -(last_active(r).timestamp() if last_active(r) else 0)))
        latest = [last_active(r) for r in g["rows"] if last_active(r)]
        g["latest"] = max(latest) if latest else None
    real = [g for g in groups if not g.get("unassigned")]
    real.sort(key=lambda g: (-sum(r.get("state") in ("blocked", "working") for r in g["rows"]),
                             -(g["latest"].timestamp() if g["latest"] else 0)))
    return real + [g for g in groups if g.get("unassigned")], problems


def asks(r):
    """Waiting on Jake: a 🛑 sign-off in the tab title or an unanswered dialog."""
    return r.get("glyph") == "🛑" or bool(r.get("pending_tool_use"))


def chip(state):
    return f'<span class="st st-{e(state)}">{e(state or "?")}</span>'


def row_html(r):
    sid = r.get("session_id")
    sid_cell = f'<code title="{e(sid)}">{e(sid[:8])}</code>' if sid else '<span class="mute">remote</span>'
    branch = r.get("branch") or ""
    repo = f'{e(r.get("project") or "—")}<span class="br">{e(branch)}</span>' if branch else e(r.get("project") or "—")
    title = (r.get("title") or "untitled").strip()
    return (
        "<tr>"
        f'<td data-l="Session"><a href="{e(r["link"])}">{e(title)}</a></td>'
        f'<td data-l="Host">{e(r.get("host"))}</td>'
        f'<td data-l="Agent">{e(r.get("agent"))}</td>'
        f'<td data-l="State">{chip(r.get("state"))}</td>'
        f'<td data-l="Repo / branch">{repo}</td>'
        f'<td data-l="Session ID">{sid_cell}</td>'
        f'<td data-l="Doing" class="doing">{e(r.get("doing") or "—")}</td>'
        f'<td data-l="Last active" class="nw">{e(et(last_active(r)))}</td>'
        "</tr>"
    )


def tally_html(groups):
    out = []
    for i, g in enumerate(groups):
        cells = "".join(f'<i class="u u-{e(r.get("state"))}{" ask" if asks(r) else ""}" title="{e(r.get("title"))}"></i>'
                        for r in g["rows"])
        out.append(f'<a class="trow" href="#g{i}"><span class="tg">{e(g["goal"])}</span>'
                   f'<span class="tu">{cells}</span><span class="tn">{len(g["rows"])}</span></a>')
    return "".join(out)


def render(data, report):
    groups, problems = merge(data, report)
    rows = [r for g in groups for r in g["rows"]]
    n = len(rows)
    count = lambda k, v: sum(r.get(k) == v for r in rows)  # noqa: E731
    gen = parse_ts(data.get("generated_at"))
    hosts = sorted({r["host"] for r in rows})
    figures = [(n, "open sessions"), (len([g for g in groups if not g.get("unassigned")]), "goals"),
               (sum(map(asks, rows)), "waiting on Jake"), (count("state", "working"), "working")]
    figs = "".join(f'<div class="fig"><b>{v}</b><span>{e(lbl)}</span></div>' for v, lbl in figures)
    split = " &middot; ".join(
        f'{e(h)}: {sum(r["host"] == h and r["agent"] == "claude" for r in rows)} Claude, '
        f'{sum(r["host"] == h and r["agent"] == "codex" for r in rows)} Codex' for h in hosts)
    sections = []
    for i, g in enumerate(groups):
        sections.append(
            f'<section class="goal" id="g{i}"><div class="gh"><h2>{e(g["goal"])}</h2>'
            f'<span class="gc">{len(g["rows"])} session{"s" if len(g["rows"]) != 1 else ""} &middot; latest {e(et(g["latest"]))}</span></div>'
            f'<p class="gs">{e(g.get("summary") or "")}</p>'
            '<div class="scroll"><table class="stack"><thead><tr><th>Session</th><th>Host</th><th>Agent</th><th>State</th>'
            '<th>Repo / branch</th><th>Session ID</th><th>Doing</th><th>Last active (ET)</th></tr></thead><tbody>'
            + "".join(row_html(r) for r in g["rows"]) + "</tbody></table></div></section>")
    notes = list(problems) + [f'{s["host"]} skipped: {s["reason"]}' for s in data.get("skipped", [])] + data.get("warnings", [])
    notes_html = "".join(f"<li>{e(x)}</li>" for x in notes)
    page = TEMPLATE.format(
        headline=e(report.get("headline") or f"{n} open agent sessions across {len(groups)} goals"),
        stamp=e(et(gen, "%A %B %-d, %-I:%M %p ET")), split=split, figs=figs, tally=tally_html(groups),
        sections="".join(sections),
        notes=f'<ul class="notes">{notes_html}</ul>' if notes else "",
    )
    summary = {"sessions": n, "goals": figures[1][0], "waiting_on_jake": figures[2][0], "working": figures[3][0],
               "problems": problems}
    return page, summary


TEMPLATE = """<meta charset="utf-8">
<title>Open Agent Sessions</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
/* VOICE work: a twice-weekly status sheet Jake scans in a minute
   IDEA a newspaper leader page: the finding as headline, a tally, then one ruled table per goal
   PICTURE the tally: each goal a row of unit squares, one per session, coloured by state
   COLOUR white ground, ink #121212, red #e3120b for blocked, slate #2e6f8e for working, pale #e3ecf0 panels
   TYPE Source Serif 4 600 display + Inter text
   LAYOUT laptop: headline left, figures right, tally full width, goal tables below; phone: stacked, rows become cards */
:root{{color-scheme:light dark;--bg:light-dark(#ffffff,#10191e);--ink:light-dark(#121212,#e9eef0);--mute:light-dark(#5b6670,#9aa8b0);--rule:light-dark(#d5dde1,#2a3a42);--panel:light-dark(#e3ecf0,#17252c);--red:light-dark(#e3120b,#ff5a4f);--slate:light-dark(#2e6f8e,#6fb3d2);--idle:light-dark(#b8c6cd,#3c4e57);--start:light-dark(#e0a33a,#e8b65c)}}
:root[data-theme=light]{{color-scheme:light}}
:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip;margin:0}}
.band{{padding-block:clamp(24px,3.5vw,52px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}}
.wrap{{max-width:1240px;margin:0 auto}}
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
.tu{{display:flex;flex-wrap:wrap;gap:4px}}
.u{{width:18px;height:18px;display:block;background:var(--idle)}}
.u.ask{{outline:2px solid var(--red);outline-offset:1px}}
.u-working{{background:var(--slate)}}.u-blocked{{background:var(--red)}}.u-starting{{background:var(--start)}}
.tn{{text-align:right;font-variant-numeric:tabular-nums;color:var(--mute);font-size:14px}}
.key{{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--mute);margin-top:10px}}
.key i{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px}}
.goal{{margin-top:36px}}
.gh{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 16px;border-bottom:1px solid var(--ink);padding-bottom:6px}}
h2{{font:600 clamp(21px,2.4vw,26px)/1.2 "Source Serif 4",Georgia,serif;letter-spacing:-.01em;margin:0}}
.gc{{color:var(--mute);font-size:13px;white-space:nowrap}}
.gs{{margin:8px 0 10px;max-width:70ch}}
.scroll{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th{{text-align:left;font-weight:600;font-size:13px;color:var(--mute);padding:6px 8px;border-bottom:1px solid var(--rule)}}
td{{padding:8px;border-bottom:1px solid var(--rule);vertical-align:top}}
td a{{color:var(--ink);font-weight:500;text-decoration-color:var(--rule)}}
td a:hover{{text-decoration-color:currentColor}}
.doing{{min-width:18em}}
.br{{display:block;color:var(--mute);font-size:13px;overflow-wrap:anywhere}}
.nw{{white-space:nowrap}}
.mute{{color:var(--mute)}}
code{{font:13px ui-monospace,Menlo,monospace}}
.st{{display:inline-block;font-size:13px;padding:1px 8px;background:var(--panel);white-space:nowrap}}
.st-working{{background:var(--slate);color:#fff}}.st-blocked{{background:var(--red);color:#fff}}.st-starting{{background:var(--start);color:#121212}}
.notes{{margin-top:36px;color:var(--mute);font-size:13px;border-top:1px solid var(--rule);padding-top:10px}}
@media(max-width:760px){{.top{{grid-template-columns:minmax(0,1fr);gap:18px}}.figs{{grid-template-columns:repeat(2,minmax(0,1fr))}}.trow{{grid-template-columns:minmax(0,1fr) 2em}}.tu{{grid-column:1/-1;grid-row:2}}}}
@media(max-width:600px){{table{{font-size:13px}}th,td{{padding:6px 4px}}.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px;border-bottom:1px solid var(--rule)}}.stack td{{display:flex;justify-content:space-between;gap:12px;border:0;padding:3px 0}}.stack td::before{{content:attr(data-l);color:var(--mute);flex:none}}.stack td>*{{text-align:right}}.doing{{min-width:0;display:block!important}}.doing::before{{display:block}}}}
</style>
<div class="band"><div class="wrap">
<span class="tab">Open sessions</span>
<div class="top"><div><h1>{headline}</h1><p class="meta">Updated {stamp} &middot; {split}</p></div><div class="figs">{figs}</div></div>
<div class="tally"><h3>Sessions by goal</h3>{tally}
<div class="key"><span><i class="u-working" style="background:var(--slate)"></i>working</span><span><i style="background:var(--red)"></i>blocked</span><span><i style="background:var(--start)"></i>starting</span><span><i style="background:var(--idle)"></i>idle</span><span><i style="background:var(--idle);outline:2px solid var(--red);outline-offset:1px"></i>waiting on Jake</span></div></div>
{sections}
{notes}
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
