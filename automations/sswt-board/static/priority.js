// sswt board: the Rows sort, a dropdown (#sort). Stage keeps the lifecycle lanes. Priority drops
// them for one flat list ordered by tier, then oldest activity first within a tier (change the
// order by editing tier() below). Activity: most recent / least recent is one flat list ordered by
// the card's last_activity (the same value its age text shows); a card with no activity goes last
// either way. A starred card (marks.js) leads every flat list. Columns always stays lifecycle: the
// control is hidden there. State: ?sort=stage|priority|recent|oldest (wins on load) and the
// server's display prefs (prefs.js, allowlist in state.py).
(function () {
  "use strict";
  const SB = window.SB;
  const P = (SB.priority = { sort: "stage" });

  // The values ?sort= and the prefs hold, in the dropdown's order (its labels are in board.html).
  P.SORTS = ["stage", "priority", "recent", "oldest"];
  P.valid = (s) => P.SORTS.includes(s);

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

  // A card's last_activity (epoch seconds; what SB.ago shows as its age), or 0 when it has none.
  P.activity = (c) => (Number(c.last_activity) > 0 ? Number(c.last_activity) : 0);

  // Newest first ("recent") or oldest first ("oldest"); cards with no activity last in both. Ties
  // keep the pill order, then their incoming order (Array.sort is stable).
  P.byActivity = function (cards, dir) {
    const star = (c) => (SB.marks.on(c) ? 0 : 1);
    return cards.slice().sort((a, b) => {
      const x = P.activity(a), y = P.activity(b);
      const t = !x || !y ? (x ? 0 : 1) - (y ? 0 : 1) : dir === "oldest" ? x - y : y - x;
      return star(a) - star(b) || t || SB.order.cmp(a, b);
    });
  };

  // True for any flat Rows list (Priority or an Activity sort); Stage and Columns keep the lanes.
  P.on = function () {
    return SB.layout === "rows" && P.sort !== "stage";
  };

  // The lanes to render: the lifecycle columns, or one flat lane in Rows.
  P.lanes = function (columns) {
    if (!P.on()) return columns;
    const all = columns.flatMap((c) => c.cards);
    if (P.sort === "priority") return [{ id: "priority", label: "Priority", cards: P.order(all) }];
    return [{ id: "activity", label: "Activity", cards: P.byActivity(all, P.sort) }];
  };

  function save() {
    SB.prefs.setDisplay("sort", P.sort);
    const p = new URLSearchParams(location.search);
    if (P.sort !== "stage") p.set("sort", P.sort); else p.delete("sort");
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  }

  P.sync = function () {
    const wrap = document.getElementById("sortsel"), sel = document.getElementById("sort");
    if (!wrap || !sel) return;
    wrap.hidden = SB.layout !== "rows";
    sel.value = P.sort;
  };

  P.set = function (sort) {
    P.sort = P.valid(sort) ? sort : "stage";
    save();
    P.sync();
    SB.render();
    // The selected card stays selected; keep it in view in its new place.
    document.querySelector(".card.selected")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  P.load = function () {
    const u = new URLSearchParams(location.search).get("sort");
    P.sort = P.valid(u) ? u : P.valid(SB.prefs.display("sort")) ? SB.prefs.display("sort") : "stage";
    save();
    P.sync();
  };

  document.addEventListener("DOMContentLoaded", () => {
    const sel = document.getElementById("sort");
    if (sel) sel.addEventListener("change", () => P.set(sel.value));
  });
})();
