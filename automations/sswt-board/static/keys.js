// sswt board: the keyboard. ↑/↓ move the selection in reading order (Rows: lanes top to
// bottom; Columns: down the column), ←/→ move between columns (Columns only), all over the
// visible cards only (SB.view, after search and filters). A–Z pick a letter on the open card,
// Enter sends, / focuses search, Esc closes a confirm, then clears the search, then closes the
// pane. Ignored while typing in a field and whenever a modifier is held, so browser shortcuts
// keep working.
(function () {
  "use strict";
  const SB = window.SB;

  function lanes() {
    return (SB.view || []).filter((c) => c.cards.length);
  }

  function position(id) {
    const ls = lanes();
    for (let li = 0; li < ls.length; li++) {
      const ci = ls[li].cards.findIndex((c) => c.id === id);
      if (ci >= 0) return { ls, li, ci };
    }
    return { ls, li: -1, ci: -1 };
  }

  function move(dy, dx) {
    const { ls, li, ci } = position(SB.selected);
    if (!ls.length) return;
    if (li < 0) return SB.select(ls[0].cards[0].id);
    if (dx) {
      const nl = Math.min(ls.length - 1, Math.max(0, li + dx));
      const cards = ls[nl].cards;
      return SB.select(cards[Math.min(ci, cards.length - 1)].id);
    }
    if (SB.layout === "columns") {
      const cards = ls[li].cards;
      return SB.select(cards[Math.min(cards.length - 1, Math.max(0, ci + dy))].id);
    }
    const flat = ls.flatMap((l) => l.cards);
    const i = flat.findIndex((c) => c.id === SB.selected);
    SB.select(flat[Math.min(flat.length - 1, Math.max(0, i + dy))].id);
  }

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    if (k === "ArrowDown" || k === "ArrowUp") {
      e.preventDefault();
      move(k === "ArrowDown" ? 1 : -1, 0);
    } else if ((k === "ArrowLeft" || k === "ArrowRight") && SB.layout === "columns") {
      e.preventDefault();
      move(0, k === "ArrowRight" ? 1 : -1);
    } else if (k === "/") {
      e.preventDefault();
      const input = document.getElementById("search");
      input.focus();
      input.select();
    } else if (k === "Escape") {
      if (SB.pane.confirm) { SB.pane.confirm = null; SB.pane.render(); }
      else if (SB.filters.q.trim()) SB.filters.clearSearch();
      else if (SB.selected) SB.pane.close();
    } else if (k === "Enter" && SB.selected) {
      if (t && t.tagName === "BUTTON" && !t.classList.contains("card")) return; // let the button click
      e.preventDefault();
      SB.pane.send();
    } else if (/^[a-zA-Z]$/.test(k) && SB.selected) {
      const c = SB.card(SB.selected);
      if (c && c.decisions && !SB.data.readOnly) {
        e.preventDefault();
        SB.pane.pickLetter(k.toUpperCase());
      }
    }
  });
})();
