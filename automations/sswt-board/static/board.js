// sswt board: state, polling and the board itself (Rows and Columns layouts).
// settings.js picks what's on the board, priority.js the Rows order, filters.js narrows the
// cards (SB.view); pane.js renders the detail pane; keys.js owns the keyboard. All text goes in through
// textContent, never innerHTML.
(function () {
  "use strict";
  const SB = (window.SB = {
    data: null, fetchedAt: 0, selected: null, picks: {}, submitted: {}, layout: null,
    token: (document.querySelector('meta[name="sswt-token"]') || {}).content || "",
  });
  const store = (SB.store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
  });

  SB.h = function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  };
  const h = SB.h;

  SB.ago = function (epoch) {
    if (!epoch) return "";
    const s = Math.max(0, Date.now() / 1000 - epoch);
    if (s < 60) return "now";
    if (s < 3600) return Math.floor(s / 60) + "m";
    if (s < 86400) return Math.floor(s / 3600) + "h";
    return Math.floor(s / 86400) + "d";
  };

  SB.cards = function () {
    return SB.data ? SB.data.columns.flatMap((c) => c.cards) : [];
  };
  SB.card = function (id) {
    return SB.cards().find((c) => c.id === id) || (SB.data?.worktrees || []).find(w => w.id === id) || null;
  };

  const statusOf = (SB.statusOf = function (c) {
    const states = (c.terminals || []).map((t) => t.state).filter(Boolean);
    if (c.needs_jake && c.needs_jake.length) return ["asked you", "asked"];
    if (states.includes("blocked")) return ["blocked", "blocked"];
    if (states.includes("working") || states.includes("starting")) return ["working", "working"];
    if (states.includes("idle")) return ["idle", ""];
    return ["no agent", ""];
  });

  const ACTION_LABEL = (SB.ACTION_LABEL = { focus: "Focus", reap: "Reap", release: "Release", post_pr: "/post-pr", clear_hold: "Clear hold", open_pr: "Open PR" });

  // The card's stage action (Reap, Release, /post-pr, Open PR, Clear hold) plus a neutral
  // Focus whenever the card has a workspace to open (worktree cards open their root's).
  function cardButtons(c, placement = "") {
    const acts = (c.actions || []).filter(a => a !== "reap" || !SB.groups?.on());
    const stage = acts.find((a) => a !== "send" && a !== "reply" && a !== "focus");
    const button = (act) => {
      if (act === "open_pr") {
        return h("a", { class: "btn", href: c.pr.url, target: "_blank", rel: "noopener", onclick: (e) => e.stopPropagation() }, "Open PR");
      }
      const btn = h("button", {
        type: "button", class: act === "reap" ? "btn reap" : "btn", "data-act": act, "data-card": c.id, disabled: SB.data.readOnly,
        onclick: (e) => {
          e.stopPropagation();
          if (act === "focus") return SB.focusBtn.click(c.id);  // focuses Paradev; the pane stays as it is
          SB.select(c.id, { placement }); SB.pane.startAction(c.id, act);
        },
      }, ACTION_LABEL[act] || act);
      if (act === "focus") SB.focusBtn.apply(btn, c.id);
      return btn;
    };
    return h("span", { class: "card-acts" }, stage ? button(stage) : null, acts.includes("focus") ? button("focus") : null);
  }

  function renderCard(c, placement = "") {
    const [status, scls] = statusOf(c);
    const needs = (c.needs_jake || []).length > 0;
    const qs = (c.decisions && c.decisions.questions) || [];
    const cls = ["card", needs ? "needs" : c.manual ? "manual" : "", SB.marks.on(c) ? "starred" : "", SB.selected === c.id ? "selected" : "", c.stale ? "stale" : "", SB.submitted[c.id] ? "submitted" : ""].join(" ");
    const note = needs && !qs.length ? h("div", { class: "note red" }, c.ask_user ? "Question: " + c.ask_user : c.needs_jake.join(" · "))
      : c.manual ? h("div", { class: "note purple" }, "✋ held in " + (c.column_label || c.column) + (c.manual.reason ? ": " + c.manual.reason : ""))
      : null;
    return h("article", {
      class: cls, tabindex: "-1", "data-id": c.id, "data-place": placement, role: "button", "aria-pressed": SB.selected === c.id ? "true" : "false",
      onclick: () => SB.select(c.id, { placement }),
    },
      h("div", { class: "l1" },
        h("span", { class: "name", title: c.branch }, (c.glyph ? c.glyph + " " : "") + c.name)),
      h("div", { class: "chips" }, SB.marks.chip(c), (SB.priority.on() || SB.groups?.on()) ? h("span", { class: "chip stage" }, c.column_label || c.column) : null,
        (c.chips || []).map(([label, tone]) => h("span", { class: "chip " + tone }, label)),
        h("span", { class: "spacer" }), cardButtons(c, placement)),
      SB.groups?.on() && c.role === "orchestrator" ? h("div", { class: "note" }, "Shared session") : null,
      SB.evidence ? SB.evidence.targets(c) : null,
      note,
      qs.length ? h("div", { class: "q" }, h("span", { class: "qmark" }, "?"), h("span", { class: "qt" }, qs[0].text),
        qs.length > 1 ? h("span", { class: "more" }, "+" + (qs.length - 1)) : null) : null,
      h("footer", { class: "card-meta" },
        h("span", { class: "status " + scls }, h("span", { class: "dot" }), status),
        h("span", { class: "age", title: "Last activity" }, SB.ago(c.last_activity))));
  }

  function renderBoard() {
    const d = SB.data;
    const F = SB.filters;
    const board = document.getElementById("board");
    board.className = "board " + SB.layout + (F.active() ? " filtered" : "") + (SB.priority.on() ? " flat" : "");
    if (SB.groups.on()) SB.groups.render(board, renderCard);
    else if (SB.priority.on()) {
      board.replaceChildren(h("section", { class: "lane", "data-col": "priority" }, SB.view[0].cards.map(c => renderCard(c))));
    } else board.replaceChildren(...SB.view.map((col) => {
      const n = F.active() ? col.cards.length + " of " + col.total : col.total;
      return h("section", { class: "lane" + (col.cards.length ? "" : " empty-lane"), "data-col": col.id },
        h("h2", null, col.label, " ", h("span", { class: "n" }, n)),
        col.cards.map(c => renderCard(c)));
    }));
    if (!SB.base.length) board.append(h("div", { class: "empty" }, "No sessions or worktrees."));
    else if (!SB.view.some((c) => c.cards.length)) board.append(h("div", { class: "empty" }, F.q.trim() ? "No cards match. Esc clears the search." : "No cards match these filters."));
  }

  // A header count that is also a filter (the same set as its filter): shown while it has
  // cards or is pressed, so a pressed toggle can always be unpressed.
  function toggle(key, count, label, tone, title) {
    const st = SB.filters.state("flag", key);
    if (!count && st === "off") return null;
    return h("button", { type: "button", class: "pill toggle " + tone, "aria-pressed": String(st !== "off"), "data-state": st,
      title: SB.filters.hint(title, st), onclick: () => SB.filters.cycle("flag", key) }, (st === "not" ? "not " : "") + (count || 0) + label);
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

  // Keep the selection on a visible card: if a filter hides it, take the nearest visible
  // card in reading order (forward first), or clear it when nothing is visible.
  function keepSelectionVisible() {
    if (!SB.selected) return;
    if (SB.groups.on() && (SB.view || []).some(col => col.groups?.some(g => g.id === SB.selected))) return;
    const all = SB.lanes.flatMap((c) => c.cards.map((x) => x.id));
    const shown = new Set(SB.view.flatMap((c) => c.cards.map((x) => x.id)));
    const i = all.indexOf(SB.selected);
    if (i < 0) { SB.selected = null; return; }
    if (shown.has(SB.selected)) return;
    for (let d = 1; d < all.length; d++) {
      for (const j of [i + d, i - d]) if (j >= 0 && j < all.length && shown.has(all[j])) { SB.selected = all[j]; return; }
    }
    SB.selected = null;
  }

  SB.render = function () {
    if (!SB.data) return;
    SB.data.columns.forEach((col) => col.cards.forEach((c) => { c.column_label = col.label; }));
    // base: what the settings let on the board (agent worktrees hidden by default); lanes:
    // Stage columns, or one Priority list in Rows; view: lanes after search and filters.
    const cols = SB.data.columns.map((col) => Object.assign({}, col, { cards: SB.order.sort(col.cards.filter(SB.settings.shows)) }));
    SB.base = cols.flatMap((c) => c.cards);
    SB.lanes = SB.priority.lanes(cols);
    SB.view = SB.filters.view(SB.lanes);
    if (SB.groups.on()) SB.view = SB.groups.view(SB.view);
    keepSelectionVisible();
    renderHeader();
    SB.filters.renderChips();
    renderBoard();
    SB.pane.render();
  };

  SB.select = function (id, opts) {
    SB.selected = id;
    SB.placement = opts?.placement || "";
    SB.render();
    const el = document.querySelector(`.card[data-id="${CSS.escape(id || "")}"]${SB.placement ? `[data-place="${CSS.escape(SB.placement)}"]` : ""}`);
    if (el) { el.scrollIntoView({ block: "nearest", inline: "nearest" }); if (!opts || !opts.noFocus) el.focus({ preventScroll: true }); }
  };

  // A card whose prompt was just submitted is likely stale until the next snapshot, so it stays
  // greyed out until a fetch that started after the submission lands.
  function settle(startedAt) {
    for (const id of Object.keys(SB.submitted)) if (SB.submitted[id] <= startedAt) delete SB.submitted[id];
  }

  function land(d, startedAt) {
    settle(startedAt);
    SB.data = d;
    SB.fetchedAt = Date.now();
    SB.filters.prune();
    SB.render();
  }

  let fetchVersion = 0;
  SB.refresh = async function () {
    if (document.getElementById("refresh")?.disabled) return;
    const version = ++fetchVersion;
    const startedAt = Date.now();
    try {
      const r = await fetch("api/board", { cache: "no-store" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.status);
      if (version === fetchVersion) land(d, startedAt);
    } catch (e) {
      if (version !== fetchVersion) return;
      document.getElementById("banners").replaceChildren(h("div", { class: "banner" }, "Board unreachable: " + e.message));
    }
  };

  SB.refreshNow = async function () {
    const button = document.getElementById("refresh");
    if (button.disabled) return;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    button.setAttribute("aria-label", "Refreshing board");
    button.title = "Refreshing board";
    document.getElementById("refresh-label").textContent = "Refreshing…";
    const version = ++fetchVersion;
    const startedAt = Date.now();
    try {
      const r = await fetch("api/refresh", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.status);
      if (version === fetchVersion) land(d, startedAt);
    } catch (e) {
      document.getElementById("banners").replaceChildren(h("div", { class: "banner" }, "Refresh failed: " + e.message));
    } finally {
      button.removeAttribute("aria-busy");
      button.setAttribute("aria-label", "Refresh board");
      button.title = SB.data?.readOnly ? "Refresh is available from this Mac" : "Refresh board";
      document.getElementById("refresh-label").textContent = "";
      button.disabled = !!SB.data?.readOnly;
    }
  };

  const setLayout = (SB.setLayout = function (layout) {
    SB.layout = layout;
    store.set("sswt-board-layout", layout);
    document.querySelectorAll("#layout button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.layout === layout)));
    if (SB.priority) SB.priority.sync();
    if (SB.data) SB.render();
  });

  const THEMES = ["auto", "light", "dark"];
  function setTheme(t) {
    if (t === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
    const btn = document.getElementById("theme");
    btn.title = "Theme: " + t;
    btn.textContent = t === "light" ? "☀" : t === "dark" ? "☾" : "◐";
    store.set("sswt-board-theme", t);
  }

  document.addEventListener("DOMContentLoaded", () => {
    setLayout(store.get("sswt-board-layout") || (window.innerWidth < 900 ? "rows" : "columns"));
    setTheme(THEMES.includes(store.get("sswt-board-theme")) ? store.get("sswt-board-theme") : "auto");
    document.querySelectorAll("#layout button").forEach((b) => b.addEventListener("click", () => setLayout(b.dataset.layout)));
    document.getElementById("refresh").addEventListener("click", SB.refreshNow);
    document.getElementById("theme").addEventListener("click", () => {
      const cur = store.get("sswt-board-theme") || "auto";
      setTheme(THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length]);
    });
    SB.filters.load();
    SB.priority.load();
    SB.settings.load();
    SB.refresh();
    // A hidden tab stops polling, and the server pauses its own refresh once nothing has asked
    // for the board for a while; coming back refreshes at once, and again as the new data lands.
    setInterval(() => { if (!document.hidden) SB.refresh(); }, 15000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { SB.refresh(); setTimeout(SB.refresh, 4000); } });
    setInterval(() => { const a = document.getElementById("ago"); if (a && SB.data) a.textContent = SB.ago(SB.data.generatedAt) === "now" ? "just now" : SB.ago(SB.data.generatedAt) + " ago"; }, 5000);
  });
})();
