// sswt board: the header's host dots, Refresh button, counts and banners. The counts that are
// also filters cycle through filters.js.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;

  // A header count that is also a filter (the same set as its filter): shown while it has
  // cards or is pressed, so a pressed toggle can always be unpressed.
  function toggle(key, count, label, tone, title) {
    const st = SB.filters.state("flag", key);
    if (!count && st === "off") return null;
    const text = (count || 0) + label;
    return h("button", { type: "button", class: "pill toggle " + tone, "aria-pressed": String(st !== "off"), "data-state": st, "data-k": "flag:" + key,
      "aria-label": SB.filters.named(text, st), title: SB.filters.hint(title, st), onclick: () => SB.filters.cycle("flag", key) }, text);
  }

  function counts(cards) {
    return { total: cards.length, starred: cards.filter(SB.marks.on).length, failed: cards.filter(c => c.turn_failed).length, needs_jake: cards.filter(SB.needsYou).length,
      reapable: SB.groups?.on() ? SB.groups.partition(cards).filter(g => g.item?.actions.includes("reap")).length : cards.filter((c) => (c.actions || []).includes("reap")).length, manual: cards.filter((c) => c.manual).length };
  }

  // A host is offline only when the board says so (online === false); a host whose status is missing is "unknown" and stays usable.
  function hostState(x) { return x.online === false ? "offline" : x.online ? (x.ok ? "online" : "stale data") : "unknown"; }
  SB.hostOffline = (name) => ((SB.data && SB.data.hosts) || []).some((x) => x.name === name && x.online === false);
  // Nothing can be typed into a tab or focused on an offline host (clear_hold only edits this board's own state).
  SB.cardOffline = (c, act) => !!c && act !== "clear_hold" && SB.hostOffline(c.host);
  SB.hostOfflineTitle = (name) => `${name} is offline: showing its last known cards; replies can't be sent`;

  function renderHeader() {
    const d = SB.data;
    const refresh = document.getElementById("refresh");
    refresh.disabled = !!d.readOnly || refresh.hasAttribute("aria-busy");
    refresh.title = d.readOnly ? "Refresh is available from this Mac" : refresh.hasAttribute("aria-busy") ? "Refreshing board" : "Refresh board";
    document.getElementById("ago").textContent = SB.ago(d.generatedAt) === "now" ? "just now" : SB.ago(d.generatedAt) + " ago";
    // Host dots go in before Refresh, which stays put so it keeps focus. The status is in the name too.
    document.querySelectorAll("#hosts > span").forEach((s) => s.remove());
    refresh.before(...(d.hosts || []).map((x) => { const status = hostState(x);
      return h("span", { title: status === "offline" ? SB.hostOfflineTitle(x.name) : status, class: status === "offline" ? "host-off" : null },
        h("span", { class: "dot " + (status === "online" ? "ok" : status === "stale data" ? "stale" : status === "offline" ? "down" : "") }), x.name, h("span", { class: "sr" }, " " + status)); }));
    const n = counts(SB.base);
    document.getElementById("counts").replaceChildren(...[
      toggle("star", n.starred, " starred", "amber", "the starred (priority) cards"),
      toggle("focus", n.needs_jake, " need you", "red", "the cards that need you"),
      toggle("failed", n.failed, n.failed === 1 ? " failed turn" : " failed turns", "red", "sessions whose last turn failed"),
      toggle("reap", n.reapable, " reapable", "green", "the cards offering Reap"),
      n.manual ? h("span", { class: "pill purple" }, n.manual + " manual") : null,
      SB.leases?.chip(),  // global (leases.js): not a card filter, so it ignores search and the show/hide settings
      SB.filters.active() ? null : h("span", { class: "pill" }, (n.total || 0) + " cards"),  // while filtering, "shown/total" sits in the filter row (filters.js)
      d.dryRun ? h("span", { class: "pill amber", title: "SSWT_BOARD_DRY_RUN=1: actions log their commands only" }, "dry run") : null,
      d.readOnly ? h("span", { class: "pill", title: "Actions only run from this Mac's page" }, "read-only") : null].filter(Boolean));
    // An offline host has no banner: its filter pill is struck through and disabled (filters.js) and its dot above says offline.
    const banners = (d.banners || []).filter((b) => !(b.kind === "host" && SB.hostOffline(b.host))).map((b) => h("div", { class: "banner" },
      b.kind === "github-rate" ? `GitHub rate limit reached (${b.repos} repos): PR data is stale until ${b.until ? new Date(b.until * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "the quota resets"}`
      : b.kind === "host" ? `Host ${b.host}: ${b.error} (showing its last known cards)` : `GitHub ${b.repo}: ${b.error} (PR data may be stale)`));
    if (d.error) banners.push(h("div", { class: "banner" }, "Last refresh failed: " + d.error));
    if (d.readOnly) banners.unshift(h("div", { class: "banner info" }, "Read-only: this page was opened over the tailnet. Actions, replies and Refresh run only from the board on the Mac that serves it."));
    document.getElementById("banners").replaceChildren(...banners);
  }

  SB.header = { render: renderHeader };
})();
