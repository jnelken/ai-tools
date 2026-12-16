// sswt board: a card's Focus button. It focuses Paradev without opening the detail pane, and
// shows what happened on the button itself for 3s (an icon: … ✓ !, with Focusing…, Focused ✓,
// Dry run or Failed as its accessible text). A failure also leaves a red note on the card with the error's first line
// (the rest folded under it) until it is dismissed or an action on that card next succeeds.
// The state outlives board re-renders.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const F = (SB.focusBtn = { states: {}, timers: {}, failed: {} });
  const HOLD_MS = 3000;
  const LABEL = { busy: "Focusing…", ok: "Focused ✓", dry: "Dry run", err: "Failed" };
  const ICON = { idle: "\u25ce", busy: "\u2026", ok: "\u2713", dry: "\u2713", err: "!" };  // the card's button is icon-only; the label stays for screen readers

  F.apply = function (btn, id) {
    const s = F.states[id];
    btn.replaceChildren(h("span", { class: "ico", "aria-hidden": "true" }, ICON[s ? s.kind : "idle"]), h("span", { class: "sr" }, s ? LABEL[s.kind] : SB.ACTION_LABEL.focus));
    btn.classList.toggle("done", !!s && (s.kind === "ok" || s.kind === "dry"));
    btn.classList.toggle("failed", !!s && s.kind === "err");
    btn.setAttribute("aria-live", "polite");
    btn.title = s && s.error ? s.error : s ? LABEL[s.kind] : SB.ACTION_LABEL.focus;
    const card = SB.card(id);  // no Focus on an offline host: its Paradev can't be reached
    btn.disabled = !!SB.data.readOnly || SB.cardOffline(card, "focus") || (!!s && s.kind === "busy");
    if (SB.cardOffline(card, "focus")) btn.title = `${SB.ACTION_LABEL.focus}: ${card.host} is offline`;
  };

  // The card's note for a failed Focus, or null.
  F.note = function (id) {
    const err = F.failed[id];
    if (!err) return null;
    const [first, ...rest] = err.split("\n");
    const stop = (e) => e.stopPropagation();
    return h("div", { class: "focus-err", onclick: stop },
      h("div", { class: "note red" }, "Focus failed: ", SB.reloadLinks(first), " ",
        h("button", { type: "button", class: "fclear", "data-k": "focus-dismiss:" + id, onclick: () => F.clear(id) }, "Dismiss")),
      rest.join("\n").trim() ? h("details", { class: "debug", open: true }, h("summary", null, "Details"), h("pre", { class: "result err" }, err)) : null);
  };

  // Forget a card's Focus failure (dismissed, or a later action on it succeeded).
  F.clear = function (id) {
    if (!F.failed[id]) return;
    delete F.failed[id];
    SB.render();
  };

  function paint(id) {
    document.querySelectorAll(`button[data-act="focus"][data-card="${CSS.escape(id)}"]`).forEach((b) => F.apply(b, id));
  }

  function set(id, state) {
    F.states[id] = state;
    clearTimeout(F.timers[id]);
    if (state.kind !== "busy") F.timers[id] = setTimeout(() => { delete F.states[id]; paint(id); }, HOLD_MS);
    paint(id);
    if (state.kind === "err") { F.failed[id] = state.error; SB.render(); } else if (state.kind !== "busy") F.clear(id);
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
