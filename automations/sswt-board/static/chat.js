// sswt board: the Chat tab (/chat). The same page as the board, with the board area replaced by a
// rail of every session (Up next, Later, Everything else) and a small chat that ranks them. The
// detail pane is the board's own: the chat only chooses which card it shows (SB.selected), and
// nothing here types into a session. The server (chat.py) owns the queue; this file draws it and
// reports what Jake does. It ignores the board's search, filters and settings. All text goes in
// through SB.h / SB.markdown, never innerHTML, and links in model or card text are not live.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const C = (SB.chat = { on: !!SB.chatPage });
  if (!C.on) return;

  const POLL_MS = 15000, BUSY_MS = 1000, AUTO_EVERY_MS = 30000;
  Object.assign(C, { data: null, seq: -1, want: null, mine: false, peek: false, error: null, deferred: null });
  let root, el, seen = "", timer = 0, autoAt = 0, started = false, shown = "", nudged = null;
  const narrow = () => window.matchMedia("(max-width: 719px)").matches;
  const session = () => (C.data && C.data.session) || null;
  const nameOf = (id) => (SB.card(id) || {}).name || "a closed session";

  // Is the pane holding something Jake hasn't sent? Then only his own action swaps its card.
  function composing() {
    const id = SB.selected;
    if (!id || !SB.card(id)) return false;
    const picks = Object.values((SB.picks[id] || {}).sel || {}).some((l) => l && l.length);
    const at = document.activeElement;
    return !!(SB.pane.busy || SB.pane.confirm || (SB.pane.drafts[id] || "").trim() || picks
      || (at && at.id === "reply-text"));
  }

  // Move the pane to the server's surfaced card, once the board has it.
  function follow() {
    const target = C.want;
    C.deferred = null;
    if (target === SB.selected) { C.mine = false; return; }
    if (!C.data && !C.mine) return;  // no state from the server, and Jake hasn't opened anything
    if (!target) {
      if (C.mine || !composing()) SB.selected = null;
    } else if (SB.card(target)) {
      if (C.mine || !composing()) { SB.selected = target; SB.placement = ""; C.mine = false; }
      else C.deferred = target;
    }
  }

  // Apply a state from the server. `mine`: it answers something Jake just did.
  function take(data, mine) {
    if (data.seq < C.seq) return;  // an older response that arrived late
    C.seq = data.seq;
    C.data = data;
    C.error = null;
    C.want = data.session ? data.session.surfaced : null;
    if (mine) C.mine = true;
    const sig = JSON.stringify(data);
    if (sig !== seen || C.mine) { seen = sig; redraw(); }
  }

  function redraw() {
    if (SB.data) SB.render();
  }

  function fail(text) {
    C.error = text;
    redraw();
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => (document.hidden ? schedule() : C.poll()), C.data && C.data.busy ? BUSY_MS : POLL_MS);
  }

  C.poll = async function () {
    clearTimeout(timer);
    try {
      const r = await fetch("api/chat", { headers: { "X-Board-Token": SB.token }, cache: "no-store" });
      const d = await r.json();
      if (r.status === 403 && SB.token && SB.reloadForToken()) return;  // the server restarted
      if (!r.ok) throw new Error(d.error || r.status);
      take(d, false);
      // Start once on an empty tab; re-rank when the server asks and Jake isn't in the middle of something.
      if (!started && !d.session && !d.busy && SB.data) { started = true; C.send({ kind: "start" }); }
      else if (d.wants_rank && !d.busy && !composing() && !(el && el.input.value) && Date.now() - autoAt > AUTO_EVERY_MS) {
        autoAt = Date.now();
        C.send({ kind: "rerank", auto: true }, true);
      }
    } catch (e) {
      fail(e.message);
    }
    schedule();
  };

  // POST one thing Jake did (or, `quiet`, an automatic re-rank) and apply the answer.
  C.send = async function (body, quiet) {
    try {
      const r = await fetch("api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign({ token: SB.token }, body)) });
      const d = await r.json().catch(() => ({ error: "HTTP " + r.status }));
      if (r.status === 403 && /bad token/.test(d.error || "") && SB.reloadForToken()) return false;
      if (!r.ok) throw new Error(d.error || r.status);
      take(d, !quiet);
      schedule();
      return true;
    } catch (e) {
      if (!quiet) fail(e.message);
      return false;
    }
  };

  function show(id) {
    C.peek = false;
    C.want = id;
    C.mine = true;
  }

  // Jake opened a card himself: from the rail, a chip or the "Open" button.
  C.open = function (id) {
    show(id);
    SB.render();
    C.send({ kind: "event", type: "jumped", id });
  };

  C.answered = function (id) {
    C.peek = false;
    C.mine = true;
    return C.send({ kind: "event", type: "answered", id });
  };

  C.skip = (id) => {
    if (!C.data) { show(null); return SB.render(); }  // no queue to skip in: × just closes
    C.peek = false;
    C.mine = true;
    return C.send({ kind: "event", type: "skipped", id });
  };
  C.later = (id) => { C.peek = false; C.mine = true; return C.send({ kind: "event", type: "later", id }); };
  C.pick = (choose, over) => { C.peek = false; return C.send({ kind: "pick", choose, over }); };

  // On a narrow screen the pane covers the chat: keep the chat up while the model answers.
  function ask(body) {
    if (narrow()) C.peek = true;
    return C.send(body);
  }

  async function say() {
    const text = el.input.value;
    if (!text.trim() || el.sending) return;
    if (C.data && C.data.busy) return fail("Still thinking: send it again in a moment.");
    el.sending = true;
    const ok = await ask({ kind: "say", text });
    el.sending = false;
    if (ok && el.input.value === text) el.input.value = "";
  }

  C.paneShown = () => !C.peek;

  // Skip, Later and (narrow) back-to-chat, in the pane's header.
  C.paneButtons = function (c) {
    return [
      h("button", { type: "button", class: "btn to-chat", "data-k": "chat-back", onclick: () => { C.peek = true; SB.render(); } }, "‹ Chat"),
      ...(!C.data || SB.data.readOnly ? [] : [h("button", { type: "button", class: "btn", "data-k": "chat-skip", title: "Not now: move it to the end of the queue", onclick: () => C.skip(c.id) }, "Skip"),
      h("button", { type: "button", class: "btn", "data-k": "chat-later", title: "Put it off until it asks something new", onclick: () => C.later(c.id) }, "Later")]),
    ];
  };

  // ── drawing ──────────────────────────────────────────────────────────────

  function build() {
    el = {};
    el.up = h("ol", { class: "rail-list" });
    el.later = h("ul", { class: "rail-list" });
    el.rest = h("ul", { class: "rail-list" });
    el.upBox = h("section", { class: "rail-up" }, h("h2", null, "Up next"), el.up);
    el.laterBox = h("section", { class: "rail-later" }, h("h2", null, "Later"), el.later);
    el.restBox = h("section", { class: "rail-rest" }, h("h2", null, "Everything else"), el.rest);
    el.focus = h("span", { class: "chip b chat-focus" });
    el.engine = h("span", { class: "chip chat-engine" });
    el.dry = h("span", { class: "chip a chat-dry" }, "dry run");
    el.fresh = h("button", { type: "button", class: "btn chat-new", "data-k": "chat-new", title: "Clear the conversation and rank again",
      onclick: () => ask({ kind: "start" }) }, "New session");
    el.rerank = h("button", { type: "button", class: "btn chat-rerank", "data-k": "chat-rerank", onclick: () => ask({ kind: "rerank" }) }, "Re-rank");
    el.memoryCount = h("span", { class: "snip" });
    el.memoryList = h("ul", { class: "memory-list" });
    el.memory = h("details", { class: "sec memory" }, h("summary", null, h("span", { class: "st" }, "Memory"), el.memoryCount), el.memoryList);
    el.messages = h("div", { class: "messages", role: "log", "aria-live": "polite", "aria-label": "Chat", tabindex: "0" });
    el.question = h("div", { class: "pair" });
    el.note = h("div", { class: "chat-note" });
    // Built once and never replaced: what Jake is typing, and his focus, survive every update.
    el.input = h("textarea", { id: "chat-input", class: "reply-input", rows: "2", maxlength: "2000",
      placeholder: "Tell it what matters, e.g. woodrow first today", "aria-label": "Message the queue picker" });
    el.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); say(); }
      else if (e.key === "Escape") el.input.blur();
    });
    el.button = h("button", { type: "button", class: "btn primary chat-send", onclick: say }, "Send");
    root = h("div", { class: "chatroot" },
      h("nav", { class: "rail", "aria-label": "Sessions" }, el.upBox, el.laterBox, el.restBox),
      h("section", { class: "convo" },
        h("header", { class: "chat-head" }, el.focus, el.engine, el.dry, h("span", { class: "spacer" }), el.fresh, el.rerank),
        el.memory, el.messages, el.question, el.note,
        h("div", { class: "composer" }, el.input, el.button)));
  }

  function item(c, n, q) {
    const [status, cls] = SB.statusOf(c);
    const skipped = q && q.skipped;
    return h("li", null, h("button", {
      type: "button", class: "rail-item" + (SB.selected === c.id ? " selected" : "") + (SB.submitted[c.id] ? " submitted" : "") + (skipped ? " skipped" : ""),
      "data-id": c.id, "data-k": "rail:" + c.id, "aria-current": SB.selected === c.id ? "true" : null,
      title: [q && q.why, c.name].filter(Boolean).join(" · "), onclick: () => C.open(c.id),
    },
      n ? h("span", { class: "rail-n" }, String(n)) : null,
      h("span", { class: "rail-body" },
        h("span", { class: "rail-name" }, (SB.marks.on(c) ? "★ " : "") + c.name),
        h("span", { class: "rail-meta" }, [c.project, c.host, SB.cardOffline(c) ? "offline" : status, SB.snooze.on(c) ? "💤" : null, skipped ? "skipped" : null]
          .filter(Boolean).join(" · ")),
        q && q.why ? h("span", { class: "rail-why" }, q.why) : null),
      h("span", { class: "status " + cls }, h("span", { class: "dot" }), h("span", { class: "sr" }, status))));
  }

  function drawRail() {
    const s = session();
    const queue = (s ? s.queue : []).filter((q) => SB.card(q.id));
    const later = (s ? s.later : []).map((id) => SB.card(id)).filter(Boolean);
    const taken = new Set([...queue.map((q) => q.id), ...later.map((c) => c.id)]);
    const rest = SB.priority.order(SB.cards().filter((c) => c.kind === "session" && !taken.has(c.id)));
    el.up.replaceChildren(...(queue.length ? queue.map((q, i) => item(SB.card(q.id), i + 1, q))
      : [h("li", { class: "note" }, C.data ? "Nothing is waiting on you." : "Queue not loaded.")]));
    el.later.replaceChildren(...later.map((c) => item(c)));
    el.laterBox.hidden = !later.length;
    el.rest.replaceChildren(...rest.map((c) => item(c)));
    el.restBox.hidden = !rest.length;
  }

  function message(m) {
    return h("div", { class: "msg " + m.role }, m.role === "agent" ? h("div", { class: "md" }, SB.markdown(m.text, false)) : m.text);
  }

  function drawChat() {
    const s = session(), busy = !!(C.data && C.data.busy), ro = !!SB.data.readOnly;
    el.focus.textContent = s && s.focus ? "Focus: " + s.focus : "";
    el.focus.hidden = !(s && s.focus);
    el.engine.textContent = C.data ? C.data.engine.label : "";
    el.engine.hidden = !C.data;
    el.dry.hidden = !SB.data.dryRun;
    el.fresh.disabled = el.rerank.disabled = ro || busy;
    el.button.disabled = ro || busy;
    el.input.readOnly = ro;

    const msgs = s ? s.messages : [];
    const sig = JSON.stringify([msgs, busy, ro, !!s, !!C.data, !!C.error]);
    if (sig !== shown) {
      shown = sig;
      const rows = msgs.map(message);
      if (busy) rows.push(h("div", { class: "msg thinking" }, "Thinking…"));
      if (!rows.length) rows.push(h("div", { class: "empty" }, ro ? "Chat runs only on the board on the Mac that serves it."
        : C.data || !C.error ? "Starting…" : "Couldn't load the chat. Trying again."));
      el.messages.replaceChildren(...rows);
      el.messages.scrollTop = el.messages.scrollHeight;
    }

    const q = s && s.ask, a = q && SB.card(q.a), b = q && SB.card(q.b);
    const why = (id) => (s.queue.find((x) => x.id === id) || {}).why;
    const choice = (c, other) => h("button", { type: "button", class: "btn pick", "data-k": "pick:" + c.id, "data-id": c.id,
      disabled: ro, onclick: () => C.pick(c.id, other.id) },
      h("span", { class: "rail-name" }, c.name), h("span", { class: "rail-meta" }, [c.project, why(c.id)].filter(Boolean).join(" · ")));
    el.question.hidden = !(a && b);
    el.question.replaceChildren(...(a && b ? [h("div", { class: "pair-q" }, SB.inline(q.prompt, false)), h("div", { class: "pair-picks" }, choice(a, b), choice(b, a))] : []));

    // "Open …": the pane is hidden (narrow) or holds something unsent, so the next card waits for a tap.
    const next = C.deferred || (C.peek && SB.selected);
    el.note.replaceChildren(...[
      C.error ? h("div", { class: "note red" }, SB.reloadLinks(C.error)) : null,
      next && SB.card(next) ? h("button", { type: "button", class: "btn chat-open", "data-k": "chat-open",
        onclick: () => (C.deferred ? C.open(next) : (C.peek = false, SB.render())) }, (C.deferred ? "Up next: " : "Open ") + nameOf(next) + " ›") : null,
    ].filter(Boolean));

    const memory = (C.data && C.data.memory) || [];
    el.memoryCount.textContent = memory.length ? memory.length + " remembered" : "nothing yet";
    el.memoryList.replaceChildren(...memory.map((m, i) => h("li", null,
      h("span", { class: "memory-date" }, m.date), h("span", { class: "memory-text" }, m.text),
      h("button", { type: "button", class: "close", "data-k": "forget:" + i, disabled: ro, "aria-label": "Forget: " + m.text,
        onclick: () => C.send({ kind: "forget", index: i, text: m.text }) }, "×"))));
  }

  // Called from renderBoard (board.js) in place of the lanes, before the pane renders.
  C.render = function (board) {
    if (!root) build();
    board.className = "board chatroom";
    if (board.firstChild !== root) board.replaceChildren(root);
    follow();
    document.body.classList.toggle("chat-peek", C.peek);
    drawRail();
    drawChat();
    // A card snoozed from the pane leaves the queue: ask the server to move on.
    const c = SB.card(C.want);
    if (c && SB.snooze.on(c) && session() && session().by === "queue" && nudged !== c.id) {
      nudged = c.id;
      setTimeout(() => { C.mine = true; C.poll(); }, 600);
    }
  };

  document.addEventListener("DOMContentLoaded", () => {
    document.body.classList.add("chat");
    document.title = "Chat · sswt board";
    document.querySelectorAll(".board-tabs a").forEach((a) => {
      if (a.getAttribute("href") === "chat") a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    C.poll();
    // The first state can land before the first board: start as soon as both are in.
    const first = setInterval(() => { if (SB.data && SB.data.readOnly) clearInterval(first); else if (SB.data && C.data) { clearInterval(first); if (!C.data.session && !started) C.poll(); redraw(); } }, 250);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) C.poll(); });
  });
})();
