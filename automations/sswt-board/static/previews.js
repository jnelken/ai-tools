// sswt board: deploy-preview links. A card carries `previews` [{url, context}] (newest first; collect.py
// finds them in any turn of its sessions and in its PR body). One preview is an icon link on the card
// and a labelled button in the pane; several are a count button that opens a dropdown on the card and a
// "Previews" list in the pane, each link with the words that came with it. http and https only.
(function () {
  "use strict";
  const SB = window.SB;
  const h = SB.h;
  const V = (SB.previews = { open: null });  // the card whose dropdown is open: {id, place}
  const ok = (u) => /^https?:\/\//i.test(u || "");
  let menu = null;

  V.list = (c) => {
    const l = (c.previews || []).filter((p) => ok(p.url));
    return l.length ? l : ok(c.preview_url) ? [{ url: c.preview_url, context: "" }] : [];
  };
  V.title = (p) => "Open preview" + (p.context ? ": " + p.context : "");
  // host and path, without the scheme: "deploy-preview-2165--woodrow.netlify.app/calendar"
  const shown = (u) => { try { const x = new URL(u); return x.host + (x.pathname === "/" ? "" : x.pathname.replace(/\/$/, "")); } catch (e) { return u; } };
  const row = (p) => h("a", { class: "preview-row", href: p.url, target: "_blank", rel: "noopener noreferrer", title: (p.context ? p.context + "\n" : "") + p.url,
    onclick: (e) => e.stopPropagation() }, h("span", { class: "pl" }, shown(p.url)), p.context ? h("span", { class: "pc" }, p.context) : null);
  const keyOf = (id, place) => "previews:" + id + ":" + (place || "");

  // The card's button: an icon link for one preview, a count button with a dropdown for several.
  V.cardButton = function (c, place = "") {
    const list = V.list(c);
    if (!list.length) return null;
    if (list.length === 1) {
      return h("a", { class: "btn card-preview", href: list[0].url, target: "_blank", rel: "noopener noreferrer", title: V.title(list[0]), "aria-label": V.title(list[0]),
        onclick: (e) => e.stopPropagation() }, h("span", { "aria-hidden": "true" }, "⧉"));
    }
    const open = !!V.open && V.open.id === c.id && V.open.place === place;
    const label = list.length + " previews";
    return h("button", { type: "button", class: "btn card-preview", "data-k": keyOf(c.id, place), title: label, "aria-label": label,
      "aria-haspopup": "true", "aria-expanded": String(open),
      onclick: (e) => { e.stopPropagation(); open ? V.close() : V.show(c.id, place); } },
    h("span", { "aria-hidden": "true" }, "⧉"), h("span", { class: "pcount", "aria-hidden": "true" }, String(list.length)));
  };

  // The pane's list, for two or more previews (one stays a button in the actions row).
  V.section = function (c) {
    const list = V.list(c);
    return list.length < 2 ? null : h("section", { class: "previews" }, h("h3", null, "Previews"),
      h("ul", null, list.map((p) => h("li", null, row(p)))));
  };

  function button() { return document.querySelector(`[data-k="${CSS.escape(V.open ? keyOf(V.open.id, V.open.place) : "")}"]`); }

  // Hang the menu from its button, fixed to the viewport so no lane or card can clip it: right edges
  // aligned, below the button, or above it when there is no room below.
  function place() {
    const btn = button();
    if (!menu || !btn) return V.close();
    const r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const w = Math.min(340, vw - 16);
    menu.style.width = w + "px";
    menu.style.left = Math.max(8, Math.min(r.right - w, vw - w - 8)) + "px";
    menu.style.maxHeight = Math.max(120, vh - 16) + "px";
    const hgt = menu.offsetHeight;
    const below = vh - r.bottom - 6 - 8, above = r.top - 6 - 8;
    menu.style.top = (hgt <= below || below >= above ? r.bottom + 6 : Math.max(8, r.top - 6 - hgt)) + "px";
    if (hgt > Math.max(below, above)) menu.style.maxHeight = Math.max(120, Math.max(below, above)) + "px";
  }

  function build() {
    const c = V.open && SB.card(V.open.id);
    const list = c ? V.list(c) : [];
    if (list.length < 2) return V.close();
    if (!menu) {
      menu = h("div", { class: "menu preview-menu", role: "group", "aria-label": "Previews" });
      document.body.append(menu);
    }
    menu.replaceChildren(h("div", { class: "menu-title" }, "Previews"), ...list.map(row));
    place();
  }

  V.show = function (id, placement) {
    V.open = { id, place: placement };
    SB.render();  // the button flips aria-expanded; the wrapped render below builds the menu
    menu?.querySelector("a")?.focus();
  };

  V.close = function (refocus) {
    const btn = refocus && button();
    V.open = null;
    if (menu) { menu.remove(); menu = null; }
    if (btn) { btn.setAttribute("aria-expanded", "false"); btn.focus(); }
    else document.querySelectorAll('[data-k^="previews:"][aria-expanded="true"]').forEach((b) => b.setAttribute("aria-expanded", "false"));
  };

  // A board render replaces the card (and its button): rebuild the menu against the new one, or close it.
  const render = SB.render;
  SB.render = function () {
    const out = render.apply(this, arguments);
    if (V.open) build();
    return out;
  };

  document.addEventListener("click", (e) => { if (V.open && !e.target.closest(".preview-menu, [data-k^='previews:']")) V.close(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && V.open) { e.stopPropagation(); e.preventDefault(); V.close(true); }
  }, true);
  window.addEventListener("resize", () => { if (V.open) place(); });
  document.addEventListener("scroll", () => { if (V.open) place(); }, true);
})();
