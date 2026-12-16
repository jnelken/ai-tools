// sswt board: the pane's reply sections. The session's last reply is split into Notes, Verdict, Next
// and Decisions, shown in that order, each as a fold with a one-line grey snippet. The last one is
// open by default (Decisions with its letter picks, or Next with "go"); the others stay folded until
// clicked. What a person opens or folds sticks across board refreshes, until the reply changes.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const ORDER = ["notes", "verdict", "next", "decisions"];
  const S = (SB.sections = { state: {} });

  // First line of a section without its list marker.
  S.snippet = (text) => {
    const first = String(text || "").split("\n").map((l) => l.trim()).find(Boolean) || "";
    return first.replace(/^(?:[-*•]|\d+[.)])\s+/, "").replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, "$1");  // a markdown link shows its label
  };

  // The card's sections in display order. The server sends Notes / Verdict / Next; the Decisions
  // block (and a lone tail section) come from the card's own fields so each fold always has its content.
  S.list = function (c) {
    const out = (c.sections || []).map((s) => ({ kind: s.kind, title: s.title, text: s.text }));
    const t = c.tail;
    if (t && !out.some((s) => s.kind === t.kind)) out.push({ kind: t.kind, title: t.title, text: t.text });
    const qs = (c.decisions && c.decisions.questions) || [];
    if (qs.length) {
      const tabs = c.decision_tabs || 0;
      out.push({ kind: "decisions", title: "Decisions" + (tabs > 1 ? ` (from 1 of ${tabs} tabs)` : ""), text: qs.map((q) => q.text).join(" · ") });
    }
    return out.sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
  };

  function stateOf(c, list) {
    const sig = JSON.stringify(list.map((s) => [s.kind, s.text]));
    const st = S.state[c.id];
    return st && st.sig === sig ? st : (S.state[c.id] = { sig, open: {} });
  }

  // Open unless someone folded it; with no choice made, only the last section is open.
  S.isOpen = function (c, list, s) {
    const open = stateOf(c, list).open;
    return s.kind in open ? open[s.kind] : s === list[list.length - 1];
  };

  S.show = function (c, kind) {
    const list = S.list(c);
    if (list.some((s) => s.kind === kind)) stateOf(c, list).open[kind] = true;
  };

  // body: { decisions(c), tail(c) } build the interactive content of the last section.
  S.block = function (c, body) {
    const list = S.list(c);
    if (!list.length) return null;
    const st = stateOf(c, list);
    return h("div", { class: "secs" }, list.map((s) => {
      const interactive = s.kind === "decisions" ? body.decisions(c)
        : c.tail && c.tail.kind === s.kind && !(c.decisions && c.decisions.questions && c.decisions.questions.length) ? body.tail(c) : null;
      const d = h("details", { class: "sec " + s.kind },
        h("summary", null, h("span", { class: "st" }, s.title), h("span", { class: "snip" }, SB.inline ? SB.inline(S.snippet(s.text), false) : S.snippet(s.text))),
        interactive || h("div", { class: "tail md" }, SB.markdown ? SB.markdown(s.text) : s.text));
      d.open = S.isOpen(c, list, s);
      d.addEventListener("toggle", () => { st.open[s.kind] = d.open; });
      return d;
    }));
  };
})();
