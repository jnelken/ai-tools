// sswt board: inline text from a session's reply. A markdown link shows only its label: linked in
// the pane (http and https only, opening a new tab), plain text on a card or a pick button, which
// are buttons themselves. Built from text nodes and h(), never innerHTML.
(function () {
  "use strict";
  const SB = window.SB;
  const LINK = /\[([^\]\n]+)\]\(([^)\s]+)\)/g;

  function safeUrl(raw) {
    try { const u = new URL(raw); return u.protocol === "https:" || u.protocol === "http:" ? u.href : null; } catch (e) { return null; }
  }

  SB.inline = function (text, linked) {
    const s = String(text || "");
    const out = [];
    let at = 0;
    for (const m of s.matchAll(LINK)) {
      out.push(s.slice(at, m.index));
      const url = linked && safeUrl(m[2]);
      out.push(url ? SB.h("a", { href: url, target: "_blank", rel: "noopener noreferrer", onclick: (e) => e.stopPropagation() }, m[1]) : m[1]);
      at = m.index + m[0].length;
    }
    out.push(s.slice(at));
    return out.filter((x) => x !== "");
  };
})();
