// sswt board: the numbered filter pills and their order. Each group (host, repo, type, agent family, model) numbers
// its pills 1..n; drag a pill (or focus it and press Alt+←/→) to reorder it within its group.
// A group Jake has reordered also sorts the cards: host, then repo, then type, family and model, each by pill
// number, ahead of the usual order (Priority still sorts by tier first). A group never
// reordered doesn't affect the sort. Starred cards (marks.js) always lead. The order is kept
// on the server (prefs.js).
(function () {
  "use strict";
  const SB = window.SB;
  const KEY = "sswt-board-order";  // the old localStorage key, moved to the server once
  const KINDS = ["host", "repo", "type", "family", "model"];
  const O = (SB.order = { saved: { host: [], repo: [], type: [], family: [], model: [] } });
  let drag = null;

  O.load = function () {
    try {
      const raw = SB.prefs.get("order", KEY) || {};
      for (const k of KINDS) O.saved[k] = Array.isArray(raw[k]) ? raw[k].filter((v) => typeof v === "string") : [];
    } catch (e) { for (const k of KINDS) O.saved[k] = []; }
  };
  function save() { SB.prefs.set("order", Object.assign({}, O.saved)); }

  O.any = () => KINDS.some((k) => O.saved[k].length);

  // keys in pill order: the remembered order first (for keys still present), the rest after in their usual order.
  O.sorted = function (kind, keys) {
    const pos = new Map(O.saved[kind].map((k, i) => [k, i]));
    return keys.filter((k) => pos.has(k)).sort((a, b) => pos.get(a) - pos.get(b)).concat(keys.filter((k) => !pos.has(k)));
  };

  // Move `key` next to `target` (after it when `after`); the whole group's order is remembered.
  O.place = function (kind, keys, key, target, after) {
    if (key === target) return;
    const list = O.sorted(kind, keys).filter((k) => k !== key);
    const at = list.indexOf(target);
    if (at < 0 || !keys.includes(key)) return;
    list.splice(at + (after ? 1 : 0), 0, key);
    O.saved[kind] = list;
    save();
    SB.render();
  };
  O.shift = function (kind, keys, key, by) {
    const list = O.sorted(kind, keys);
    const target = list[list.indexOf(key) + by];
    if (target) O.place(kind, keys, key, target, by > 0);
  };
  O.reset = function () {
    for (const k of KINDS) O.saved[k] = [];
    save();
    SB.render();
  };

  const rank = (kind, key) => { const i = O.saved[kind].indexOf(key); return i < 0 ? O.saved[kind].length : i; };
  const modelRank = (c) => rank("model", c.agent_model);
  const typeRank = (c) => Math.min(...SB.filters.typesOf(c).map((t) => rank("type", t)), O.saved.type.length);

  // Card comparator: 0 for every pair until a group has been reordered.
  O.cmp = function (a, b) {
    return rank("host", a.host) - rank("host", b.host) || rank("repo", a.project) - rank("repo", b.project)
      || (O.saved.type.length ? typeRank(a) - typeRank(b) : 0)
      || (O.saved.family.length ? rank("family", a.agent_family) - rank("family", b.agent_family) : 0)
      || (O.saved.model.length ? modelRank(a) - modelRank(b) : 0);
  };
  const star = (c) => (SB.marks.on(c) ? 0 : 1);
  O.sort = (cards) => cards.slice().sort((a, b) => star(a) - star(b) || O.cmp(a, b));

  function mark(el, side) { if (side) el.dataset.drop = side; else delete el.dataset.drop; }

  // Make a pill draggable within its group; `keys` is the group's keys in their usual order.
  O.attach = function (btn, kind, key, keys) {
    btn.draggable = true;
    btn.dataset.okind = kind;
    btn.dataset.okey = key;
    const after = (e) => e.clientX > btn.getBoundingClientRect().left + btn.offsetWidth / 2;
    btn.addEventListener("dragstart", (e) => {
      drag = { kind, key };
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", key);
      btn.classList.add("dragging");
    });
    btn.addEventListener("dragend", () => {
      drag = null;
      document.querySelectorAll("#fchips .fchip").forEach((b) => { b.classList.remove("dragging"); mark(b, ""); });
    });
    btn.addEventListener("dragover", (e) => {
      if (!drag || drag.kind !== kind || drag.key === key) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      mark(btn, after(e) ? "after" : "before");
    });
    btn.addEventListener("dragleave", () => mark(btn, ""));
    btn.addEventListener("drop", (e) => {
      if (!drag || drag.kind !== kind) return;
      e.preventDefault();
      const moved = drag.key;
      drag = null;
      O.place(kind, keys, moved, key, after(e));
      O.refocus(kind, moved);
    });
    btn.addEventListener("keydown", (e) => {
      if (!e.altKey || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
      e.preventDefault();
      O.shift(kind, keys, key, e.key === "ArrowLeft" ? -1 : 1);
      O.refocus(kind, key);
    });
  };

  // The pills are rebuilt on every render; put the keyboard focus back on the one that moved.
  O.refocus = function (kind, key) {
    const el = [...document.querySelectorAll("#fchips .fchip")].find((b) => b.dataset.okind === kind && b.dataset.okey === key);
    if (el) el.focus();
  };

  O.load();
})();
