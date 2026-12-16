// sswt board: priority stars (★). The pane's Priority button opens a menu of the keys this card
// can be starred by (this session, its worktree, its PR, its ticket; marks.py keys_of); with just one key
// (this session) it is a one-click toggle and the card's ☆/★ does the same. A starred
// key stars every card carrying it: they lead their lane and the Priority sort (order.js,
// priority.js), show a ★ chip, and count in the "N starred" header toggle. The page updates
// at once and POSTs api/mark; the server clears a star once its work is merged or gone.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const M = (SB.marks = { openFor: null, busy: false, error: null });

  M.on = (c) => !!(c && c.starred && c.starred.length);
  // Keyboard focus moves into the menu when it opens and back to its button when Esc closes it.
  const refocus = (sel) => document.querySelector(sel)?.focus();

  function everyCard() {
    return SB.data ? SB.cards().concat(SB.data.worktrees || []) : [];
  }

  // Star or unstar `key` on every loaded card that carries it.
  function paint(key, on) {
    for (const c of everyCard()) {
      if (!(c.mark_keys || []).some((k) => k.key === key)) continue;
      const rest = (c.starred || []).filter((k) => k !== key);
      c.starred = on ? rest.concat(key) : rest;
    }
  }

  M.toggle = async function (key, on, label) {
    if (M.busy || SB.data?.readOnly) return;
    M.busy = true;
    M.error = null;
    paint(key, on);
    SB.render();
    try {
      const r = await fetch("api/mark", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token, key, on, label }) });
      const d = await r.json();
      if (SB.prefs.stale(r, d) && SB.prefs.keep("api/mark", { key, on, label })) return;  // re-sent after the reload
      if (!r.ok || !d.ok) throw new Error(d.error || r.status);
    } catch (e) {
      paint(key, !on);
      M.error = "Star not saved: " + e.message;
    } finally {
      M.busy = false;
      SB.render();
    }
  };

  // One key to star by (just this session): Priority is a plain toggle with no menu. The same count
  // builds the menu's rows, so the two can't disagree.
  M.single = (c) => (c.mark_keys || []).length === 1;

  // Star or clear the one key of a single-key card, then hand focus back to the button that was
  // clicked (the re-render replaces it).
  async function flip(c, sel) {
    const k = c.mark_keys[0];
    const had = !!sel && document.activeElement && document.activeElement.matches(sel);
    await M.toggle(k.key, !(c.starred || []).includes(k.key), k.label);
    if (had) refocus(sel);
  }

  // The pane's Priority button: with one key a one-click toggle, with two or more it opens a menu of the keys.
  M.button = function (c) {
    const keys = c.mark_keys || [];
    if (!keys.length) return null;
    const on = M.on(c);
    const ro = !!SB.data?.readOnly;
    if (keys.length === 1) {
      const label = on ? "Priority (starred): click to clear" : "Mark as priority";
      return h("span", { class: "menu-wrap mark-wrap" },
        h("button", { type: "button", class: "btn star" + (on ? " on" : ""), title: label, "aria-label": label, "aria-pressed": String(on), disabled: ro,
          onclick: (e) => { e.stopPropagation(); M.openFor = null; M.error = null; return flip(c,"#pane .btn.star"); } },
          h("span", { class: "ico", "aria-hidden": "true" }, on ? "★" : "☆"), h("span", { class: "lbl" }, "Priority")),
        M.error ? h("div", { class: "note red" }, M.error) : null);
    }
    const open = M.openFor === c.id;
    const label = on ? "Priority (starred)" : "Mark as priority";
    const btn = h("button", { type: "button", class: "btn star" + (on ? " on" : ""), title: label, "aria-label": label,
      "aria-haspopup": "true", "aria-expanded": String(open), disabled: ro,
      onclick: (e) => { e.stopPropagation(); M.openFor = open ? null : c.id; M.error = null; SB.pane.render(); if (!open) refocus(".mark-menu input"); } },
      h("span", { class: "ico", "aria-hidden": "true" }, on ? "★" : "☆"), h("span", { class: "lbl" }, "Priority"));
    const menu = open ? h("div", { class: "menu mark-menu", role: "group", "aria-label": "Star this card by" },
      h("div", { class: "menu-title" }, "Star by"),
      keys.map((k) => h("label", { class: "menu-row" },
        h("input", { type: "checkbox", checked: (c.starred || []).includes(k.key), "data-k": "star:" + k.key,  // not disabled while saving, so it keeps focus (toggle ignores clicks meanwhile)
          onchange: (e) => M.toggle(k.key, e.target.checked, k.label) }),
        h("span", null, k.label))),
      M.error ? h("div", { class: "note red" }, M.error) : null) : null;
    return h("span", { class: "menu-wrap mark-wrap" }, btn, menu);
  };

  // The star in a card's button group (next to Focus): one click. ☆ stars the card by its first key (this
  // session; with more keys the pane's Priority menu picks others), ★ clears every star on it.
  M.star = function (c, placement = "") {
    const keys = c.mark_keys || [];
    const on = M.on(c);
    if (!keys.length && !on) return null;
    const label = on ? "Priority (starred): click to clear" : "Mark as priority";
    return h("button", { type: "button", class: "btn card-star" + (on ? " on" : ""), title: label, "aria-label": label, "aria-pressed": String(on),
      "data-k": "cardstar:" + c.id + ":" + placement, disabled: !!SB.data?.readOnly,
      onclick: async (e) => {
        e.stopPropagation();
        if (!on) return M.toggle(keys[0].key, true, keys[0].label);
        for (const k of keys.filter((k) => (c.starred || []).includes(k.key))) await M.toggle(k.key, false, k.label);
      } }, on ? "★" : "☆");
  };

  // The star chip, kept for places that want a read-only mark.
  M.chip = (c) => (M.on(c) ? h("span", { class: "chip star", title: "Priority: " + c.starred.join(", ") }, "★") : null);

  document.addEventListener("click", (e) => {
    if (M.openFor && !e.target.closest(".mark-wrap")) { M.openFor = null; SB.pane.render(); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && M.openFor) { e.stopPropagation(); M.openFor = null; SB.pane.render(); refocus("#pane .btn.star"); }
  }, true);
})();
