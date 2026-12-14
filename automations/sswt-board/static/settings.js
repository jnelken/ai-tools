// sswt board: the More settings menu (the ⋯ button in the header). Display toggles live here;
// each is a boolean in SB.settings, kept in the server's display prefs and mirrored in the URL
// (?agentwt=1; the URL wins on load). Add a future toggle by adding a row to TOGGLES.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const S = (SB.settings = { agentwt: false, vacant: true, group: false, snoozed: false, open: false });
  const TOGGLES = [
    { key: "group", param: "group", label: "Group by worktree", hint: "Show sessions together under each target worktree" },
    { key: "vacant", param: "vacant", default: true, label: "Show worktrees without a session",
      hint: "Keep worktrees visible after their agent session ends" },
    { key: "agentwt", param: "agentwt", label: "Show agent worktrees",
      hint: "Quiet short-lived worktrees (.claude/worktrees, .claude/jobs/*/tmp, /tmp, a scratchpad). One that needs you or has a live tab always shows" },
    { key: "snoozed", param: "snoozed", label: "Show snoozed cards", hint: "Cards snoozed from the pane; a snoozed card wakes when it needs you" },
  ];

  // Whether a card is on the board at all, before search and filters.
  S.shows = function (c) {
    return (S.agentwt || !c.agent_hidden) && (S.vacant || c.kind !== "worktree") && (S.snoozed || !c.snoozed);
  };

  function save() {
    const p = new URLSearchParams(location.search);
    for (const t of TOGGLES) {
      SB.prefs.setDisplay(t.key, S[t.key]);
      if (S[t.key] !== !!t.default) p.set(t.param, S[t.key] ? "1" : "0"); else p.delete(t.param);
    }
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  }

  S.load = function () {
    const p = new URLSearchParams(location.search);
    for (const t of TOGGLES) S[t.key] = p.has(t.param) ? p.get(t.param) === "1" : (SB.prefs.display(t.key) ?? !!t.default);
    save();
    render();
  };

  S.set = function (key, value) {
    S[key] = value;
    save();
    render();
    SB.render();
  };

  function render() {
    const menu = document.getElementById("settings-menu");
    const btn = document.getElementById("settings");
    btn.setAttribute("aria-expanded", String(S.open));
    menu.hidden = !S.open;
    const n = { agentwt: SB.data ? SB.cards().filter((c) => c.agent_hidden).length : null,
      snoozed: SB.data ? SB.cards().filter((c) => c.snoozed).length : null };
    menu.replaceChildren(h("div", { class: "menu-title" }, "More settings"), ...TOGGLES.map((t) =>
      h("div", { class: "menu-item" },
        h("label", { class: "menu-row" },
          h("input", { type: "checkbox", checked: S[t.key], "data-k": "setting:" + t.key, "aria-describedby": "hint-" + t.key, onchange: (e) => S.set(t.key, e.target.checked) }),
          h("span", null, t.label, n[t.key] != null ? h("span", { class: "menu-n" }, " " + n[t.key]) : null)),
        h("div", { class: "note menu-hint", id: "hint-" + t.key }, t.hint))));  // visible helper text, and the checkbox's description
  }

  S.toggle = function (open) {
    S.open = open === undefined ? !S.open : open;
    render();
    if (S.open) { const first = document.querySelector("#settings-menu input"); if (first) first.focus(); }
  };

  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("settings");
    btn.addEventListener("click", (e) => { e.stopPropagation(); S.toggle(); });
    document.getElementById("settings-menu").addEventListener("click", (e) => e.stopPropagation());
    document.addEventListener("click", () => { if (S.open) S.toggle(false); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && S.open) { e.stopImmediatePropagation(); S.toggle(false); btn.focus(); }
    }, true);
  });
})();
