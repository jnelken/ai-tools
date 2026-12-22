// sswt board: the detail pane for the selected card — the reply's sections (Decisions with letter
// picks, go / Send), the Reply box, the card's facts and its actions (Reap and Release confirm first).
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const P = (SB.pane = { confirm: null, result: null, busy: false, drafts: {}, answered: {}, debugOpen: false });

  // Unsent work survives a reload: reply drafts and letter picks are kept in this browser's
  // localStorage (a draft belongs to the tab it was typed in, so it is not a server pref), each with the
  // time it last changed, and dropped after a week. A pick only applies while its Decisions block is
  // the same one (picks() checks the hash).
  const DRAFT_KEY = "sswt-board-drafts", KEEP_MS = 7 * 864e5;
  P.stamps = { drafts: {}, picks: {} };
  let saved = "";

  function restore() {
    let o = null;
    try { o = JSON.parse(SB.store.get(DRAFT_KEY) || "null"); } catch (e) { o = null; }
    const now = Date.now(), fresh = (v) => v && typeof v === "object" && now - (v.at || 0) < KEEP_MS;
    for (const [id, d] of Object.entries((o && o.drafts) || {})) {
      if (fresh(d) && typeof d.text === "string" && d.text) { P.drafts[id] = d.text; P.stamps.drafts[id] = { v: d.text, at: d.at }; }
    }
    for (const [id, p] of Object.entries((o && o.picks) || {})) {
      if (fresh(p) && p.hash && p.sel && typeof p.sel === "object") { SB.picks[id] = { hash: p.hash, sel: p.sel }; P.stamps.picks[id] = { v: JSON.stringify(SB.picks[id]), at: p.at }; }
    }
  }

  restore();

  P.persist = function () {
    const now = Date.now(), out = { drafts: {}, picks: {} };
    const stamp = (kind, id, value) => {
      const prev = P.stamps[kind][id];
      return prev && prev.v === value ? prev : { v: value, at: now };
    };
    const stamps = { drafts: {}, picks: {} };
    for (const [id, text] of Object.entries(P.drafts)) {
      if (!text) continue;
      const st = stamp("drafts", id, text);
      stamps.drafts[id] = st;
      out.drafts[id] = { text, at: st.at };
    }
    for (const [id, p] of Object.entries(SB.picks)) {
      if (!p || !Object.values(p.sel || {}).some((l) => l && l.length)) continue;
      const v = JSON.stringify(p);
      const st = stamp("picks", id, v);
      stamps.picks[id] = st;
      out.picks[id] = { hash: p.hash, sel: p.sel, at: st.at };
    }
    P.stamps = stamps;
    const json = JSON.stringify(out);
    if (json !== saved) { saved = json; SB.store.set(DRAFT_KEY, json); }
  };

  // A decision (or Next's go) that was sent stays answered for as long as the card still shows the
  // same block; a new reply from the session changes the hash and it clears itself.
  function answeredOf(c) {
    const a = P.answered[c.id];
    const hash = c.decisions ? c.decisions.hash : c.tail && c.tail.hash;
    return a && hash && a.hash === hash ? a : null;
  }

  // Why this card's reply UI is off, or null: the page is read-only, or the card's host is offline (its cards are last known ones).
  const lockWhy = (c) => SB.data.readOnly ? "Read-only here" : SB.cardOffline(c) ? `${c.host} is offline: replies can't be sent` : null;

  function questions(c) { return (c && c.decisions && c.decisions.questions) || []; }

  function picks(c) {
    let p = SB.picks[c.id];
    if (!p || p.hash !== c.decisions.hash) p = SB.picks[c.id] = { hash: c.decisions.hash, sel: {} };
    return p;
  }

  P.toggle = function (c, qi, letter) {
    if (answeredOf(c)) return;
    const q = questions(c)[qi];
    const sel = picks(c).sel;
    const cur = sel[qi] || [];
    const multi = q.opts.filter((o) => o.recommended).length > 1;
    sel[qi] = cur.includes(letter) ? cur.filter((l) => l !== letter) : multi ? cur.concat(letter) : [letter];
    P.render();
  };

  P.pickLetter = function (letter) {
    const c = SB.card(SB.selected);
    const qi = questions(c).findIndex((q) => q.opts.some((o) => o.letter === letter));
    if (qi >= 0) { SB.sections.show(c, "decisions"); P.toggle(c, qi, letter); }
  };

  P.clearPicks = function (c) {
    if (answeredOf(c)) return;
    picks(c).sel = {};
    P.render();
  };

  P.go = function (c) {
    if (answeredOf(c)) return;
    const sel = picks(c).sel;
    questions(c).forEach((q, qi) => {
      const rec = q.opts.filter((o) => o.recommended).map((o) => o.letter);
      if (rec.length) sel[qi] = rec;
    });
    P.render();
  };

  P.reply = function (c) {
    if (!questions(c).length) return [];
    const sel = picks(c).sel;
    return questions(c).flatMap((q, qi) => q.opts.map((o) => o.letter).filter((l) => (sel[qi] || []).includes(l)));
  };

  async function post(body) {
    const r = await fetch("api/action", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ token: SB.token }, body)),
    });
    return r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
  }

  function describe(res) {
    if (!res.ok) return res.error || "failed";
    const cmds = (res.commands || []).map((c) => c.join(" ")).join("\n");
    if (res.dryRun) return "Dry run, nothing ran. Would run:\n" + (cmds || res.note);
    return "Done: " + (res.note || "") + (cmds ? "\n" + cmds : "");
  }

  P.run = async function (id, action, extra) {
    if (P.busy) return;
    P.busy = true;
    let sent = null, submitted = false, replied = false;
    P.result = { id, ok: true, running: true, text: "Running " + (SB.ACTION_LABEL[action] || action) + "…" };
    P.render();
    try {
      const res = await post(Object.assign({ workspaceId: id, action }, extra || {}));
      P.result = { id, ok: !!res.ok, text: describe(res) };
      if (res.ok) SB.focusBtn.clear(id);
      replied = !!res.ok && (action === "send" || action === "reply");  // dry run too: the chat moves on
      submitted = !!res.ok && !res.dryRun && (action === "send" || action === "reply");
      if (res.ok && action === "send" && !res.dryRun) { delete SB.picks[id]; sent = { hash: extra.hash, letters: extra.letters }; }
      if (res.ok && action === "reply" && !res.dryRun) { delete P.drafts[id]; if (extra.tail) sent = { hash: extra.tail, go: true }; }
      P.confirm = null;
    } catch (e) {
      P.result = { id, ok: false, text: e.message };
    }
    P.busy = false;
    if (submitted) { const c = SB.card(id); if (c) SB.markSubmitted(c); SB.render(); }
    if (sent) P.answered[id] = sent;
    if (replied && SB.chat?.on) { SB.chat.answered(id); setTimeout(SB.refresh, 1500); return; }  // on to the next card
    if (sent && SB.selected === id) {  // answered: mark it stale at once and close the pane, which has nothing left to ask
      P.close();
      setTimeout(SB.refresh, 1500);
      return;
    }
    P.render();
    setTimeout(SB.refresh, 1500);
  };

  P.send = function () {
    const c = SB.card(SB.selected);
    const letters = c ? P.reply(c) : [];
    if (!c || !letters.length || lockWhy(c) || P.busy || answeredOf(c)) return;
    P.run(c.id, "send", { letters, hash: c.decisions.hash });
  };

  P.sendReply = function (c) {
    const text = (P.drafts[c.id] || "").trim();
    if (!text || lockWhy(c) || P.busy) return;
    P.run(c.id, "reply", { text });
  };

  P.startAction = async function (id, action) {
    if (SB.data.readOnly || SB.cardOffline(SB.card(id), action)) return;
    if (action !== "reap" && action !== "release") return P.run(id, action);
    P.confirm = { id, action, preview: null };
    P.render();
    try {
      const r = await fetch(`api/action/preview?workspaceId=${encodeURIComponent(id)}&action=${action}`,
        { headers: { "X-Board-Token": SB.token }, cache: "no-store" });
      P.confirm.preview = await r.json();
    } catch (e) {
      P.confirm.preview = { ok: false, error: e.message };
    }
    P.render();
  };

  P.close = function () {
    SB.selected = null;
    P.confirm = null;
    SB.render();
  };

  function confirmBox(c) {
    const cf = P.confirm;
    if (!cf || cf.id !== c.id) return null;
    const pv = cf.preview;
    const verb = cf.action === "reap" ? "Reap" : "Release";
    const what = cf.action === "reap"
      ? `Deletes the worktree, local branch, workspace and its ${(c.ws_terminals || c.terminals || []).length} tab(s). Same gates as the nightly reap.`
      : "Posts this PR to #pr-review now (badge, undraft, auto-merge) instead of waiting for the window.";
    const gates = !pv ? [h("div", { class: "note" }, "Checking gates…")]
      : pv.gates ? pv.gates.map(([name, ok, detail]) => h("div", { class: "gate" },
        h("span", { class: ok ? "ok" : "bad" }, ok ? "✓" : "✗"), h("span", null, name), h("span", { class: "gd" }, detail)))
      : pv.error ? [h("div", { class: "note red" }, pv.error)] : [];
    return h("div", { class: "confirm" },
      h("div", { style: "font-weight:600" }, `${verb} ${c.name}?`),
      h("div", { class: "note" }, what), gates,
      h("div", { class: "acts", style: "justify-content:flex-end" },
        h("button", { type: "button", class: "btn", onclick: () => { P.confirm = null; P.render(); } }, "Cancel"),
        h("button", { type: "button", class: "btn danger", disabled: !(pv && pv.ok) || P.busy, onclick: () => P.run(c.id, cf.action) },
          cf.action === "reap" ? "Reap workspace" : "Release now")));
  }

  // A hand-written reply typed into this session's agent tab (a few lines; only an idle agent takes it).
  function replyBox(c) {
    if (!(c.actions || []).includes("reply")) return null;
    const why = lockWhy(c), ro = !!why;
    const dialog = c.state === "blocked" && !!c.ask_user, working = c.state === "working";
    const idle = !c.state || c.state === "idle" || dialog || working;  // a question dialog takes a typed answer; a working agent queues the follow-up
    const input = h("textarea", { id: "reply-text", class: "reply-input", rows: "3", maxlength: "2000", autocomplete: "off", spellcheck: "true",
      placeholder: "Reply to " + (c.agent || "the agent") + "…", disabled: ro, readonly: P.busy, "aria-busy": P.busy ? "true" : null, "aria-label": "Reply to this session" }, P.drafts[c.id] || "");
    input.addEventListener("input", () => { P.drafts[c.id] = input.value; P.persist(); });
    input.addEventListener("keydown", (e) => {  // Enter sends; Shift+Enter adds a line
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); P.sendReply(c); }
      else if (e.key === "Escape") input.blur();
    });
    return h("section", null, h("h3", null, "Reply"),
      h("div", { class: "replybox" }, input,
        h("button", { type: "button", class: "btn primary", disabled: ro || P.busy || !idle, onclick: () => P.sendReply(c) }, "Send")),
      h("div", { class: "note" }, ro ? why : dialog ? "Typed into the question dialog in the agent's tab and submitted · Enter sends, Shift+Enter adds a line" : working ? "The agent is working: Enter queues this behind its current turn · Shift+Enter adds a line" : idle ? "Typed into the agent's tab and submitted · Enter sends, Shift+Enter adds a line"
        : `The agent is ${c.state}; only an idle tab takes typed input`));
  }

  // The last section when there is no Decisions block: Next gets a "go" button; Verdict and
  // Notes are read-only text with the open-ended Reply box below.
  function tailBody(c) {
    const t = c.tail;
    const why = lockWhy(c), ro = !!why;
    const idle = !c.state || c.state === "idle";
    const go = t.kind === "next" && (c.actions || []).includes("reply");
    const done = answeredOf(c);
    return h("div", { class: done ? "answered" : null },
      h("div", { class: "tail md" }, SB.markdown(t.text)),
      go ? h("div", { class: "sendbar" },
        h("span", { class: "hint" }, done ? "Sent go · stale until the session replies" : ro ? why : idle ? "go does all of Next" : `The agent is ${c.state}; only an idle tab takes go`),
        done ? answeredReset(c) : h("button", { type: "button", class: "btn primary", disabled: ro || P.busy || !idle,
          onclick: () => P.run(c.id, "reply", { text: "go", tail: t.hash }) }, "go"))
        : h("div", { class: "note" }, t.kind === "next" ? null : "Nothing to pick here. Reply below with anything."));
  }

  // Escape hatch if the answer never landed: the block stays stale only while its hash is unchanged.
  function answeredReset(c) {
    return h("button", { type: "button", class: "btn", onclick: () => { delete P.answered[c.id]; P.render(); } }, "Answer again");
  }

  // The command that ran, folded away at the bottom. A failure also shows its first line at the top.
  function debugBlock(res) {
    if (!res || res.running) return null;
    const first = res.text.split("\n")[0];
    const d = h("details", { class: "debug" }, h("summary", null, "Command details · " + first), h("pre", { class: "result" + (res.ok ? "" : " err") }, res.text));
    d.open = P.debugOpen || !res.ok;
    d.addEventListener("toggle", () => { if (res.ok) P.debugOpen = d.open; });
    return d;
  }

  function decisionsBody(c) {
    const qs = questions(c);
    const sel = picks(c).sel;
    const reply = P.reply(c);
    const why = lockWhy(c), ro = !!why;
    const done = answeredOf(c);
    const chosen = (qi, letter) => done ? (done.letters || []).includes(letter) : (sel[qi] || []).includes(letter);
    return h("div", { class: done ? "answered" : null },
      qs.map((q, qi) => h("div", { class: "question" },
        h("div", { class: "qtext" }, SB.inline(q.text, true)),
        q.opts.map((o) => {
          // A div, not a button: the option's text can hold live links, and an <a> cannot sit inside a <button>.
          const off = ro || !!done || P.busy;
          const flip = () => { if (!off) P.toggle(c, qi, o.letter); };
          return h("div", {
            class: "opt" + (o.recommended ? " recommended" : ""), role: "button", tabindex: off ? null : "0", "data-enter": "send",
            "aria-pressed": String(chosen(qi, o.letter)), "aria-disabled": off ? "true" : null,
            // A click on a link opens it and leaves the pick alone; anywhere else on the option toggles it.
            onclick: (e) => { if (!(e.target.closest && e.target.closest("a")) && !String(getSelection())) flip(); },  // selecting text to copy is not a pick
            // Space toggles like a button's; Enter is left to the pane, which sends the picks (keys.js).
            onkeydown: (e) => { if (e.key === " " && e.target === e.currentTarget && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); flip(); } },
          }, h("span", { class: "key", title: o.recommended ? "recommended" : null }, o.letter),
            h("span", { class: "ot" }, SB.inline(o.text, true), o.recommended ? h("span", { class: "sr" }, " (recommended)") : null));
        }))),
      done ? h("div", { class: "sendbar" },
        h("span", { class: "hint" }, `Sent ${(done.letters || []).join(" ")} · stale until the session replies`), answeredReset(c))
      : h("div", { class: "sendbar" },
        h("span", { class: "hint" }, ro ? why : SB.chat?.on ? "Type a letter to pick · Enter sends" : "Type a letter to pick · Enter sends · Esc closes"),
        h("button", { type: "button", class: "btn", disabled: ro || P.busy || !reply.length, onclick: () => P.clearPicks(c) }, "Clear selection"),
        h("button", { type: "button", class: "btn", "data-enter": "send", disabled: ro || P.busy, onclick: () => P.go(c) }, "go"),
        h("button", { type: "button", class: "btn primary", disabled: ro || !reply.length || P.busy, onclick: P.send },
          "Send ", h("span", { class: "mono" }, reply.join(" ") || "…"))));
  }

  // One monochrome glyph per action (\ufe0e keeps a glyph that has an emoji form as text). The
  // labels hide when the row would wrap: Priority's and Snooze's first, then all (fitActs).
  const ACTION_ICON = { focus: "\u25ce", reap: "\u232b", release: "\u25b6\ufe0e", post_pr: "\u21ea", open_pr: "\u2197", open_preview: "\u29c9", clear_hold: "\u21ba" };

  function fitActs(acts) {
    if (!acts) return;
    const over = () => [...acts.children].reduce((w, el) => w + el.getBoundingClientRect().width, 0) + 6 * (acts.children.length - 1) > acts.clientWidth;
    if (over()) acts.classList.add("tight");
    if (over()) acts.classList.add("tighter");
  }

  function actionsRow(c) {
    const ro = SB.data.readOnly;
    const label = (a) => SB.ACTION_LABEL[a] || a;
    const inner = (a) => [h("span", { class: "ico", "aria-hidden": "true" }, ACTION_ICON[a] || "\u2022"), h("span", { class: "lbl" }, label(a))];
    const btns = (c.actions || []).filter((a) => a !== "send" && a !== "reply" && (a !== "reap" || !SB.groups.on() || c.kind === "worktree") && (a !== "open_preview" || SB.previews.list(c).length === 1)).map((a) => a === "open_pr"
      ? h("a", { class: "btn", href: c.pr.url, target: "_blank", rel: "noopener", title: label(a), "aria-label": label(a) }, ...inner(a))
      : a === "open_preview"
      ? h("a", { class: "btn", href: SB.previews.list(c)[0].url, target: "_blank", rel: "noopener noreferrer", title: SB.previews.title(SB.previews.list(c)[0]), "aria-label": label(a) }, ...inner(a))
      : h("button", { type: "button", class: "btn" + (a === "reap" ? " reap" : ""), title: SB.cardOffline(c, a) ? `${label(a)}: ${c.host} is offline` : label(a), "aria-label": label(a),
        disabled: ro || P.busy || SB.cardOffline(c, a), onclick: () => P.startAction(c.id, a) }, ...inner(a)));
    const mine = [SB.marks.button(c), SB.snooze.button(c)].filter(Boolean);
    return btns.length || mine.length ? h("div", { class: "acts" }, mine, btns) : null;
  }

  P.render = function () {
    P.persist();
    const pane = document.getElementById("pane");
    const c = SB.card(SB.selected);
    if (!c) { pane.hidden = true; pane.replaceChildren(); return; }
    pane.hidden = false;
    const needs = c.needs_jake || [];
    const res = P.result && P.result.id === c.id ? P.result : null;
    const typing = document.activeElement && document.activeElement.id === "reply-text"
      ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
    pane.replaceChildren(...[
      h("div", { class: "ph" }, h("div", { class: "pn" }, c.name, SB.agent.chip(c)),
        SB.chat?.on ? SB.chat.paneButtons(c) : null,
        SB.chat?.on ? h("button", { type: "button", class: "close", "aria-label": "Skip this card", title: "Skip", onclick: () => SB.chat.skip(c.id) }, "×")
          : h("button", { type: "button", class: "close", "aria-label": "Close", onclick: P.close }, "×")),
      actionsRow(c),
      needs.length ? h("div", { class: "note red" }, "Needs you: " + needs.join(" · ")) : null,
      SB.previews.section(c),
      c.ask_user ? h("section", null, h("h3", null, "Question dialog"), h("div", { class: "question" }, h("div", { class: "qtext" }, SB.inline(c.ask_user, true))),
        h("div", { class: "note" }, "Answer it in the tab: Focus brings it forward.")) : null,
      SB.sections.block(c, { decisions: decisionsBody, tail: tailBody }),
      res && (res.running || !res.ok) ? h("div", { class: "note" + (res.ok ? "" : " red") }, res.ok ? res.text : SB.reloadLinks(res.text.split("\n")[0])) : null,
      confirmBox(c),
      replyBox(c),
      SB.sections.fold("facts", "Facts", SB.facts.summary(c), SB.facts.block(c)),
      SB.evidence ? SB.evidence.block(c) : h("section", null, h("h3", null, "Attribution"),
        h("div", { class: "note" }, "Attribution unavailable. Reload the page to try again.")),
      debugBlock(res)].filter(Boolean));
    fitActs(pane.querySelector(".ph + .acts"));
    const field = typing && document.getElementById("reply-text");
    if (field) { field.focus(); field.setSelectionRange(typing[0], typing[1]); }  // a board refresh must not drop the cursor
  };
})();
