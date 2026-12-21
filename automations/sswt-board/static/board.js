// sswt board: state, polling and the board itself (Rows and Columns layouts; /chat swaps the lanes
// for chat.js).
// settings.js picks what's on the board, priority.js the Rows order, filters.js narrows the
// cards (SB.view); pane.js renders the detail pane; keys.js owns the keyboard. All text goes in through
// textContent, never innerHTML.
(function () {
  "use strict";
  const SB = (window.SB = {
    data: null, fetchedAt: 0, selected: null, picks: {}, submitted: {}, layout: null,
    token: (document.querySelector('meta[name="sswt-token"]') || {}).content || "",
    chatPage: /\/chat$/.test(location.pathname),
  });
  SB.store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
  };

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

  const ACTION_LABEL = (SB.ACTION_LABEL = { focus: "Focus", reap: "Reap", release: "Release", post_pr: "/post-pr", clear_hold: "Clear hold", open_pr: "Open PR", open_preview: "Preview" });

  // The card's priority star, its stage action (Reap, Release, /post-pr, Clear hold; Open PR is in the pane) and a neutral
  // Focus whenever the card has a workspace to open (worktree cards open their root's).
  function cardButtons(c, placement = "") {
    const acts = (c.actions || []).filter(a => a !== "reap" || !SB.groups?.on());
    const stage = acts.find((a) => a !== "send" && a !== "reply" && a !== "focus" && a !== "open_pr" && a !== "open_preview");  // Open PR lives in the pane only; Preview is its own icon link
    const button = (act) => {
      const btn = h("button", {
        type: "button", class: act === "reap" ? "btn reap" : "btn", "data-act": act, "data-card": c.id, disabled: SB.data.readOnly || SB.cardOffline(c, act),
        onclick: (e) => {
          e.stopPropagation();
          if (act === "focus") return SB.focusBtn.click(c.id);  // focuses Paradev; the pane stays as it is
          SB.select(c.id, { placement }); SB.pane.startAction(c.id, act);
        },
      }, ACTION_LABEL[act] || act);
      if (act === "focus") SB.focusBtn.apply(btn, c.id);
      return btn;
    };
    const preview = acts.includes("open_preview") ? SB.previews.cardButton(c, placement) : null;
    return h("span", { class: "card-acts" }, preview, SB.marks.star(c, placement), stage ? button(stage) : null, acts.includes("focus") ? button("focus") : null);
  }

  function renderCard(c, placement = "") {
    const [status, scls] = statusOf(c);
    const needs = (c.needs_jake || []).length > 0;
    const qs = (c.decisions && c.decisions.questions) || [];
    const cls = ["card", needs ? "needs" : c.manual ? "manual" : "", SB.marks.on(c) ? "starred" : "", SB.selected === c.id ? "selected" : "", c.stale ? "stale" : "", SB.submitted[c.id] ? "submitted" : ""].join(" ");
    const note = needs && !qs.length ? h("div", { class: "note red" }, c.ask_user ? ["Question: ", ...SB.inline(c.ask_user)] : c.needs_jake.join(" · "))
      : c.manual ? h("div", { class: "note purple" }, "✋ held in " + (c.column_label || c.column) + (c.manual.reason ? ": " + c.manual.reason : ""))
      : null;
    return h("article", {
      class: cls, tabindex: "-1", "data-id": c.id, "data-place": placement, role: "button", "aria-pressed": SB.selected === c.id ? "true" : "false",
      onclick: () => SB.select(c.id, { placement }),
    },
      h("div", { class: "l1" },
        h("span", { class: "name", title: c.branch }, (c.glyph ? c.glyph + " " : "") + c.name)),
      h("div", { class: "chips" }, SB.snooze.chip(c), (SB.priority.on() || (SB.groups?.on() && SB.layout === "rows")) ? h("span", { class: "chip stage" }, c.column_label || c.column) : null,
        (c.chips || []).map(([label, tone]) => h("span", { class: "chip " + tone }, label)), SB.agent.chip(c),
        h("span", { class: "spacer" }), SB.evidence ? SB.evidence.targets(c) : null, cardButtons(c, placement)),
      SB.groups?.on() && c.role === "orchestrator" ? h("div", { class: "note" }, "Shared session") : null,
      note, SB.focusBtn.note(c.id),
      qs.length ? h("div", { class: "q" }, h("span", { class: "qmark" }, "?"), h("span", { class: "qt" }, SB.inline(qs[0].text)),
        qs.length > 1 ? h("span", { class: "more" }, "+" + (qs.length - 1)) : null) : null,
      h("footer", { class: "card-meta" },
        h("span", { class: "status " + scls }, h("span", { class: "dot" }), status),
        h("span", { class: "age", title: "Last activity", "data-t": c.last_activity || null }, SB.ago(c.last_activity))));
  }

  function renderBoard() {
    if (SB.chat?.on) return SB.chat.render(document.getElementById("board"));
    const d = SB.data;
    const F = SB.filters;
    const board = document.getElementById("board");
    board.className = "board " + SB.layout + (F.active() ? " filtered" : "") + (SB.priority.on() ? " flat" : "");
    const none = !SB.base.length ? "No sessions or worktrees." : SB.view.some((c) => c.cards.length) ? null
      : F.q.trim() ? "No cards match. Esc clears the search." : "No cards match these filters.";
    if (none) return board.replaceChildren(h("div", { class: "empty" }, none));  // in place of the lanes, so Columns can't push it off-screen
    if (SB.groups.on()) SB.groups.render(board, renderCard);
    else if (SB.priority.on()) {
      board.replaceChildren(h("section", { class: "lane", "data-col": SB.view[0].id }, SB.view[0].cards.map(c => renderCard(c))));
    } else board.replaceChildren(...SB.view.map((col) => {
      const n = F.active() ? col.cards.length + " of " + col.total : col.total;
      return h("section", { class: "lane" + (col.cards.length ? "" : " empty-lane"), "data-col": col.id },
        h("h2", null, col.label, " ", h("span", { class: "n" }, n)),
        col.cards.map(c => renderCard(c)));
    }));
    const stop = board.querySelector(".card.selected") || board.querySelector(".card");  // the board's one Tab stop; arrows move within it
    if (stop) stop.tabIndex = 0;
  }

  // Keep the selection on a visible card: if a filter hides it, take the nearest visible
  // card in reading order (forward first), or clear it when nothing is visible.
  function keepSelectionVisible() {
    if (SB.chatPage) return;  // the chat picks the pane's card, whatever the board's filters say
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

  // The selected card (and which copy of it, in grouped views) survives a page reload: kept in this
  // tab's sessionStorage, so a new tab starts with nothing selected. A card that is gone or filtered
  // out clears it through keepSelectionVisible like any other selection.
  const SEL_KEY = "sswt-board-selected";
  let toScroll = false;
  if (!SB.chatPage) try {  // on /chat the server's surfaced card wins, and the board's selection is left alone
    const o = JSON.parse(sessionStorage.getItem(SEL_KEY) || "null");
    if (o && typeof o.id === "string") { SB.selected = o.id; SB.placement = o.place || ""; toScroll = true; }
  } catch (e) { /* storage blocked */ }
  let savedSel = "";
  function persistSelection() {
    if (SB.chatPage) return;
    const v = SB.selected ? JSON.stringify({ id: SB.selected, place: SB.placement || "" }) : "";
    if (v === savedSel) return;
    savedSel = v;
    try { if (v) sessionStorage.setItem(SEL_KEY, v); else sessionStorage.removeItem(SEL_KEY); } catch (e) { /* storage blocked */ }
  }

  SB.render = function () {
    if (!SB.data) return;
    SB.data.columns.forEach((col) => col.cards.forEach((c) => { c.column_label = col.label; }));
    // base: what the settings let on the board (agent worktrees hidden by default); lanes:
    // Stage columns, or one flat Priority/Activity list in Rows; view: lanes after search and filters.
    const cols = SB.data.columns.map((col) => Object.assign({}, col, { cards: SB.order.sort(col.cards.filter(SB.settings.shows)) }));
    SB.base = cols.flatMap((c) => c.cards);
    SB.lanes = SB.priority.lanes(cols);
    SB.view = SB.filters.view(SB.lanes);
    if (SB.groups.on()) SB.view = SB.groups.view(SB.view);
    keepSelectionVisible();
    persistSelection();
    SB.header.render();
    SB.filters.renderChips();
    renderBoard();
    SB.pane.render();
    if (toScroll && SB.selected) {  // once, after a reload: bring the restored card into view
      toScroll = false;
      document.querySelector(".card.selected")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };

  SB.select = function (id, opts) {
    SB.selected = id;
    SB.placement = opts?.placement || "";
    SB.render();
    const el = document.querySelector(`.card[data-id="${CSS.escape(id || "")}"]${SB.placement ? `[data-place="${CSS.escape(SB.placement)}"]` : ""}`);
    if (el) { el.scrollIntoView({ block: "nearest", inline: "nearest" }); if (!opts || !opts.noFocus) el.focus({ preventScroll: true }); }
  };

  // A card whose prompt was just submitted is waiting on the agent, so it stays greyed out until
  // there is something to act on again: the agent has worked and is idle or blocked, or its Decisions
  // / tail block changed. A fetch that started before the submission, or a poll that still shows the
  // agent idle with the old block, proves nothing. If the agent never started working (the typed
  // text didn't land), the card un-greys after NEVER_STARTED_MS so it can't stay grey for good.
  const NEVER_STARTED_MS = 2 * 60 * 1000;
  const blockHash = (c) => (c.decisions && c.decisions.hash) || (c.tail && c.tail.hash) || "";
  // "Needs you" for the header count and the filter: a card you just answered is waiting on the agent.
  SB.needsYou = (c) => !!(c.needs_jake || []).length && !SB.submitted[c.id];
  SB.markSubmitted = function (c) {
    SB.submitted[c.id] = { at: Date.now(), hash: blockHash(c), working: false };
  };
  function settle(startedAt, d) {
    const byId = new Map(d.columns.flatMap((col) => col.cards).map((c) => [c.id, c]));
    let settled = false;
    for (const [id, s] of Object.entries(SB.submitted)) {
      if (s.at > startedAt) continue;
      const c = byId.get(id);
      const busy = !!c && (c.state === "working" || c.state === "starting");
      if (busy) s.working = true;
      const answered = !!c && !busy && (s.working || blockHash(c) !== s.hash);
      if (!c || answered || (!s.working && startedAt - s.at > NEVER_STARTED_MS)) { delete SB.submitted[id]; settled = true; }
    }
    return settled;
  }

  // Apply a board payload. One that matches the last (bar its timestamps) only moves the clocks,
  // so a poll keeps focus, text selection and open menus; keep.js restores focus after a real render.
  // A failure banner from an earlier fetch forces the render that clears it.
  let lastSig = "", failed = false;
  function land(d, startedAt) {
    const settled = settle(startedAt, d);
    const sig = JSON.stringify(Object.assign({}, d, { generatedAt: 0, now: 0 }));
    SB.fetchedAt = Date.now();
    if (SB.data && sig === lastSig && !settled && !failed) { SB.data.generatedAt = d.generatedAt; SB.data.now = d.now; return tick(); }
    lastSig = sig;
    failed = false;
    SB.data = d;
    SB.filters.prune();
    SB.render();
  }

  // The relative times: the header's "ago" and each card's age.
  function tick() {
    if (!SB.data) return;
    const a = document.getElementById("ago");
    if (a) a.textContent = SB.ago(SB.data.generatedAt) === "now" ? "just now" : SB.ago(SB.data.generatedAt) + " ago";
    document.querySelectorAll(".age[data-t]").forEach((e) => { e.textContent = SB.ago(+e.dataset.t); });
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
      if (version !== fetchVersion) return;
      land(d, startedAt);
    } catch (e) {
      if (version !== fetchVersion) return;
      failed = true;
      document.getElementById("banners").replaceChildren(h("div", { class: "banner" }, "Board unreachable: " + e.message));
      if (!SB.data) document.getElementById("board").replaceChildren(h("div", { class: "empty" }, "Can't reach the board server. Trying again every 15 seconds."));
    }
  };

  // A token from before a server restart: Refresh reloads once for the new one; a repeat within a minute shows the error.
  const reloadForToken = (SB.reloadForToken = function () {
    let last = 0;
    try { last = +sessionStorage.getItem("sswt-board-token-reload") || 0; sessionStorage.setItem("sswt-board-token-reload", String(Date.now())); } catch (e) { /* private mode */ }
    return Date.now() - last >= 60000 && (location.reload(), true);
  });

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
      if (r.status === 403 && /bad token/.test(d.error || "") && reloadForToken()) return;
      if (!r.ok) throw new Error(d.error || r.status);
      if (version !== fetchVersion) return;
      land(d, startedAt);
    } catch (e) {
      failed = true;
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
    SB.prefs.setDisplay(SB.prefs.layoutKey(), layout);
    document.querySelectorAll("#layout button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.layout === layout)));
    if (SB.priority) SB.priority.sync();
    if (SB.data) SB.render();
  });

  // "auto" is the stored value for System: no data-theme, so board.css follows the OS's
  // prefers-color-scheme live (a flip while the page is open repaints with no script).
  const THEMES = ["light", "auto", "dark"];
  function setTheme(t) {
    if (t === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
    document.querySelectorAll("#theme button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themeChoice === t)));
    SB.prefs.setDisplay("theme", t);
  }

  document.addEventListener("DOMContentLoaded", () => {
    setLayout(SB.prefs.display(SB.prefs.layoutKey()) || (window.innerWidth < 900 ? "rows" : "columns"));
    setTheme(THEMES.includes(SB.prefs.display("theme")) ? SB.prefs.display("theme") : "auto");
    document.querySelectorAll("#layout button").forEach((b) => b.addEventListener("click", () => setLayout(b.dataset.layout)));
    document.getElementById("refresh").addEventListener("click", SB.refreshNow);
    document.querySelectorAll("#theme button").forEach((b) => b.addEventListener("click", () => setTheme(b.dataset.themeChoice)));
    SB.filters.load();
    SB.priority.load();
    SB.settings.load();
    SB.filters.renderChips();  // from the saved prefs, so the header has its final height before data lands
    SB.refresh();
    // A hidden tab stops polling, and the server pauses its own refresh once nothing has asked
    // for the board for a while; coming back refreshes at once, and again as the new data lands.
    setInterval(() => { if (!document.hidden) SB.refresh(); }, 15000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { SB.refresh(); setTimeout(SB.refresh, 4000); } });
    setInterval(tick, 5000);
  });
})();
