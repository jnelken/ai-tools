// Attribution facts and per-target lifecycle chips. All evidence is rendered as text.
(function () {
  "use strict";
  const SB = window.SB, h = SB.h;
  const E = (SB.evidence = {});
  const labels = () => Object.fromEntries(SB.data.columns.map(c => [c.id, c.label]));
  // A shared (orchestrator) session links several worktrees or PRs: one table row each, in the same
  // grey chips a worker card uses (repo, #PR or branch, stage), placed to the right in the chip row.
  E.targets = function (c) {
    if (c.role !== "orchestrator") return null;
    const stages = labels();
    return h("table", { class: "targets-table" }, h("tbody", null, (c.targets || []).map(t => h("tr", { title: t.branch },
      h("td", null, h("span", { class: "chip" }, (t.repo || t.project || "?").split("/").pop())),
      h("td", null, h("span", { class: "chip" }, (t.pr || {}).number ? "#" + t.pr.number : t.branch || "unlinked")),
      h("td", null, h("span", { class: "chip stage" }, stages[t.column] || t.column))))));
  };
  E.summary = function (c) {
    const link = c.link || {};
    return (link.source || "none").replace(/_/g, " ") + (link.confidence ? " · " + link.confidence : " · unlinked");
  };
  E.block = function (c) {
    if (c.kind !== "session") return null;
    const link = c.link || {};
    return SB.sections.fold("attribution", "Attribution", E.summary(c),
      h("div", { class: "note" }, (link.source || "none").replace(/_/g, " ") +
        (link.confidence ? " · " + link.confidence + " confidence" : " · unlinked")),
      (link.evidence || []).map(line => h("div", { class: "evidence-line" }, line)));
  };
})();
