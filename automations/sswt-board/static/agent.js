// sswt board: the agent tag. A session card knows its agent family (claude, codex, other) and the model's
// short name (opus, sonnet, sol, astra: vendor, date and version dropped by models.py); the model is
// unknown for a remote host, an agent with no transcript or a transcript that never names one, and
// then there is no tag. The chip is a plain grey one like the repo and PR chips; its hover title says the family and the raw id.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const A = (SB.agent = {});

  A.family = (c) => c.agent_family || null;
  A.model = (c) => c.agent_model || null;
  A.title = function (c) {
    const raw = c.agent_model_raw;
    return [A.family(c), A.model(c)].filter(Boolean).join(" · ") + (raw && raw !== A.model(c) ? " (" + raw + ")" : "");
  };
  A.chip = (c) => (A.model(c) ? h("span", { class: "chip agent", "data-family": A.family(c) || "", title: A.title(c) }, A.model(c)) : null);
})();
