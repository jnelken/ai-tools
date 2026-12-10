// sswt board: page prefs kept on the server (state.py), not in the browser: the last-set
// filters, the pill order, and the display prefs (theme, layout, Rows sort, the ⋯ toggles).
// serve.py inlines the saved values into the page (#prefs), so they apply before the first
// paint; a change is POSTed to api/prefs, debounced. The tailnet page has no token and keeps its
// changes for that tab only. A value still in localStorage from before is moved to the server
// once and removed from the browser. A change refused for a stale token survives the reload.
(function () {
  "use strict";
  const SB = window.SB;
  const P = (SB.prefs = { values: {} });
  const timers = {};
  const sent = {};
  const patch = {};
  // Key order differs between the server (sorted) and the page; compare a sorted form so a
  // page load that changes nothing doesn't POST.
  const canon = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
    ? Object.fromEntries(Object.keys(x).sort().map((key) => [key, x[key]])) : x));
  const forget = (k) => { try { localStorage.removeItem(k); } catch (e) { /* private mode */ } };

  try { P.values = JSON.parse(document.getElementById("prefs")?.textContent || "{}") || {}; } catch (e) { P.values = {}; }
  for (const [k, v] of Object.entries(P.values)) sent[k] = canon(v);

  // The saved value, or the one a browser kept under `legacy` before prefs moved to the server.
  P.get = function (name, legacy) {
    if (!legacy || !SB.token) return P.values[name];  // the tailnet page can't move anything
    let old;
    try { old = JSON.parse(SB.store.get(legacy) || "null"); } catch (e) { old = null; }
    forget(legacy);
    if (P.values[name] === undefined && old && typeof old === "object") P.set(name, old);
    return P.values[name];
  };

  P.set = function (name, value) {
    P.values[name] = value;
    if (!SB.token) return;
    clearTimeout(timers[name]);
    timers[name] = setTimeout(() => post(name, P.values[name]), 300);
  };

  // Display prefs: one object on the server, each key POSTed on its own and merged there, so the
  // narrow Superset sidebar and a wide window don't overwrite each other's keys. Layout is kept
  // per width class.
  P.layoutKey = () => "layout_" + ((window.innerWidth || 1000) < 900 ? "narrow" : "wide");
  P.display = (key) => (P.values.display || {})[key];
  P.setDisplay = function (key, value) {
    if (P.display(key) === value) return;
    P.values.display = Object.assign({}, P.values.display, { [key]: value });
    if (!SB.token) return;
    patch[key] = value;
    clearTimeout(timers.display);
    timers.display = setTimeout(() => { const v = Object.assign({}, patch); for (const k in v) delete patch[k]; post("display", v); }, 300);
  };

  // Once, from a browser that kept the display prefs in localStorage.
  const LEGACY = { theme: ["auto", "light", "dark"], sort: ["stage", "priority"], layout: ["rows", "columns"],
    agentwt: null, vacant: null, group: null };
  if (SB.token) {
    for (const [k, allowed] of Object.entries(LEGACY)) {
      const v = SB.store.get("sswt-board-" + k);
      forget("sswt-board-" + k);
      const key = k === "layout" ? P.layoutKey() : k;
      if (v === null || P.display(key) !== undefined) continue;
      if (allowed ? allowed.includes(v) : v === "1" || v === "0") P.setDisplay(key, allowed ? v : v === "1");
    }
  }

  async function post(name, value) {
    const body = canon(value);
    if (name !== "display" && sent[name] === body) return;
    try {
      const r = await fetch("api/prefs", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token, name, value }) });
      const d = r.ok ? null : await r.json();
      if (r.ok) sent[name] = body;
      else if (!(P.stale(r, d) && P.keep("api/prefs", { name, value }))) console.warn("sswt board: prefs not saved", name, d.error);
    } catch (e) { console.warn("sswt board: prefs not saved", name, e.message); }
  }

  // A change refused for a stale token (the server restarted since this page loaded) is kept in
  // sessionStorage, the page reloads once for the new token (board.js), and the change is sent
  // again. A second refusal within a minute shows the error instead of reloading.
  const PENDING = "sswt-board-pending";
  const pending = () => { try { return JSON.parse(sessionStorage.getItem(PENDING) || "[]"); } catch (e) { return []; } };
  const keepAll = (list) => { try { sessionStorage.setItem(PENDING, JSON.stringify(list)); } catch (e) { /* private mode */ } };
  P.stale = (r, d) => r.status === 403 && /bad token/.test((d && d.error) || "");
  P.keep = function (path, body) {
    const before = pending();
    // Prefs still waiting on their debounce would be lost to the reload: keep them too.
    const unsent = Object.keys(timers).filter((name) => name === "display" ? Object.keys(patch).length
      : canon(P.values[name]) !== sent[name] && !(path === "api/prefs" && body.name === name))
      .map((name) => ({ path: "api/prefs", body: { name, value: name === "display" ? Object.assign({}, patch) : P.values[name] } }));
    keepAll(before.concat({ path, body }, unsent));
    if (SB.reloadForToken()) return true;
    keepAll(before);
    return false;
  };

  // After the reload: apply kept prefs before the first paint, and re-send everything once.
  if (SB.token) {
    const list = pending();
    keepAll([]);
    for (const { path, body } of list) {
      if (path !== "api/prefs") continue;
      P.values[body.name] = body.name === "display" ? Object.assign({}, P.values.display, body.value) : body.value;
    }
    Promise.all(list.map(({ path, body }) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({}, body, { token: SB.token })) }).catch(() => null)))
      .then(() => { if (list.length && SB.data) SB.refresh(); });
  }
})();
