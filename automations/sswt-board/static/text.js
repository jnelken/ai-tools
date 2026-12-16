// sswt board: text from a session's reply, rendered the way Claude Code renders markdown. Inline
// (SB.inline): `code`, **bold**, *italic*, ~~strike~~, [label](url) and bare URLs. Block (SB.markdown):
// paragraphs, # headings, - / 1. lists (nested), ``` fences, > quotes, tables and ---. Links are live
// only where asked (the pane, pick options included; http and https only, opening a new tab) and plain
// label text on a card, which is a button itself. Built from text nodes and h(), never innerHTML.
(function () {
  "use strict";
  const SB = window.SB;

  function safeUrl(raw) {
    try { const u = new URL(raw); return u.protocol === "https:" || u.protocol === "http:" ? u.href : null; } catch (e) { return null; }
  }

  // One alternative per construct; the first group that matched says which.
  const INLINE = new RegExp([
    "(`+)([\\s\\S]*?[^`])\\1(?!`)",                  // 1,2: code span
    "\\[([^\\]\\n]+)\\]\\(([^)\\s]+)\\)",            // 3,4: [label](url)
    "\\*\\*([^\\n]+?)\\*\\*",                        // 5: bold
    "(?<![\\w*])\\*([^\\s*][^\\n*]*?)\\*(?![\\w*])", // 6: italic (not inside a word or **)
    "~~([^\\n]+?)~~",                                // 7: strike
    "(https?:\\/\\/[^\\s<>]*[^\\s<>.,;:!?'\")\\]])", // 8: bare URL
  ].join("|"), "g");

  SB.inline = function inline(text, linked) {
    const h = SB.h;
    const s = String(text || "");
    const out = [];
    let at = 0;
    const link = (url, kids) => {
      const href = linked && safeUrl(url);
      return href ? h("a", { href, target: "_blank", rel: "noopener noreferrer", onclick: (e) => e.stopPropagation() }, kids) : kids;
    };
    for (const m of s.matchAll(INLINE)) {
      out.push(s.slice(at, m.index));
      if (m[2] !== undefined) out.push(h("code", null, m[2].replace(/^ (.*) $/, "$1")));
      else if (m[3] !== undefined) out.push(link(m[4], inline(m[3], linked)));
      else if (m[5] !== undefined) out.push(h("strong", null, inline(m[5], linked)));
      else if (m[6] !== undefined) out.push(h("em", null, inline(m[6], linked)));
      else if (m[7] !== undefined) out.push(h("del", null, inline(m[7], linked)));
      else out.push(link(m[8], m[8]));
      at = m.index + m[0].length;
    }
    out.push(s.slice(at));
    return out.flat().filter((x) => x !== "");
  };

  // An error that says "reload the page" (a stale token after the server restarted) gets that phrase
  // as a link that does it.
  SB.reloadLinks = function (text) {
    const parts = String(text || "").split(/(reload the page)/i);
    return parts.map((part, i) => (i % 2 ? SB.h("a", { href: "#", class: "reload-link",
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); location.reload(); } }, part) : part)).filter((x) => x !== "");
  };

  const FENCE = /^\s*(`{3,}|~{3,})\s*([\w+-]*)\s*$/;
  const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
  const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
  const QUOTE = /^\s{0,3}>\s?(.*)$/;
  const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  const SEPARATOR = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

  const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  const startsBlock = (line, next) => FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line)
    || ITEM.test(line) || (line.includes("|") && next !== undefined && SEPARATOR.test(next));

  // Build the nested list for items [{indent, ordered, start, text}] from `from`; returns [node, next].
  function list(items, from, linked) {
    const h = SB.h;
    const base = items[from].indent, ordered = items[from].ordered;
    const lis = [];
    let i = from;
    while (i < items.length && items[i].indent >= base) {
      if (items[i].indent > base) {  // a deeper item opens a sublist inside the previous one
        const [sub, next] = list(items, i, linked);
        if (lis.length) lis[lis.length - 1].push(sub); else lis.push([sub]);
        i = next;
      } else {
        if (items[i].ordered !== ordered) break;
        lis.push(items[i].text.split("\n").flatMap((ln, k) => (k ? [h("br"), ...SB.inline(ln, linked)] : SB.inline(ln, linked))));
        i += 1;
      }
    }
    const attrs = ordered && items[from].start !== 1 ? { start: String(items[from].start) } : null;
    return [h(ordered ? "ol" : "ul", attrs, lis.map((kids) => h("li", null, kids))), i];
  }

  SB.markdown = function markdown(text, linked = true) {
    const h = SB.h;
    const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (!line.trim()) { i += 1; continue; }
      if ((m = FENCE.exec(line))) {
        const body = [];
        i += 1;
        while (i < lines.length && !(lines[i].trim().startsWith(m[1]) && !lines[i].trim().slice(m[1].length).trim())) body.push(lines[i++]);
        i += 1;
        out.push(h("pre", { class: "md-code" }, h("code", m[2] ? { "data-lang": m[2] } : null, body.join("\n"))));
      } else if ((m = HEADING.exec(line))) {
        out.push(h("div", { class: "md-h md-h" + m[1].length, role: "heading", "aria-level": String(m[1].length) }, SB.inline(m[2], linked)));
        i += 1;
      } else if (RULE.test(line)) {
        out.push(h("hr"));
        i += 1;
      } else if (QUOTE.test(line)) {
        const inner = [];
        while (i < lines.length && QUOTE.test(lines[i])) inner.push(QUOTE.exec(lines[i++])[1]);
        out.push(h("blockquote", null, markdown(inner.join("\n"), linked)));
      } else if (line.includes("|") && i + 1 < lines.length && SEPARATOR.test(lines[i + 1])) {
        const head = cells(line);
        const aligns = cells(lines[i + 1]).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : null));
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) rows.push(cells(lines[i++]));
        const cell = (tag, c, k) => h(tag, aligns[k] ? { style: "text-align:" + aligns[k] } : null, SB.inline(c, linked));
        out.push(h("table", { class: "md-table" }, h("thead", null, h("tr", null, head.map((c, k) => cell("th", c, k)))),
          h("tbody", null, rows.map((r) => h("tr", null, head.map((_, k) => cell("td", r[k] || "", k)))))));
      } else if (ITEM.test(line)) {
        const items = [];
        while (i < lines.length) {
          const it = ITEM.exec(lines[i]);
          if (it) {
            items.push({ indent: it[1].replace(/\t/g, "    ").length, ordered: /\d/.test(it[2]), start: parseInt(it[2], 10), text: it[3] });
            i += 1;
          } else if (!lines[i].trim()) {  // a blank line continues the list only when another item follows
            const next = lines.slice(i + 1).find((ln) => ln.trim());
            if (next && ITEM.test(next)) i += 1; else break;
          } else if (/^\s+\S/.test(lines[i]) && !FENCE.test(lines[i])) {  // a wrapped continuation of the last item
            items[items.length - 1].text += "\n" + lines[i].trim();
            i += 1;
          } else break;
        }
        for (let k = 0; k < items.length;) { const [node, next] = list(items, k, linked); out.push(node); k = next; }
      } else {
        const para = [line];
        i += 1;
        while (i < lines.length && lines[i].trim() && !startsBlock(lines[i], lines[i + 1])) para.push(lines[i++]);
        out.push(h("p", null, para.flatMap((ln, k) => (k ? [h("br"), ...SB.inline(ln.trim(), linked)] : SB.inline(ln.trim(), linked)))));
      }
    }
    return out;
  };
})();
