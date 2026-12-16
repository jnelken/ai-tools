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
  E.block = function (c) {
    if (c.kind !== "session") return null;
    const link = c.link || {};
    return h("section", { class: "attribution" }, h("h3", null, "Attribution"),
      h("div", { class: "note" }, (link.source || "none").replace(/_/g, " ") +
        (link.confidence ? " · " + link.confidence + " confidence" : " · unlinked")),
      (link.evidence || []).map(line => h("div", { class: "evidence-line" }, line)));
  };
})();
