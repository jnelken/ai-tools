// Group sessions by target worktree; shared orchestrators occur in every target group.
(function () {
  "use strict";
  const SB = window.SB, h = SB.h;
  const G = (SB.groups = {});
  G.on = () => !!SB.settings.group;
  G.item = id => (SB.data.worktrees || []).find(w => w.id === id);
  G.partition = function (cards) {
    const groups = new Map();
    for (const c of cards) {
      const ids = c.kind === "worktree" ? [c.worktree_id || c.id] :
        (c.targets || []).filter(t => G.item(t.id)).map(t => t.id);
      for (const id of ids.length ? ids : ["unlinked"]) {
        if (SB.filters.reap && !G.item(id)?.actions.includes("reap")) continue;
        if (!groups.has(id)) groups.set(id, { id, item: G.item(id), cards: [] });
        groups.get(id).cards.push(c);
      }
    }
    return [...groups.values()].sort((a, b) => (a.id === "unlinked") - (b.id === "unlinked"));
  };
  G.view = function (cols) {
    const group = col => {
      const groups = G.partition(col.cards);
      return Object.assign({}, col, { groups, cards: groups.flatMap(g => g.cards) });
    };
    if (SB.layout === "rows") return [group({ id: "groups", label: "Worktrees", cards: cols.flatMap(c => c.cards) })];
    return cols.map(group);
  };
  function header(g) {
    const w = g.item, sessions = g.cards.filter(c => c.kind === "session").length;
    const stage = w && SB.data.columns.find(col => col.id === w.column);
    const acts = w ? h("span", { class: "card-acts" },
      w.pr?.url ? h("a", { class: "btn", href: w.pr.url, target: "_blank", rel: "noopener" }, "Open PR") : null,
      (w.actions || []).includes("reap") ? h("button", { type: "button", class: "btn reap", "data-act": "reap",
        disabled: SB.data.readOnly, onclick: () => { SB.select(w.id); SB.pane.startAction(w.id, "reap"); } }, "Reap") : null) : null;
    return h("header", { class: "group-head" },
      h("div", { class: "group-title" }, w ? w.branch || w.name : "No worktree"),
      h("div", { class: "chips" },
        w ? h("span", { class: "chip" }, (w.repo || w.project || "").split("/").pop() + (w.pr?.number ? "#" + w.pr.number : "")) : null,
        stage ? h("span", { class: "chip stage" }, stage.label) : null,
        h("span", { class: "note" }, sessions + (sessions === 1 ? " session" : " sessions")),
        h("span", { class: "spacer" }), acts));
  }
  G.render = function (board, renderCard) {
    board.replaceChildren(...SB.view.map(col => h("section", { class: "lane" + (col.groups.length ? "" : " empty-lane"), "data-col": col.id },
      SB.layout === "columns" ? h("h2", null, col.label) : null,
      col.groups.map(g => h("section", { class: "worktree-group", "data-group": g.id }, header(g),
        g.cards.map(c => renderCard(c, col.id + ":" + g.id)))))));
  };
})();
