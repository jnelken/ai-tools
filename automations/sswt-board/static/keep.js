// sswt board: keyboard focus survives a re-render. A render rebuilds the header counts, filter
// pills, board and pane, which replaces the focused element; this finds its counterpart by a stable
// key and focuses it again. (A poll whose data is unchanged skips the render altogether: board.js.)
// The reply box restores its own cursor (pane.js), so a field that still has focus is left alone.
(function () {
  "use strict";
  const SB = window.SB;
  const SCOPES = "#counts, #fchips, #board, #pane, #hosts";
  const FOCUSABLE = "button, a[href], input, summary, .card, .opt, [data-k]";

  // An element's identity across renders: an explicit data-k, a card or card button by its ids, a
  // fold by its section, else its label within its scope (with its index among equals).
  function key(el) {
    if (!el || el === document.body || !el.closest || !el.closest(SCOPES)) return null;
    if (el.id) return "#" + el.id;
    if (el.dataset.k) return "k:" + el.dataset.k;
    if (el.classList.contains("card")) return `card:${el.dataset.id}:${el.dataset.place || ""}`;
    if (el.dataset.act) return `act:${el.dataset.act}:${el.dataset.card || ""}:${el.closest(".card")?.dataset.place || ""}`;
    if (el.tagName === "SUMMARY") return "sec:" + el.parentElement.className;
    const scope = el.closest(SCOPES).id;
    return `${scope}:${el.tagName}:${el.getAttribute("aria-label") || el.textContent.trim()}`;
  }

  function find(k, nth) {
    if (k.startsWith("#")) return document.getElementById(k.slice(1));
    const all = [...document.querySelectorAll(SCOPES)].flatMap((s) => [...s.querySelectorAll(FOCUSABLE)]).filter((e) => key(e) === k);
    return all[Math.min(nth, all.length - 1)] || null;
  }

  function keeping(render) {
    return function () {
      const was = document.activeElement;
      const k = key(was);
      const nth = k && !k.startsWith("#") ? [...document.querySelectorAll(SCOPES)].flatMap((s) => [...s.querySelectorAll(FOCUSABLE)]).filter((e) => key(e) === k).indexOf(was) : 0;
      const out = render.apply(this, arguments);
      const now = document.activeElement;
      if (k && (!now || now === document.body || !now.isConnected)) {
        const el = find(k, Math.max(0, nth));
        if (el && !el.disabled && el.getAttribute("aria-disabled") !== "true") el.focus({ preventScroll: true });
      }
      return out;
    };
  }

  document.addEventListener("DOMContentLoaded", () => {
    SB.render = keeping(SB.render);
    SB.pane.render = keeping(SB.pane.render);
    SB.filters.renderChips = keeping(SB.filters.renderChips);
  });
})();
