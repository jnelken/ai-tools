// sswt board: the keyboard. ↑/↓ move the selection in reading order (Rows: lanes top to
// bottom; Columns: down the column), ←/→ move between columns (Columns only), all over the
// visible cards only (SB.view, after search and filters). A–Z pick a letter on the open card,
// Enter sends those picks (also from a focused pick or "go" button), / focuses search, Esc closes a confirm, then clears the search, then closes the
// pane. Ignored while typing in a field and whenever a modifier is held, so browser shortcuts
// keep working. On /chat (chat.js) there are no board cards or search: / goes to the composer,
// Esc only cancels a confirm, arrows scroll as usual, and letters need the pane in view.
(function () {
  "use strict";
  const SB = window.SB;

  function move(dy, dx) {
    const elements = [...document.querySelectorAll(".card")];
    if (!elements.length) return;
    let index = elements.findIndex(e => e.dataset.id === SB.selected && (!SB.placement || e.dataset.place === SB.placement));
    if (index < 0) index = elements.findIndex(e => e.dataset.id === SB.selected);
    let next;
    if (index < 0) next = elements[0];
    else if (SB.layout === "columns") {
      const lane = elements[index].closest(".lane");
      const lanes = [...document.querySelectorAll(".lane")].filter(l => l.querySelector(".card"));
      const cards = [...lane.querySelectorAll(".card")];
      const row = cards.indexOf(elements[index]);
      if (dx) {
        const other = lanes[Math.max(0, Math.min(lanes.length - 1, lanes.indexOf(lane) + dx))];
        const choices = [...other.querySelectorAll(".card")];
        next = choices[Math.min(row, choices.length - 1)];
      } else next = cards[Math.max(0, Math.min(cards.length - 1, row + dy))];
    } else next = elements[Math.max(0, Math.min(elements.length - 1, index + dy))];
    SB.select(next.dataset.id, { placement: next.dataset.place });
  }

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    if (SB.chat?.on) {
      if (k === "/") { e.preventDefault(); document.getElementById("chat-input")?.focus(); return; }
      if (k === "Escape") { if (SB.pane.confirm) { SB.pane.confirm = null; SB.pane.render(); } return; }
      if (k.startsWith("Arrow") || !SB.chat.paneShown()) return;
    }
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
    } else if ((k === "Enter" || k === " ") && t && t.classList.contains("card") && t.dataset.id !== SB.selected) {
      e.preventDefault();  // a card reached by Tab opens like a click
      SB.select(t.dataset.id, { placement: t.dataset.place });
    } else if (k === "Enter" && SB.selected) {
      // A focused pick or "go" sends like the Send button; any other button or link gets its own click.
      if (t && (t.tagName === "BUTTON" || t.tagName === "A") && !t.classList.contains("card") && t.dataset.enter !== "send") return;
      e.preventDefault();
      SB.pane.send();
    } else if (/^[a-zA-Z]$/.test(k) && SB.selected) {
      const c = SB.card(SB.selected);
      if (c && c.decisions && !SB.data.readOnly && !SB.cardOffline(c)) {
        e.preventDefault();
        SB.pane.pickLetter(k.toUpperCase());
      }
    }
  });
})();
