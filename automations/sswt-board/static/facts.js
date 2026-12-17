// sswt board: the pane's Facts block: host > workspace > tabs as one unlabeled indented list (the
// card's own tab marked), with the stage, branch, PR, CI, review, worktree, snooze, orchestrator
// target and activity rows first.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;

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

  // An orchestrator's target: repo and PR, branch, and the target's own stage.
  function target(t) {
    const stage = (SB.data.columns.find((col) => col.id === t.column) || {}).label || t.column;
    return ["target", [(t.repo || t.project || "no repo").split("/").pop() + (t.pr && t.pr.number ? " #" + t.pr.number : ""), t.branch || "unlinked", stage].filter(Boolean).join(" · ")];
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
      c.snoozed ? ["snoozed", SB.snooze.when(c.snoozed)] : null,
      c.handoff ? ["session ID", c.session] : null,
      c.handoff ? ["handoff", "From Claude · " + c.handoff.source_claude_session_id] : null,
      ...(c.role === "orchestrator" ? c.targets || [] : []).map(target),
      ["activity", SB.ago(c.last_activity) + (SB.ago(c.last_activity) === "now" ? "" : " ago")],
    ].filter(Boolean);
    return h("div", null,
      h("div", { class: "kv" }, rows.flatMap(([k, v]) => [h("span", { class: "k" }, k), h("span", { class: "v" }, v)])), where(c));
  }

  // The grey line shown while the Facts fold is closed: stage, PR and activity.
  function summary(c) {
    const ago = SB.ago(c.last_activity);
    return [c.column_label, c.pr ? "#" + c.pr.number : null, ago === "now" ? "now" : ago + " ago"].filter(Boolean).join(" · ");
  }

  SB.facts = { block: facts, summary };
})();
