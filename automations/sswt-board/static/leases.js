// sswt board: lease issues, the header's global "N lease issues" chip. A lease (an item a session has
// claimed in a primary checkout's .in-progress/) belongs to a session, not to one sswt, so it never
// shows on a card's reap gate; it is listed here instead. The server (leases.py) sends
// `leases: {issues, total, live, checked, errors}` with the issues whose owner session is dead (stale)
// or unknown (another host or provider, can't be checked from here). Live leases are only counted.
// The chip shows only while there is an issue; it opens a popover that lists them. Read-only.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const L = (SB.leases = { open: false });
  let menu = null;

  L.data = () => (SB.data && SB.data.leases) || {};
  L.issues = () => (Array.isArray(L.data().issues) ? L.data().issues : []);
  L.count = () => { const d = L.data(); return Math.max(L.issues().length, +d.total || 0); };

  // "dead" leases are stale (red); a list of only unknowns is a lighter warning (amber).
  L.tone = (issues) => ((issues || []).some((i) => i.state === "dead") ? "red" : "amber");
  L.label = (n) => n + (n === 1 ? " lease issue" : " lease issues");
  // The session as shown: a full UUID is cut to its first group, a name stays whole.
  L.session = (s) => (/^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(s || "") ? s.slice(0, 8) : s || "?");
  L.stateText = (s) => (s === "dead" ? "owner gone" : "owner unknown");

  // The lease's expected time ("2026-12-14T18:00Z", UTC) as "due 2d ago" / "due in 3h".
  L.when = function (expected, nowMs) {
    const t = Date.parse(expected || "");
    if (Number.isNaN(t)) return "";
    const s = Math.abs(t - (nowMs === undefined ? Date.now() : nowMs)) / 1000;
    const span = s < 60 ? "now" : s < 3600 ? Math.floor(s / 60) + "m" : s < 86400 ? Math.floor(s / 3600) + "h" : Math.floor(s / 86400) + "d";
    if (span === "now") return "due now";
    return t < (nowMs === undefined ? Date.now() : nowMs) ? "due " + span + " ago" : "due in " + span;
  };

  // The header chip; null when there is nothing to report.
  L.chip = function () {
    const issues = L.issues(), n = L.count();
    if (!n) return null;
    return h("button", { type: "button", class: "pill toggle " + L.tone(issues), "data-k": "leases", "aria-haspopup": "true", "aria-expanded": String(L.open),
      "aria-controls": "lease-menu", title: "Leases in primary checkouts whose owner session is gone or can't be checked. Not tied to any one card", onclick: (e) => { e.stopPropagation(); L.open ? L.close() : L.show(); } }, L.label(n));
  };

  function row(i) {
    const meta = [L.session(i.session), i.provider, i.host, L.when(i.expected)].filter(Boolean).join(" · ");
    return h("div", { class: "lease-row", title: `${i.root || i.repo}\nsession ${i.session}\nexpected ${i.expected}` },
      h("div", { class: "lease-top" }, h("span", { class: "lease-repo" }, i.repo),
        h("span", { class: "chip " + (i.state === "dead" ? "r" : "a") }, L.stateText(i.state))),
      h("div", { class: "lease-item" }, i.item || "(untitled item)"),
      h("div", { class: "note lease-meta" }, meta));
  }

  function button() { return document.querySelector('[data-k="leases"]'); }

  // Hang the popover from the chip, fixed to the viewport so nothing clips it: left edges aligned,
  // below the chip, or above it when there is no room below.
  function place() {
    const btn = button();
    if (!menu || !btn) return L.close();
    const r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const w = Math.min(400, vw - 16);
    menu.style.width = w + "px";
    menu.style.left = Math.max(8, Math.min(r.left, vw - w - 8)) + "px";
    menu.style.maxHeight = Math.max(120, vh - 16) + "px";
    const hgt = menu.offsetHeight;
    const below = vh - r.bottom - 6 - 8, above = r.top - 6 - 8;
    menu.style.top = (hgt <= below || below >= above ? r.bottom + 6 : Math.max(8, r.top - 6 - hgt)) + "px";
    if (hgt > Math.max(below, above)) menu.style.maxHeight = Math.max(120, Math.max(below, above)) + "px";
  }

  function build() {
    const issues = L.issues(), d = L.data(), n = L.count();
    if (!n) return L.close();
    if (!menu) {
      menu = h("div", { class: "menu lease-menu", id: "lease-menu", role: "group", tabindex: "-1", "aria-label": "Lease issues" });
      document.body.append(menu);
    }
    const more = n - issues.length, live = +d.live || 0;
    menu.replaceChildren(...[h("div", { class: "menu-title" }, "Lease issues"),
      h("div", { class: "note lease-intro" }, "Items leased in a repo's .in-progress/ by a session that is gone or can't be checked from this Mac. They don't belong to any one workspace; settle them with the session's owner or release them."),
      ...issues.map(row),
      more > 0 ? h("div", { class: "note" }, `+${more} more not shown`) : null,
      h("div", { class: "note lease-foot" }, `${live} live lease${live === 1 ? "" : "s"} not listed` + (+d.errors ? ` · ${d.errors} checkout${+d.errors === 1 ? "" : "s"} couldn't be read` : ""))].filter(Boolean));
    place();
  }

  L.show = function () {
    L.open = true;
    SB.render();  // the chip flips aria-expanded; the wrapped render below builds the popover
    menu?.focus();
  };

  L.close = function (refocus) {
    const btn = refocus && button();
    L.open = false;
    if (menu) { menu.remove(); menu = null; }
    if (btn) { btn.setAttribute("aria-expanded", "false"); btn.focus(); }
    else document.querySelectorAll('[data-k="leases"][aria-expanded="true"]').forEach((b) => b.setAttribute("aria-expanded", "false"));
  };

  // A board render replaces the chip: rebuild the popover against the new one, or close it when the issues are gone.
  const render = SB.render;
  SB.render = function () {
    const out = render.apply(this, arguments);
    if (L.open) build();
    return out;
  };

  document.addEventListener("click", (e) => { if (L.open && !e.target.closest(".lease-menu, [data-k='leases']")) L.close(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && L.open) { e.stopPropagation(); e.preventDefault(); L.close(true); }
  }, true);
  window.addEventListener("resize", () => { if (L.open) place(); });
  document.addEventListener("scroll", () => { if (L.open) place(); }, true);
})();
