// Attribution facts and per-target lifecycle chips. All evidence is rendered as text.
(function () {
  "use strict";
  const SB = window.SB, h = SB.h;
  const E = (SB.evidence = {});
  const labels = () => Object.fromEntries(SB.data.columns.map(c => [c.id, c.label]));
  E.targets = function (c) {
    if (c.role !== "orchestrator") return null;
    const stages = labels();
    return h("div", { class: "chips targets" }, (c.targets || []).map(t =>
      h("span", { class: "chip b", title: t.branch },
        (t.repo || t.project || "?").split("/").pop() + ((t.pr || {}).number ? "#" + t.pr.number : " · " + (t.branch || "unlinked")),
        " · ", stages[t.column] || t.column)));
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
