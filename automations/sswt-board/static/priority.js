// sswt board: the Rows sort. Stage keeps the lifecycle lanes; Priority drops them for one
// flat list ordered by tier, then oldest activity first within a tier. Change the order by
// editing tier() below. Columns always stays lifecycle. State: ?sort=priority (wins on
// load) and the server's display prefs (prefs.js).
(function () {
  "use strict";
  const SB = window.SB;
  const P = (SB.priority = { sort: "stage" });

  P.TIERS = ["needs you", "blocked", "working", "idle / waiting", "reapable", "done"];

  // 1 needs you · 2 blocked (CI failing, agent blocked, conflicts) · 3 working (agent working,
  // /post-pr running) · 4 idle or waiting · 5 reapable · 6 done (merged, posted, queued).
  P.tier = function (c) {
    const states = (c.terminals || []).map((t) => t.state);
    const pr = c.pr || {};
    if ((c.needs_jake || []).length) return 1;
    if ((pr.state === "OPEN" && pr.checks === "fail") || states.includes("blocked") || (c.git || {}).net_new === "conflicts") return 2;
    if (states.includes("working") || states.includes("starting") || c.column === "postpr") return 3;
    if ((c.actions || []).includes("reap")) return 5;
    if (["merged", "posted", "queued"].includes(c.column)) return 6;
    return 4;
  };

  P.order = function (cards) {
    const star = (c) => (SB.marks.on(c) ? 0 : 1);  // a starred card tops the list, Needs you included
    return cards.slice().sort((a, b) => star(a) - star(b) || P.tier(a) - P.tier(b) || SB.order.cmp(a, b) || (a.last_activity || 0) - (b.last_activity || 0));
  };

  P.on = function () {
    return SB.layout === "rows" && P.sort === "priority";
  };

  // The lanes to render: the lifecycle columns, or one Priority lane in Rows.
  P.lanes = function (columns) {
    if (!P.on()) return columns;
    const all = columns.flatMap((c) => c.cards);
    return [{ id: "priority", label: "Priority", cards: P.order(all) }];
  };

  function save() {
    SB.prefs.setDisplay("sort", P.sort);
    const p = new URLSearchParams(location.search);
    if (P.sort === "priority") p.set("sort", "priority"); else p.delete("sort");
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  }

  P.sync = function () {
    const seg = document.getElementById("sort");
    if (!seg) return;
    seg.hidden = SB.layout !== "rows";
    seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.sort === P.sort)));
  };

  P.set = function (sort) {
    P.sort = sort === "priority" ? "priority" : "stage";
    save();
    P.sync();
    SB.render();
  };

  P.load = function () {
    const u = new URLSearchParams(location.search).get("sort");
    P.sort = u === "priority" || u === "stage" ? u : SB.prefs.display("sort") === "priority" ? "priority" : "stage";
    save();
    P.sync();
  };

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("#sort button").forEach((b) => b.addEventListener("click", () => P.set(b.dataset.sort)));
  });
})();
