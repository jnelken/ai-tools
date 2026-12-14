// sswt board: snooze (💤), the opposite of a star. The pane's Snooze button hides a card for an
// hour, four hours, until tomorrow 9 AM, or until its stage changes (snooze.py). A snoozed card
// is off the board unless ⋯ "Show snoozed cards" is on, where it shows dimmed with a 💤 chip.
// It wakes by itself when it starts needing Jake. The page updates at once and POSTs api/snooze.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const Z = (SB.snooze = { openFor: null, busy: false, error: null });
  const now = () => Date.now() / 1000;

  function tomorrow9() {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime() / 1000;
  }
  const CHOICES = [["1 hour", () => now() + 3600], ["4 hours", () => now() + 4 * 3600],
    ["Tomorrow 9 AM", tomorrow9], ["Until its stage changes", () => null]];

  Z.on = (c) => !!(c && c.snoozed);
  // Keyboard focus moves into the menu when it opens and back to its button (Snooze or Wake) when it closes.
  const refocus = (sel) => document.querySelector(sel)?.focus();
  Z.when = (s) => (s.until ? "until " + new Date(s.until * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })
    : "until its stage changes");

  Z.set = async function (c, on, until) {
    if (Z.busy || SB.data?.readOnly) return;
    Z.busy = true;
    Z.error = null;
    Z.openFor = null;
    const before = c.snoozed;
    c.snoozed = on ? { until, column: c.column } : null;
    SB.render();
    refocus(SB.selected === c.id ? "#pane .btn.snooze" : ".card.selected");  // a snoozed card leaves the board; the pane moves on
    try {
      const r = await fetch("api/snooze", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token, id: c.id, on, until }) });
      const d = await r.json();
      if (SB.prefs.stale(r, d) && SB.prefs.keep("api/snooze", { id: c.id, on, until })) return;  // re-sent after the reload
      if (!r.ok || !d.ok) throw new Error(d.error || r.status);
    } catch (e) {
      c.snoozed = before;
      Z.error = { id: c.id, text: "Snooze not saved: " + e.message };
    } finally {
      Z.busy = false;
      SB.render();
    }
  };

  // The pane's Snooze button and its menu, or Wake on a snoozed card.
  Z.button = function (c) {
    const ro = !!SB.data?.readOnly;
    const err = Z.error && Z.error.id === c.id ? h("div", { class: "note red" }, Z.error.text) : null;
    if (Z.on(c)) {
      const title = "Snoozed " + Z.when(c.snoozed) + ". Wake it";
      return h("span", { class: "menu-wrap snooze-wrap" }, h("button", { type: "button", class: "btn snooze on", title, "aria-label": title,
        disabled: ro || Z.busy, onclick: () => Z.set(c, false) },
        h("span", { class: "ico", "aria-hidden": "true" }, "\u2600\ufe0e"), h("span", { class: "lbl" }, "Wake")), err);
    }
    const open = Z.openFor === c.id;
    const btn = h("button", { type: "button", class: "btn snooze", title: "Snooze: hide this card for a while", "aria-label": "Snooze",
      "aria-haspopup": "true", "aria-expanded": String(open), disabled: ro,
      onclick: (e) => { e.stopPropagation(); Z.openFor = open ? null : c.id; Z.error = null; SB.pane.render(); if (!open) refocus(".snooze-menu .menu-row"); } },
      h("span", { class: "ico", "aria-hidden": "true" }, "\u263e"), h("span", { class: "lbl" }, "Snooze"));
    const menu = open ? h("div", { class: "menu snooze-menu", role: "group", "aria-label": "Snooze this card" },
      h("div", { class: "menu-title" }, "Snooze"),
      CHOICES.map(([label, until]) => h("button", { type: "button", class: "menu-row", disabled: Z.busy,
        onclick: () => Z.set(c, true, until()) }, label))) : null;
    return h("span", { class: "menu-wrap snooze-wrap" }, btn, menu, err);
  };

  // The card's 💤 chip (only seen with "Show snoozed cards" on).
  Z.chip = (c) => (Z.on(c) ? h("span", { class: "chip snooze", title: "Snoozed " + Z.when(c.snoozed) }, "💤") : null);

  document.addEventListener("click", (e) => {
    if (Z.openFor && !e.target.closest(".snooze-wrap")) { Z.openFor = null; SB.pane.render(); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && Z.openFor) { e.stopPropagation(); Z.openFor = null; SB.pane.render(); refocus("#pane .btn.snooze"); }
  }, true);
})();
