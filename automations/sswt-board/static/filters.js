// sswt board: search and filter chips. Search is a case-insensitive substring match over a
// card's name, branch, ticket, PR number and title, repo, host, column and pending question;
// host and repo chips are multi-select. The header counts are toggles too: "N need you"
// keeps only cards that need Jake, "N reapable" only cards offering Reap, "N failed turns" only a failed last turn. All combine with
// AND. State lives in the URL (?q=&host=&repo=&focus=1&reap=1&failed=1, which wins on load) and in
// localStorage.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const KEY = "sswt-board-filters";
  const KEYS = ["q", "host", "repo", "type", "focus", "reap", "failed"];
  const F = (SB.filters = { q: "", hosts: new Set(), repos: new Set(), types: new Set(), focus: false, reap: false, failed: false });

  F.active = function () {
    return !!(F.q.trim() || F.hosts.size || F.repos.size || F.types.size || F.focus || F.reap || F.failed);
  };

  function haystack(c, label) {
    const pr = c.pr || {};
    const qs = ((c.decisions && c.decisions.questions) || []).map((q) => q.text);
    return [c.name, c.branch, c.ticket, pr.number ? `#${pr.number}` : "", pr.title, c.repo, c.project, c.host,
      c.session_name, c.workspace?.name, ...(c.targets || []).map(t => [t.repo, t.branch, t.pr?.number].join(" ")), label, c.ask_user, ...qs].filter(Boolean).join("\n").toLowerCase();
  }

  const TYPES = { sswt: "sswt", git_worktree: "git worktree", root: "root", no_repo: "no-repo" };
  F.typesOf = c => {
    const origin = c.workspace?.type;
    const types = c.kind === "session" ? [origin === "worktree" ? "sswt" : origin === "local" ? "root" : "no_repo"] : [c.worktree_kind || c.kind];
    for (const t of c.targets || []) if (["sswt", "git_worktree"].includes(t.kind)) types.push(t.kind);
    return [...new Set(types)];
  };

  F.matches = function (c, label) {
    if (F.hosts.size && !F.hosts.has(c.host)) return false;
    if (F.repos.size && !F.repos.has(c.project)) return false;
    if (F.types.size && !F.typesOf(c).some(t => F.types.has(t))) return false;
    if (F.focus && !(c.needs_jake || []).length) return false;
    if (F.failed && !c.turn_failed) return false;
    if (F.reap) {
      const ids = c.kind === "worktree" ? [c.worktree_id || c.id] : (c.targets || []).map(t => t.id);
      if (SB.groups.on() ? !ids.some(id => SB.groups.item(id)?.actions.includes("reap")) : !(c.actions || []).includes("reap")) return false;
    }
    const q = F.q.trim().toLowerCase();
    return !q || haystack(c, label).includes(q);
  };

  // Columns with only the visible cards, plus each column's full count.
  F.view = function (columns) {
    return columns.map((col) => Object.assign({}, col, { total: col.cards.length, cards: col.cards.filter((c) => F.matches(c, c.column_label || col.label)) }));
  };

  function save() {
    const state = { q: F.q, host: [...F.hosts], repo: [...F.repos], type: [...F.types], focus: F.focus, reap: F.reap, failed: F.failed };
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* private mode */ }
    const p = new URLSearchParams(location.search);
    for (const k of KEYS) p.delete(k);
    if (F.q.trim()) p.set("q", F.q.trim());
    if (F.hosts.size) p.set("host", [...F.hosts].join(","));
    if (F.repos.size) p.set("repo", [...F.repos].join(","));
    if (F.types.size) p.set("type", [...F.types].join(","));
    if (F.focus) p.set("focus", "1");
    if (F.reap) p.set("reap", "1");
    if (F.failed) p.set("failed", "1");
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  }

  function apply(state) {
    F.q = String(state.q || "");
    F.hosts = new Set(state.host || []);
    F.repos = new Set(state.repo || []);
    F.types = new Set((state.type || []).filter(t => TYPES[t]));
    F.focus = !!state.focus;
    F.reap = !!state.reap;
    F.failed = !!state.failed;
  }

  F.load = function () {
    const p = new URLSearchParams(location.search);
    const list = (k) => (p.get(k) || "").split(",").map((s) => s.trim()).filter(Boolean);
    if (KEYS.some((k) => p.has(k))) {
      apply({ q: p.get("q"), host: list("host"), repo: list("repo"), type: list("type"), focus: p.get("focus") === "1", reap: p.get("reap") === "1", failed: p.get("failed") === "1" });
    } else {
      try { apply(JSON.parse(localStorage.getItem(KEY) || "{}") || {}); } catch (e) { apply({}); }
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
    const keepH = [...F.hosts].filter((n) => hosts.has(n));
    const keepR = [...F.repos].filter((n) => repos.has(n));
    if (keepH.length === F.hosts.size && keepR.length === F.repos.size) return;
    F.hosts = new Set(keepH);
    F.repos = new Set(keepR);
    save();
  };

  function toggle(set, value) {
    const next = new Set(set);
    if (next.has(value)) next.delete(value); else next.add(value);
    return next;
  }

  function chip(label, on, onclick, title) {
    return h("button", { type: "button", class: "fchip", "aria-pressed": String(on), title, onclick }, label);
  }

  F.renderChips = function () {
    const d = SB.data;
    if (!d) return;
    const hosts = (d.hosts || []).map((x) => x.name);
    const repos = [...new Set((SB.base || SB.cards()).map((c) => c.project).filter(Boolean))].sort();
    const kids = [
      ...hosts.map((n) => chip(n, F.hosts.has(n), () => F.set({ hosts: toggle(F.hosts, n) }))),
      h("span", { class: "fsep" }),
      ...repos.map((n) => chip(n, F.repos.has(n), () => F.set({ repos: toggle(F.repos, n) }))),
      h("span", { class: "fsep" }), h("span", { class: "note" }, "Type"),
      ...Object.entries(TYPES).map(([key, label]) => chip(label, F.types.has(key), () => F.set({ types: toggle(F.types, key) }))),
    ];
    if (F.active()) kids.push(h("button", { type: "button", class: "fclear", onclick: F.clear }, "Clear"));
    document.getElementById("fchips").replaceChildren(...kids);
  };

  F.clear = function () {
    document.getElementById("search").value = "";
    F.set({ q: "", hosts: new Set(), repos: new Set(), types: new Set(), focus: false, reap: false, failed: false });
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
