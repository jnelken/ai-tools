// sswt board: search and filter chips. Search is a case-insensitive substring match over a
// card's name, branch, ticket, PR number and title, repo, host, column and pending question;
// host, repo, type and agent (family: claude/codex, model: opus, sol, ...) chips are multi-select. The header counts are toggles too: "N need you"
// keeps only cards that need Jake, "N reapable" only cards offering Reap, "N failed turns" only a failed last turn,
// "N starred" only starred (priority) cards (marks.js).
// Every pill has three states, cycled by clicking: off, on (keep only these), not (hide these).
// All combine with AND. State lives in the URL (?q=&host=&repo=&focus=1&reap=1&failed=1&star=1 plus
// xhost= xrepo= xtype= (family=/model= and xfamily=/xmodel= for the agent chips) nfocus=1 nreap=1 nfailed=1 nstar=1 for "not"; the URL wins on load) and on the server (prefs.js).
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const KEY = "sswt-board-filters";  // the old localStorage key, moved to the server once
  const FLAGS = ["focus", "reap", "failed", "star"];
  const SETS = { host: ["hosts", "xhosts"], repo: ["repos", "xrepos"], type: ["types", "xtypes"], family: ["families", "xfamilies"], model: ["models", "xmodels"] };
  const KEYS = ["q", ...Object.keys(SETS), ...Object.keys(SETS).map((k) => "x" + k), ...FLAGS, ...FLAGS.map((f) => "n" + f)];
  const F = (SB.filters = { q: "", hosts: new Set(), repos: new Set(), types: new Set(), xhosts: new Set(), xrepos: new Set(), xtypes: new Set(),
    families: new Set(), xfamilies: new Set(), models: new Set(), xmodels: new Set(),
    focus: false, reap: false, failed: false, star: false, nfocus: false, nreap: false, nfailed: false, nstar: false });

  F.active = function () {
    return !!(F.q.trim() || Object.values(SETS).some((k) => F[k[0]].size || F[k[1]].size) || FLAGS.some((f) => F[f] || F["n" + f]));
  };

  // A pill's state: "on" keeps only matching cards, "not" hides them. Clicking cycles off > on > not > off.
  F.state = function (kind, key) {
    if (kind === "flag") return F[key] ? "on" : F["n" + key] ? "not" : "off";
    return F[SETS[kind][0]].has(key) ? "on" : F[SETS[kind][1]].has(key) ? "not" : "off";
  };
  F.cycle = function (kind, key) {
    const next = { off: "on", on: "not", not: "off" }[F.state(kind, key)];
    if (kind === "flag") return F.set({ [key]: next === "on", ["n" + key]: next === "not" });
    const [inc, exc] = SETS[kind].map((k) => new Set(F[k]));
    inc.delete(key); exc.delete(key);
    if (next === "on") inc.add(key); else if (next === "not") exc.add(key);
    F.set({ [SETS[kind][0]]: inc, [SETS[kind][1]]: exc });
  };
  // State shows only as the pill's border colour, so the accessible name carries it too.
  F.named = (label, st) => st === "on" ? label + ", included" : st === "not" ? label + ", excluded" : null;
  F.hint = (what, st) => st === "on" ? `Showing only ${what}. Click again to hide them` : st === "not" ? `Hiding ${what}. Click to clear` : `Show only ${what}. Click twice to hide them`;

  function haystack(c, label) {
    const pr = c.pr || {};
    const qs = ((c.decisions && c.decisions.questions) || []).map((q) => q.text);
    return [c.name, c.branch, c.ticket, pr.number ? `#${pr.number}` : "", pr.title, c.repo, c.project, c.host,
      c.session_name, c.agent_family, c.agent_model, c.workspace?.name, ...(c.targets || []).map(t => [t.repo, t.branch, t.pr?.number].join(" ")), label, c.ask_user, ...qs].filter(Boolean).join("\n").toLowerCase();
  }

  const TYPES = { sswt: "sswt", git_worktree: "git worktree", root: "root", no_repo: "no-repo" };
  F.typesOf = c => {
    const origin = c.workspace?.type;
    const types = c.kind === "session" ? [origin === "worktree" ? "sswt" : origin === "local" ? "root" : "no_repo"] : [c.worktree_kind || c.kind];
    for (const t of c.targets || []) if (["sswt", "git_worktree"].includes(t.kind)) types.push(t.kind);
    return [...new Set(types)];
  };

  function reapable(c) {
    const ids = c.kind === "worktree" ? [c.worktree_id || c.id] : (c.targets || []).map(t => t.id);
    return SB.groups.on() ? ids.some(id => SB.groups.item(id)?.actions.includes("reap")) : (c.actions || []).includes("reap");
  }

  F.matches = function (c, label) {
    if (F.hosts.size && !F.hosts.has(c.host)) return false;
    if (F.xhosts.has(c.host)) return false;
    if (F.repos.size && !F.repos.has(c.project)) return false;
    if (F.xrepos.has(c.project)) return false;
    const types = F.types.size || F.xtypes.size ? F.typesOf(c) : [];
    if (F.types.size && !types.some(t => F.types.has(t))) return false;
    if (types.some(t => F.xtypes.has(t))) return false;
    // A card with no agent (a vacant worktree) or an unknown model has no family / model: "only claude" hides it.
    if (F.families.size && !F.families.has(c.agent_family || "")) return false;
    if (F.xfamilies.has(c.agent_family || "")) return false;
    if (F.models.size && !F.models.has(c.agent_model || "")) return false;
    if (F.xmodels.has(c.agent_model || "")) return false;
    if (F.focus !== F.nfocus && SB.needsYou(c) !== F.focus) return false;
    if (F.failed !== F.nfailed && !!c.turn_failed !== F.failed) return false;
    if (F.reap !== F.nreap && reapable(c) !== F.reap) return false;
    if (F.star !== F.nstar && SB.marks.on(c) !== F.star) return false;
    const q = F.q.trim().toLowerCase();
    return !q || haystack(c, label).includes(q);
  };

  // Columns with only the visible cards, plus each column's full count.
  F.view = function (columns) {
    return columns.map((col) => Object.assign({}, col, { total: col.cards.length, cards: col.cards.filter((c) => F.matches(c, c.column_label || col.label)) }));
  };

  function save() {
    const state = { q: F.q };
    for (const [kind, [inc, exc]] of Object.entries(SETS)) { state[kind] = [...F[inc]]; state["x" + kind] = [...F[exc]]; }
    for (const f of FLAGS) { state[f] = F[f]; state["n" + f] = F["n" + f]; }
    SB.prefs.set("filters", state);
    const p = new URLSearchParams(location.search);
    for (const k of KEYS) p.delete(k);
    if (F.q.trim()) p.set("q", F.q.trim());
    for (const kind of Object.keys(SETS)) for (const k of [kind, "x" + kind]) if (state[k].length) p.set(k, state[k].join(","));
    for (const f of FLAGS) for (const k of [f, "n" + f]) if (state[k]) p.set(k, "1");
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  }

  function apply(state) {
    F.q = String(state.q || "");
    for (const [kind, [inc, exc]] of Object.entries(SETS)) {
      const keep = (list) => new Set((list || []).filter((v) => kind !== "type" || TYPES[v]));
      F[inc] = keep(state[kind]);
      F[exc] = keep(state["x" + kind]);
      for (const v of F[inc]) F[exc].delete(v);
    }
    for (const f of FLAGS) {
      F[f] = !!state[f];
      F["n" + f] = !!state["n" + f] && !F[f];
    }
  }

  F.load = function () {
    const p = new URLSearchParams(location.search);
    const list = (k) => (p.get(k) || "").split(",").map((s) => s.trim()).filter(Boolean);
    if (KEYS.some((k) => p.has(k))) {
      const state = { q: p.get("q") };
      for (const kind of Object.keys(SETS)) { state[kind] = list(kind); state["x" + kind] = list("x" + kind); }
      for (const f of FLAGS) { state[f] = p.get(f) === "1"; state["n" + f] = p.get("n" + f) === "1"; }
      apply(state);
    } else {
      apply(SB.prefs.get("filters", KEY) || {});
    }
    document.getElementById("search").value = F.q;
    save(); // the URL's state becomes the remembered one; a stored state shows up in the URL
  };

  F.set = function (patch) {
    Object.assign(F, patch);
    save();
    SB.render();
  };

  // Drop host and repo filters that no longer have a chip (a repo whose last card was
  // reaped, a host removed), so nothing stays hidden behind a filter Jake can't see.
  F.prune = function () {
    const d = SB.data;
    if (!d) return;
    const hosts = new Set((d.hosts || []).map((x) => x.name));
    const repos = new Set((SB.base || SB.cards()).map((c) => c.project).filter(Boolean));
    let changed = false;
    for (const [kind, valid] of [["host", hosts], ["repo", repos]]) {
      for (const k of SETS[kind]) {
        const keep = [...F[k]].filter((n) => valid.has(n));
        if (keep.length !== F[k].size) { F[k] = new Set(keep); changed = true; }
      }
    }
    if (changed) save();
  };

  // n is the pill's number within its group; keys the group's keys, for drag-to-reorder (order.js).
  // A host that is offline (header.js SB.hostOffline) gets a struck-through, aria-disabled pill that does nothing when
  // clicked: nothing can be sent to it, and its cards are its last known ones. A filter already on it keeps its state
  // (shown by the border and the name) and still applies; Clear resets it, and the pill works again once the host is back.
  function chip(kind, key, label, n, keys) {
    const st = F.state(kind, key);
    const off = kind === "host" && hostOff(key);
    const set = st === "on" ? "included" : st === "not" ? "excluded" : null;
    const btn = h("button", { type: "button", class: "fchip" + (off ? " host-off" : ""), "aria-pressed": String(st !== "off"), "data-state": st, "aria-disabled": off ? "true" : null,
      "aria-label": off ? `${label}, offline${set ? ", " + set : ""}` : F.named(label, st), "data-k": kind + ":" + key,
      title: off ? SB.hostOfflineTitle(key) + (set ? `. Its filter stays ${set}: Clear resets it` : "") : F.hint(label, st) + ". Drag to reorder, or Alt+←/→",
      onclick: off ? null : () => F.cycle(kind, key) },
      h("span", { class: "fnum", "aria-hidden": "true" }, String(n)), label);
    SB.order.attach(btn, kind, key, keys);
    return btn;
  }

  // The chip row shows only the filters that are on (host, repo, type and agent chips that include or exclude,
  // plus the agent family and model chips and the search text, and every offline host: it replaces the old banner), behind a "Show all filters" toggle that unfolds every chip; "Hide inactive"
  // folds it back. F.open ("show all") is remembered per browser in localStorage. Before the first data
  // lands the row is built from what this browser saw last time, the saved prefs (the hosts and repos a
  // filter or the pill order names) and every type, so the header already has its height on first paint.
  F.open = SB.store.get("sswt-board-filters-open") === "1";
  const seen = (kind) => { try { return JSON.parse(SB.store.get("sswt-board-seen-" + kind) || "[]"); } catch { return []; } };
  const remember = (kind, keys) => { if (JSON.stringify(keys) !== JSON.stringify(seen(kind))) SB.store.set("sswt-board-seen-" + kind, JSON.stringify(keys)); };

  // Offline hosts are remembered like the other chips, so the first paint (before data) already has their pills and the header keeps its height.
  const hostOff = (name) => (SB.data ? SB.hostOffline(name) : seen("offline").includes(name));

  F.toggleAll = function () {
    F.open = !F.open;
    SB.store.set("sswt-board-filters-open", F.open ? "1" : "0");
    F.renderChips();
  };

  F.renderChips = function () {
    const d = SB.data;
    const known = (kind) => [...new Set([...seen(kind), ...SB.order.saved[kind], ...F[SETS[kind][0]], ...F[SETS[kind][1]]])];
    const hosts = d ? (d.hosts || []).map((x) => x.name) : known("host");
    const repos = d ? [...new Set((SB.base || SB.cards()).map((c) => c.project).filter(Boolean))].sort() : known("repo").sort();
    if (d) { remember("host", hosts); remember("repo", repos); remember("offline", hosts.filter(SB.hostOffline)); }
    const types = Object.keys(TYPES);
    // Agent chips come from the cards present (families in a fixed order, models grouped by family), plus any
    // that a filter still names, so a filter on a model nobody runs any more keeps its chip to clear it.
    const present = d ? (SB.base || SB.cards()) : [];
    const FAMILY_ORDER = ["claude", "codex", "other"];
    const famRank = (f) => { const i = FAMILY_ORDER.indexOf(f); return i < 0 ? FAMILY_ORDER.length : i; };
    const modelFamily = new Map();
    for (const c of present) if (c.agent_model && !modelFamily.has(c.agent_model)) modelFamily.set(c.agent_model, c.agent_family || "");
    const families = d ? [...new Set([...present.map((c) => c.agent_family).filter(Boolean), ...F.families, ...F.xfamilies])].sort((a, b) => famRank(a) - famRank(b) || a.localeCompare(b))
      : known("family");
    const modelKeys = d ? [...new Set([...modelFamily.keys(), ...F.models, ...F.xmodels])]
      .sort((a, b) => famRank(modelFamily.get(a)) - famRank(modelFamily.get(b)) || a.localeCompare(b)) : known("model");
    if (d) { remember("family", families); remember("model", modelKeys); }
    const all = F.open;
    // A pill keeps its real position number (and group order) when its inactive neighbours are folded away.
    const group = (kind, keys, label) => SB.order.sorted(kind, keys)
      .map((k, i) => (all || F.state(kind, k) !== "off" || (kind === "host" && hostOff(k)) ? chip(kind, k, label(k), i + 1, keys) : null)).filter(Boolean);
    const groups = [group("host", hosts, (k) => k), group("repo", repos, (k) => k), group("type", types, (k) => TYPES[k]),
      group("family", families, (k) => k), group("model", modelKeys, (k) => k)].filter((g) => g.length);
    const q = F.q.trim();
    const search = q ? h("button", { type: "button", class: "fchip fsearch", "aria-pressed": "true", "data-state": "on", "data-k": "fsearch",
      "aria-label": `Search "${q}", on. Click to clear`, title: "Clear the search", onclick: F.clearSearch },
      "Search: " + (q.length > 24 ? q.slice(0, 23) + "…" : q), h("span", { class: "fx", "aria-hidden": "true" }, " ✕")) : null;
    const kids = [h("button", { type: "button", class: "fchip ftoggle", "aria-expanded": String(all), "data-k": "ftoggle",
      title: all ? "Show only the filters that are on" : "Show every host, repo, type and agent chip", onclick: F.toggleAll },
      all ? "Hide inactive ▴" : "Show all filters ▾"), search, ...groups.flatMap((g, i) => i ? [h("span", { class: "fsep" }), ...g] : g)].filter(Boolean);
    if (SB.order.any()) kids.push(h("button", { type: "button", class: "fclear", title: "Back to the usual pill and card order", onclick: SB.order.reset }, "Reset order"));
    if (F.active()) kids.push(h("button", { type: "button", class: "fclear", onclick: F.clear }, "Clear"));
    // shown/total, right-aligned in this row (it was a header pill): distinct cards in view against all cards, counted before filters.
    if (d && F.active()) {
      const shown = new Set((SB.view || []).flatMap((col) => col.cards.map((x) => x.id))).size;
      kids.push(h("span", { class: "fcount", title: "Shown of all workspaces" }, `${shown}/${(SB.base || []).length}`, h("span", { class: "sr" }, " shown")));
    }
    const row = document.getElementById("fchips");
    // A chip that turned off vanishes in hide-inactive mode: hand its keyboard focus to the toggle, not <body>.
    const had = row.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    row.replaceChildren(...kids);
    if (had && had !== "ftoggle" && !row.querySelector(`[data-k="${CSS.escape(had)}"]`) && !row.contains(document.activeElement)) {
      row.querySelector('[data-k="ftoggle"]').focus({ preventScroll: true });
    }
  };

  F.clear = function () {
    document.getElementById("search").value = "";
    F.set({ q: "", hosts: new Set(), repos: new Set(), types: new Set(), xhosts: new Set(), xrepos: new Set(), xtypes: new Set(),
      families: new Set(), xfamilies: new Set(), models: new Set(), xmodels: new Set(),
      focus: false, reap: false, failed: false, star: false, nfocus: false, nreap: false, nfailed: false, nstar: false });
  };

  F.clearSearch = function () {
    document.getElementById("search").value = "";
    F.set({ q: "" });
  };

  document.addEventListener("DOMContentLoaded", () => {
    const input = document.getElementById("search");
    input.addEventListener("input", () => F.set({ q: input.value }));
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (input.value) F.clearSearch();
        else { input.blur(); if (SB.selected) SB.pane.close(); }
      } else if (e.key === "ArrowDown" || e.key === "Enter") {
        e.preventDefault();
        input.blur();
        const first = (SB.view || []).flatMap((c) => c.cards)[0];
        if (first) SB.select(first.id);
      }
    });
  });
})();
