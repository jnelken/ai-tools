// sswt board: page prefs kept on the server (state.py), not in the browser: the last-set
// filters and the pill order. serve.py inlines the saved values into the page (#prefs), so
// they apply before the first paint; a change is POSTed to api/prefs, debounced. The tailnet
// page has no token and keeps its changes for that tab only. A value still in localStorage
// from before is moved to the server once and removed from the browser.
(function () {
  "use strict";
  const SB = window.SB;
  const P = (SB.prefs = { values: {} });
  const timers = {};
  const sent = {};
  // Key order differs between the server (sorted) and the page; compare a sorted form so a
  // page load that changes nothing doesn't POST.
  const canon = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
    ? Object.fromEntries(Object.keys(x).sort().map((key) => [key, x[key]])) : x));

  try { P.values = JSON.parse(document.getElementById("prefs")?.textContent || "{}") || {}; } catch (e) { P.values = {}; }
  for (const [k, v] of Object.entries(P.values)) sent[k] = canon(v);

  // The saved value, or the one a browser kept under `legacy` before prefs moved to the server.
  P.get = function (name, legacy) {
    if (!legacy || !SB.token) return P.values[name];  // the tailnet page can't move anything
    let old;
    try { old = JSON.parse(SB.store.get(legacy) || "null"); } catch (e) { old = null; }
    try { localStorage.removeItem(legacy); } catch (e) { /* private mode */ }
    if (P.values[name] === undefined && old && typeof old === "object") P.set(name, old);
    return P.values[name];
  };

  P.set = function (name, value) {
    P.values[name] = value;
    if (!SB.token) return;
    clearTimeout(timers[name]);
    timers[name] = setTimeout(() => post(name), 300);
  };

  async function post(name) {
    const body = canon(P.values[name]);
    if (sent[name] === body) return;
    try {
      const r = await fetch("api/prefs", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token, name, value: P.values[name] }) });
      if (r.ok) sent[name] = body;
      else console.warn("sswt board: prefs not saved", name, (await r.json()).error);
    } catch (e) { console.warn("sswt board: prefs not saved", name, e.message); }
  }
})();
