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
    return h("button", { type: "button", class: "pill toggle " + tone, "aria-pressed": String(st !== "off"), "data-state": st,
      "aria-label": SB.filters.named(text, st), title: SB.filters.hint(title, st), onclick: () => SB.filters.cycle("flag", key) }, text);
  }

  function counts(cards) {
    return { total: cards.length, starred: cards.filter(SB.marks.on).length, failed: cards.filter(c => c.turn_failed).length, needs_jake: cards.filter((c) => (c.needs_jake || []).length).length,
      reapable: SB.groups?.on() ? SB.groups.partition(cards).filter(g => g.item?.actions.includes("reap")).length : cards.filter((c) => (c.actions || []).includes("reap")).length, manual: cards.filter((c) => c.manual).length };
  }

  function renderHeader() {
    const d = SB.data;
    const refresh = document.getElementById("refresh");
    refresh.disabled = !!d.readOnly || refresh.hasAttribute("aria-busy");
    refresh.title = d.readOnly ? "Refresh is available from this Mac" : refresh.hasAttribute("aria-busy") ? "Refreshing board" : "Refresh board";
    document.getElementById("ago").textContent = SB.ago(d.generatedAt) === "now" ? "just now" : SB.ago(d.generatedAt) + " ago";
    document.getElementById("hosts").replaceChildren(
      ...(d.hosts || []).map((x) => h("span", { title: x.online ? (x.ok ? "online" : "stale data") : "offline" },
        h("span", { class: "dot " + (x.ok ? "ok" : x.online ? "stale" : "down") }), x.name)),
      refresh);
    const n = counts(SB.base);
    document.getElementById("counts").replaceChildren(...[
      toggle("star", n.starred, " starred", "amber", "the starred (priority) cards"),
      toggle("focus", n.needs_jake, " need you", "red", "the cards that need you"),
      toggle("failed", n.failed, n.failed === 1 ? " failed turn" : " failed turns", "red", "sessions whose last turn failed"),
      toggle("reap", n.reapable, " reapable", "green", "the cards offering Reap"),
      n.manual ? h("span", { class: "pill purple" }, n.manual + " manual") : null,
      SB.filters.active() ? h("span", { class: "pill", title: "Shown of all workspaces" }, new Set(SB.view.flatMap((c) => c.cards.map(c => c.id))).size + " of " + (n.total || 0))
        : h("span", { class: "pill" }, (n.total || 0) + " cards"),
      d.dryRun ? h("span", { class: "pill amber", title: "SSWT_BOARD_DRY_RUN=1: actions log their commands only" }, "dry run") : null,
      d.readOnly ? h("span", { class: "pill", title: "Actions only run from this Mac's page" }, "read-only") : null].filter(Boolean));
    const banners = (d.banners || []).map((b) => h("div", { class: "banner" },
      b.kind === "github-rate" ? `GitHub rate limit reached (${b.repos} repos): PR data is stale until ${b.until ? new Date(b.until * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "the quota resets"}`
      : b.kind === "host" ? `Host ${b.host}: ${b.error} (showing its last known cards)` : `GitHub ${b.repo}: ${b.error} (PR data may be stale)`));
    if (d.error) banners.push(h("div", { class: "banner" }, "Last refresh failed: " + d.error));
    document.getElementById("banners").replaceChildren(...banners);
  }

  SB.header = { render: renderHeader };
})();
