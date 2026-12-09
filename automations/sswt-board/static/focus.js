// sswt board: a card's Focus button. It focuses Paradev without opening the detail pane, and
// shows what happened on the button itself for 3s: Focusing…, Focused ✓ (Dry run in dry-run
// mode) or Failed (the error is its tooltip). The state outlives board re-renders.
(function () {
  "use strict";
  const SB = window.SB;
  const F = (SB.focusBtn = { states: {}, timers: {} });
  const HOLD_MS = 3000;
  const LABEL = { busy: "Focusing…", ok: "Focused ✓", dry: "Dry run", err: "Failed" };

  F.apply = function (btn, id) {
    const s = F.states[id];
    btn.textContent = s ? LABEL[s.kind] : SB.ACTION_LABEL.focus;
    btn.classList.toggle("done", !!s && (s.kind === "ok" || s.kind === "dry"));
    btn.classList.toggle("failed", !!s && s.kind === "err");
    btn.setAttribute("aria-live", "polite");
    btn.title = s && s.error ? s.error : "";
    btn.disabled = !!SB.data.readOnly || (!!s && s.kind === "busy");
  };

  function paint(id) {
    document.querySelectorAll(`button[data-act="focus"][data-card="${CSS.escape(id)}"]`).forEach((b) => F.apply(b, id));
  }

  function set(id, state) {
    F.states[id] = state;
    clearTimeout(F.timers[id]);
    if (state.kind !== "busy") F.timers[id] = setTimeout(() => { delete F.states[id]; paint(id); }, HOLD_MS);
    paint(id);
  }

  F.click = async function (id) {
    if (F.states[id] && F.states[id].kind === "busy") return;
    set(id, { kind: "busy" });
    try {
      const r = await fetch("api/action", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: SB.token, workspaceId: id, action: "focus" }) });
      const res = await r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
      set(id, res.ok ? { kind: res.dryRun ? "dry" : "ok" } : { kind: "err", error: res.error || "failed" });
    } catch (e) {
      set(id, { kind: "err", error: e.message });
    }
    setTimeout(SB.refresh, 1500);
  };
})();
