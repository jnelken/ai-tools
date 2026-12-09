// sswt board: the detail pane for the selected card — full Decisions with letter picks,
// go / Send, the card's facts, and its actions (Reap and Release confirm first).
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const P = (SB.pane = { confirm: null, result: null, busy: false, drafts: {}, answered: {}, debugOpen: false });

  // A decision (or Next's go) that was sent stays answered for as long as the card still shows the
  // same block; a new reply from the session changes the hash and it clears itself.
  function answeredOf(c) {
    const a = P.answered[c.id];
    const hash = c.decisions ? c.decisions.hash : c.tail && c.tail.hash;
    return a && hash && a.hash === hash ? a : null;
  }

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
    if (qi >= 0) P.toggle(c, qi, letter);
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
    let sent = null;
    P.result = { id, ok: true, running: true, text: "Running " + (SB.ACTION_LABEL[action] || action) + "…" };
    P.render();
    try {
      const res = await post(Object.assign({ workspaceId: id, action }, extra || {}));
      P.result = { id, ok: !!res.ok, text: describe(res) };
      if (res.ok && action === "send" && !res.dryRun) { delete SB.picks[id]; sent = { hash: extra.hash, letters: extra.letters }; }
      if (res.ok && action === "reply" && !res.dryRun) { delete P.drafts[id]; if (extra.tail) sent = { hash: extra.tail, go: true }; }
      P.confirm = null;
    } catch (e) {
      P.result = { id, ok: false, text: e.message };
    }
    P.busy = false;
    if (sent) {  // answered: mark it stale at once and close the pane, which has nothing left to ask
      P.answered[id] = sent;
      if (SB.selected === id) { P.close(); setTimeout(SB.refresh, 1500); return; }
    }
    P.render();
    setTimeout(SB.refresh, 1500);
  };

  P.send = function () {
    const c = SB.card(SB.selected);
    const letters = c ? P.reply(c) : [];
    if (!c || !letters.length || SB.data.readOnly || answeredOf(c)) return;
    P.run(c.id, "send", { letters, hash: c.decisions.hash });
  };

  P.sendReply = function (c) {
    const text = (P.drafts[c.id] || "").trim();
    if (!text || SB.data.readOnly || P.busy) return;
    P.run(c.id, "reply", { text });
  };

  P.startAction = async function (id, action) {
    if (SB.data.readOnly) return;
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

  // A hand-written reply typed into this session's agent tab (one line; only an idle agent takes it).
  function replyBox(c) {
    if (!(c.actions || []).includes("reply")) return null;
    const ro = SB.data.readOnly;
    const dialog = c.state === "blocked" && !!c.ask_user, idle = !c.state || c.state === "idle" || dialog;  // a question dialog takes a typed answer
    const input = h("input", { type: "text", id: "reply-text", class: "reply-input", maxlength: "2000", autocomplete: "off", spellcheck: "true",
      placeholder: "Reply to " + (c.agent || "the agent") + "…", value: P.drafts[c.id] || "", disabled: ro,
      "aria-label": "Reply to this session" });
    input.addEventListener("input", () => { P.drafts[c.id] = input.value; });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); P.sendReply(c); }
      else if (e.key === "Escape") input.blur();
    });
    return h("section", null, h("h3", null, "Reply"),
      h("div", { class: "replybox" }, input,
        h("button", { type: "button", class: "btn primary", disabled: ro || P.busy || !idle, onclick: () => P.sendReply(c) }, "Send")),
      h("div", { class: "note" }, ro ? "Read-only here" : dialog ? "Typed into the question dialog in the agent's tab and submitted · one line" : idle ? "Typed into the agent's tab and submitted · one line"
        : `The agent is ${c.state}; only an idle tab takes typed input`));
  }

  // No Decisions block: show the reply's last section. Next gets a "go" button; Verdict and
  // Notes are read-only text with the open-ended Reply box below.
  function tailBlock(c) {
    const t = c.tail;
    if (!t || questions(c).length) return null;
    const ro = SB.data.readOnly;
    const idle = !c.state || c.state === "idle";
    const go = t.kind === "next" && (c.actions || []).includes("reply");
    const done = answeredOf(c);
    return h("section", { class: done ? "answered" : null }, h("h3", null, t.title),
      h("div", { class: "tail" }, t.text),
      go ? h("div", { class: "sendbar" },
        h("span", { class: "hint" }, done ? "Sent go · stale until the session replies" : ro ? "Read-only here" : idle ? "go does all of Next" : `The agent is ${c.state}; only an idle tab takes go`),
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

  function decisionsBlock(c) {
    const qs = questions(c);
    if (!qs.length) return null;
    const sel = picks(c).sel;
    const reply = P.reply(c);
    const ro = SB.data.readOnly;
    const done = answeredOf(c);
    const chosen = (qi, letter) => done ? (done.letters || []).includes(letter) : (sel[qi] || []).includes(letter);
    return h("section", { class: done ? "answered" : null },
      h("h3", null, "Decisions", (c.decision_tabs || 0) > 1 ? ` (from 1 of ${c.decision_tabs} tabs)` : ""),
      qs.map((q, qi) => h("div", { class: "question" },
        h("div", { class: "qtext" }, q.text),
        q.opts.map((o) => h("button", {
          type: "button", class: "opt", "aria-pressed": String(chosen(qi, o.letter)),
          disabled: ro || !!done, onclick: () => P.toggle(c, qi, o.letter),
        }, h("span", { class: "key" }, o.letter), h("span", { class: "ot" }, o.text),
          o.recommended ? h("span", { class: "rec" }, "recommended") : null)))),
      done ? h("div", { class: "sendbar" },
        h("span", { class: "hint" }, `Sent ${(done.letters || []).join(" ")} · stale until the session replies`), answeredReset(c))
      : h("div", { class: "sendbar" },
        h("span", { class: "hint" }, ro ? "Read-only here" : "Type a letter to pick · Enter sends · Esc closes"),
        h("button", { type: "button", class: "btn", disabled: ro, onclick: () => P.go(c) }, "go"),
        h("button", { type: "button", class: "btn primary", disabled: ro || !reply.length || P.busy, onclick: P.send },
          "Send ", h("span", { class: "mono" }, reply.join(" ") || "…"))));
  }

  // Host, workspace and the workspace's tabs as one unlabeled indented list. The card's own
  // tab (session cards) is marked; vacant worktree cards have no workspace, so only the host.
  function where(c) {
    const ws = c.kind === "session" || c.kind === "sswt" ? c.workspace_id : null;
    const own = new Set(c.kind === "session" ? (c.terminals || []).map((t) => t.id) : []);
    const tabs = ws ? c.ws_terminals || c.terminals || [] : [];
    const line = (l, ...kids) => h("div", { class: "tab l" + l }, ...kids);
    return h("div", { class: "where" },
      line(0, h("span", { class: "tt" }, [c.host, c.project].filter(Boolean).join(" · "))),
      ws ? line(1, h("span", { class: "tt" }, [c.workspace ? c.workspace.name : c.name, c.workspace && c.workspace.type].filter(Boolean).join(" · "))) : null,
      tabs.map((t) => h("div", { class: "tab l2" + (own.has(t.id) ? " self" : "") },
        h("span", { class: "tt" }, (t.title || t.id) + (own.has(t.id) ? " (this session)" : "")),
        h("span", { class: "note" }, t.agent ? `${t.agent} ${t.state || ""}` : "shell"))));
  }

  function facts(c) {
    const pr = c.pr;
    const g = c.git;
    const rows = [
      ["stage", c.manual ? `${c.column_label} (✋ manual; derived ${c.derived})` : c.column_label],
      c.branch ? ["branch", c.branch] : null,
      pr ? ["PR", `#${pr.number} ${pr.state.toLowerCase()}${pr.isDraft ? " draft" : ""} → ${pr.baseRefName}`] : ["PR", c.closed_pr ? `closed #${c.closed_pr}` : "none"],
      pr && pr.checks ? ["CI", pr.checks] : null,
      pr && pr.reviewDecision ? ["review", pr.reviewDecision.toLowerCase().replace(/_/g, " ")] : null,
      g ? ["worktree", [g.dirty ? "dirty" : "clean", g.net_new ? "vs main: " + g.net_new : null, g.post_pr_marks ? "post-pr marks" : null].filter(Boolean).join(" · ")] : null,
      c.manual && c.manual.reason ? ["hold", c.manual.reason] : null,
      ["activity", SB.ago(c.last_activity) + (SB.ago(c.last_activity) === "now" ? "" : " ago")],
    ].filter(Boolean);
    return h("div", null, where(c),
      h("div", { class: "kv" }, rows.flatMap(([k, v]) => [h("span", { class: "k" }, k), h("span", { class: "v" }, v)])));
  }

  function actionsRow(c) {
    const ro = SB.data.readOnly;
    const btns = (c.actions || []).filter((a) => a !== "send" && a !== "reply" && (a !== "reap" || !SB.groups.on() || c.kind === "worktree")).map((a) => a === "open_pr"
      ? h("a", { class: "btn", href: c.pr.url, target: "_blank", rel: "noopener" }, "Open PR")
      : h("button", { type: "button", class: "btn" + (a === "reap" ? " reap" : ""),
        disabled: ro || P.busy, onclick: () => P.startAction(c.id, a) }, SB.ACTION_LABEL[a] || a));
    return h("div", { class: "acts" }, btns);
  }

  P.render = function () {
    const pane = document.getElementById("pane");
    const c = SB.card(SB.selected);
    if (!c) { pane.hidden = true; pane.replaceChildren(); return; }
    pane.hidden = false;
    const needs = c.needs_jake || [];
    const res = P.result && P.result.id === c.id ? P.result : null;
    const typing = document.activeElement && document.activeElement.id === "reply-text"
      ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
    pane.replaceChildren(...[
      h("div", { class: "ph" }, h("div", { class: "pn" }, c.name),
        h("button", { type: "button", class: "close", "aria-label": "Close", onclick: P.close }, "×")),
      needs.length ? h("div", { class: "note red" }, "Needs you: " + needs.join(" · ")) : null,
      c.ask_user ? h("section", null, h("h3", null, "Question dialog"), h("div", { class: "question" }, h("div", { class: "qtext" }, c.ask_user)),
        h("div", { class: "note" }, "Answer it in the tab: Focus brings it forward.")) : null,
      decisionsBlock(c),
      tailBlock(c),
      res && (res.running || !res.ok) ? h("div", { class: "note" + (res.ok ? "" : " red") }, res.ok ? res.text : res.text.split("\n")[0]) : null,
      confirmBox(c),
      replyBox(c),
      h("section", null, h("h3", null, "Actions"), actionsRow(c)),
      h("section", null, h("h3", null, "Facts"), facts(c)),
      SB.evidence ? SB.evidence.block(c) : h("section", null, h("h3", null, "Attribution"),
        h("div", { class: "note" }, "Attribution unavailable. Reload the page to try again.")),
      debugBlock(res)].filter(Boolean));
    const field = typing && document.getElementById("reply-text");
    if (field) { field.focus(); field.setSelectionRange(typing[0], typing[1]); }  // a board refresh must not drop the cursor
  };
})();
