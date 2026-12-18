#!/usr/bin/env node
// style-census: measure rendered styles on one page state and report
// (1) sibling groups whose items do not all look the same, and
// (2) how many distinct type and spacing values the surface uses.
//
// Run from a repo that has Playwright installed (it is resolved from the
// current directory, not from this script's location):
//
//   node style-census.mjs --url <url> [--steps steps.json] [--scope <css>]
//        [--storage-state state.json] [--save-storage-state state.json]
//        [--content <css>] [--rows <css>] [--viewport 1440x900] [--out <dir>] [--label <name>]
//        [--max-seconds 300]
//
// Viewport (CSS pixels): an explicit --viewport wins; otherwise the width and
// height of the target repo's declared "UI evidence viewport" (AGENTS.md or
// CLAUDE.md of the current directory's repo, see ui-evidence-viewport.mjs);
// otherwise 1440x900. A declared scale sets the browser's device pixel ratio.
//
// steps.json is an array run in order before measuring, e.g.
//   [{"goto": "https://host/login"},
//    {"fill": ["input[type=email]", "user@example.com"]},
//    {"fill": ["input[type=password]", "$ENV:AI_USER_PW"]},
//    {"click": "button[type=submit]"},
//    {"wait": "text=Folio AI"},
//    {"click": "role=button[name=\"Add filter\"]"},
//    {"eval": "document.title"},
//    {"wait": 300}]
// {"snapshot": "name"} records the scope's layout (height and every row's
// height) at that moment; two or more snapshots, e.g. "before" and "after"
// the data loads, produce a "Layout shift" section.
// "eval" runs a JavaScript expression in the page and prints its result to
// stderr; use it to seed or inspect data, never to change what is measured.
// A "$ENV:NAME" value is read from the environment, so secrets never appear
// in a file or in the process arguments.
//
// Besides sibling differences and the style census, every run also reports
// text below WCAG AA contrast, information reachable only by mouse hover
// (a title attribute on something a keyboard cannot reach) and, with
// snapshot steps, layout shift.
//
// A Storybook iframe URL must render its story: when the preview shows its
// "No Preview" or error page (a story id this Storybook does not have, a
// story that threw), or is still preparing after 60s, the census fails with
// exit 2 and saves <label>-failed.png instead of measuring an empty page.
// The whole run stops with exit 2 after --max-seconds (default 300), so a
// stuck page or browser can never hang the caller silently.
//
// Exit code: 0 measured (outliers or not), 2 could not measure.

import { workingSpace } from "./working-space.mjs";
import { resolveEvidenceViewport } from "./ui-evidence-viewport.mjs";
import { beginObservation, summarizeTransition } from "./transitions.mjs";
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i];
    if (!key.startsWith("--")) continue;
    const next = argv[i + 1];
    if (next === undefined || next.startsWith("--")) args[key.slice(2)] = true;
    else {
      args[key.slice(2)] = next;
      i += 1;
    }
  }
  return args;
}

function loadPlaywright() {
  const require = createRequire(path.join(process.cwd(), "package.json"));
  for (const name of ["playwright", "@playwright/test", "playwright-core"]) {
    try {
      return require(name);
    } catch {
      // try the next package name
    }
  }
  console.error(
    "style-census: Playwright not found from " +
      process.cwd() +
      ". Run it from a repo with playwright installed."
  );
  process.exit(2);
}

function resolveValue(value) {
  if (typeof value === "string" && value.startsWith("$ENV:")) {
    const name = value.slice(5);
    const found = process.env[name];
    if (!found) {
      console.error(`style-census: environment variable ${name} is not set`);
      process.exit(2);
    }
    return found;
  }
  return value;
}

async function runSteps(page, steps, scope, snapshots, transitions) {
  for (const step of steps) {
    if (step.observe) {
      const { name, targets, actions, settleMs = 400 } = step.observe;
      if (!name || !Array.isArray(actions) || !actions.length ||
          !Number.isFinite(settleMs) || settleMs < 0 || settleMs > 5000 ||
          actions.some(action => action.observe || action.goto))
        throw new Error("Invalid transition observation");
      await page.evaluate(beginObservation, { scope, targets });
      await runSteps(page, actions, scope, snapshots, transitions);
      await page.waitForTimeout(settleMs);
      const frames = await page.evaluate(() => window.__finishHygieneObservation());
      if (frames.length < 3) throw new Error("Insufficient animation frames");
      transitions.push(summarizeTransition(name, targets, frames));
    }
    else if (step.focus) await page.locator(step.focus).focus();
    else if (step.snapshot) snapshots.push({ name: String(step.snapshot), ...(await page.evaluate(snapshotLayout, scope)) });
    else if (step.goto) await page.goto(step.goto, { waitUntil: "domcontentloaded" });
    else if (step.click) await page.locator(step.click).first().click();
    else if (step.hover) await page.locator(step.hover).first().hover();
    else if (step.fill)
      await page.locator(step.fill[0]).first().fill(resolveValue(step.fill[1]));
    else if (step.press) await page.keyboard.press(step.press);
    else if (step.eval) console.error("eval: " + JSON.stringify(await page.evaluate(step.eval)));
    else if (typeof step.wait === "number") await page.waitForTimeout(step.wait);
    else if (step.wait)
      await page.locator(step.wait).first().waitFor({ state: "visible", timeout: 30000 });
    else throw new Error("unknown step: " + JSON.stringify(step));
  }
}

// Storybook marks its preview state on <body>: sb-show-main once a story
// rendered, sb-show-nopreview or sb-show-errordisplay when the id did not
// resolve or the story threw, sb-show-preparing-* while it loads. Its hidden
// "No Preview" template is in every iframe.html, so its text is no signal;
// the class is. Pages without the template are not Storybook and pass.
async function assertStorybookRendered(page, outDir, label, timeoutMs = 60000) {
  const isStorybook = await page.evaluate(() =>
    Boolean(document.querySelector(".sb-nopreview, .sb-errordisplay")));
  if (!isStorybook) return;
  const handle = await page.waitForFunction(() => {
    const classes = document.body.classList;
    if (classes.contains("sb-show-nopreview")) return "No Preview page";
    if (classes.contains("sb-show-errordisplay")) return "error page";
    if (classes.contains("sb-show-main")) return "main";
    return false;
  }, null, { timeout: timeoutMs }).catch(() => null);
  const mode = handle ? await handle.jsonValue() : `still preparing after ${timeoutMs / 1000}s`;
  if (mode === "main") return;
  const message = await page.evaluate(() =>
    (document.querySelector("#error-message")?.textContent || "").trim().replace(/\.$/, "")).catch(() => "");
  await page.screenshot({ path: path.join(outDir, `${label}-failed.png`) }).catch(() => {});
  throw new Error(`Storybook did not render the story (${mode})${message ? `: ${message}` : ""}. ` +
    `Check the id with storybook-server.sh stories and that the port serves this worktree; see ${label}-failed.png`);
}

// Runs in the page. The scope's size and the height of every row-like
// element in it, in document order.
function snapshotLayout(scopeSelector) {
  const roots = scopeSelector ? Array.from(document.querySelectorAll(scopeSelector)) : [document.body];
  const root = roots[0];
  const rowSelector = '[role="option"],[role="menuitem"],[role="row"],[role="listitem"],[role="treeitem"],[role="tab"],li,tr,[cmdk-item]';
  const rows = [];
  for (const el of root.querySelectorAll(rowSelector)) {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 1 || rect.height <= 1) continue;
    rows.push({ text: (el.innerText || "").trim().replace(/\s+/g, " ").slice(0, 40), height: Math.round(rect.height) });
  }
  const rect = root.getBoundingClientRect();
  return { rootHeight: Math.round(rect.height), rootWidth: Math.round(rect.width), rows };
}

function diffSnapshots(snapshots) {
  const shifts = [];
  for (let i = 1; i < snapshots.length; i += 1) {
    const before = snapshots[i - 1];
    const after = snapshots[i];
    const entry = { from: before.name, to: after.name, rootDelta: after.rootHeight - before.rootHeight, rowCount: [before.rows.length, after.rows.length], rows: [] };
    if (before.rows.length === after.rows.length) {
      before.rows.forEach((row, index) => {
        const delta = after.rows[index].height - row.height;
        if (Math.abs(delta) >= 2) entry.rows.push({ text: after.rows[index].text || row.text, before: row.height, after: after.rows[index].height, delta });
      });
    }
    if (entry.rootDelta !== 0 || entry.rows.length || entry.rowCount[0] !== entry.rowCount[1]) shifts.push(entry);
  }
  return shifts;
}

// Runs in the page. Collects sibling styles, timestamp alignment and other evidence.
function measure(scopeSelector) {
  const TYPE_PROPS = ["fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "textTransform"];
  const BOX_PROPS = ["paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "minHeight"];
  // Not compared: border radius (first and last segments differ by design)
  // and gap (an item with an icon has one, a text-only item does not).
  const ROW_ROLES = new Set(["option", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "listitem", "row", "treeitem", "radio", "checkbox", "button", "link"]);
  const ROW_TAGS = new Set(["LI", "BUTTON", "A", "TR", "LABEL", "DT", "DD", "TH", "TD"]);

  const roots = scopeSelector
    ? Array.from(document.querySelectorAll(scopeSelector))
    : [document.body];

  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    // 1px boxes are screen-reader-only labels, not something a person sees.
    if (rect.width <= 1 || rect.height <= 1) return false;
    const style = getComputedStyle(el);
    return style.visibility !== "hidden" && style.display !== "none";
  };

  // The element holding an item's main label: its longest run of visible
  // text. (The first run is often avatar initials or a count badge.)
  const firstTextHolder = (el) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let best = null;
    let bestLength = 0;
    let node = walker.nextNode();
    while (node) {
      const length = node.textContent ? node.textContent.trim().length : 0;
      if (length > bestLength && node.parentElement && visible(node.parentElement)) {
        best = node.parentElement;
        bestLength = length;
      }
      node = walker.nextNode();
    }
    return best;
  };

  const pick = (el, props) => {
    const style = getComputedStyle(el);
    const out = {};
    for (const prop of props) out[prop] = style[prop];
    return out;
  };

  const describe = (el) => {
    const id = el.id ? "#" + el.id : "";
    const role = el.getAttribute("role");
    const label = el.getAttribute("aria-label");
    return el.tagName.toLowerCase() + id + (role ? `[role=${role}]` : "") + (label ? `[aria-label="${label}"]` : "");
  };

  const rowKey = (el) => {
    if (el.hasAttribute("cmdk-item")) return "cmdk-item";
    const role = el.getAttribute("role");
    if (role && ROW_ROLES.has(role)) return "role:" + role;
    if (el.dataset && el.dataset.slot) return "slot:" + el.dataset.slot;
    if (ROW_TAGS.has(el.tagName)) return "tag:" + el.tagName;
    // Unlabelled wrappers laid out in a row or grid (chips, cards, tiles).
    const parent = el.parentElement;
    if (parent && (el.tagName === "DIV" || el.tagName === "SPAN")) {
      const display = getComputedStyle(parent).display;
      if (display.includes("flex") || display.includes("grid")) return "laid-out:" + el.tagName;
    }
    return null;
  };

  const stateOf = (el) => {
    const flags = [];
    if (el.matches(":disabled") || el.getAttribute("aria-disabled") === "true" || el.dataset.disabled === "true") flags.push("disabled");
    if (el.getAttribute("aria-selected") === "true" || el.dataset.selected === "true") flags.push("selected");
    if (el.getAttribute("aria-checked") === "true") flags.push("checked");
    if (el.getAttribute("aria-current")) flags.push("current");
    if (el.dataset.state) flags.push("state=" + el.dataset.state);
    return flags;
  };

  const groups = [];
  const seen = new Set();
  for (const root of roots) {
    const parents = [root, ...root.querySelectorAll("*")];
    for (const parent of parents) {
      if (seen.has(parent)) continue;
      seen.add(parent);
      const buckets = new Map();
      for (const child of parent.children) {
        const key = rowKey(child);
        if (!key || !visible(child)) continue;
        const holder = firstTextHolder(child);
        if (!holder) continue;
        if (!buckets.has(key)) buckets.set(key, []);
        buckets.get(key).push({ child, holder });
      }
      for (const [key, members] of buckets) {
        // Unlabelled wrappers need three alike before they count as a set.
        if (members.length < (key.startsWith("laid-out:") ? 3 : 2)) continue;
        const items = members.map(({ child, holder }) => {
          const type = pick(holder, TYPE_PROPS);
          const box = pick(child, BOX_PROPS);
          const height = Math.round(child.getBoundingClientRect().height);
          return {
            text: (child.innerText || child.textContent || "").trim().replace(/\s+/g, " ").slice(0, 60),
            state: stateOf(child),
            type,
            color: getComputedStyle(holder).color,
            box,
            height,
            itemClass: child.getAttribute("class") || "",
            textTag: holder === child ? "(bare text in item)" : holder.tagName.toLowerCase(),
            textClass: holder === child ? "" : holder.getAttribute("class") || "",
          };
        });
        groups.push({ container: describe(parent), kind: key, items });
      }
    }
  }

  // A list can partition its rows into groups with separate parents. Within
  // one measured surface, compare repeated timestamps on the same row rails.
  const dateColumns = [];
  const timeRows = "li, tr, [role=listitem], [role=row]";
  for (const root of roots) {
    const buckets = new Map();
    for (const time of root.querySelectorAll("time")) {
      const row = time.closest(timeRows);
      if (!row || !root.contains(row) || !visible(time) ||
          row.querySelectorAll("time").length !== 1) continue;
      const rowBox = row.getBoundingClientRect();
      const timeBox = time.getBoundingClientRect();
      const rail = [Math.round(rowBox.left), Math.round(rowBox.right)].join(":");
      if (!buckets.has(rail)) buckets.set(rail, []);
      buckets.get(rail).push({
        row: (row.innerText || "").trim().replace(/\s+/g, " ").slice(0, 60),
        date: time.innerText.trim(),
        left: Math.round(timeBox.left - rowBox.left),
        right: Math.round(rowBox.right - timeBox.right),
      });
    }
    for (const rows of buckets.values()) {
      if (rows.length < 2) continue;
      let alignment = null;
      for (const edge of ["right", "left"]) {
        const counts = new Map();
        for (const row of rows) counts.set(row[edge], (counts.get(row[edge]) || 0) + 1);
        for (const offset of counts.keys()) {
          const matches = counts.get(offset) + (counts.get(offset - 1) || 0) + (counts.get(offset + 1) || 0);
          if (!alignment || matches > alignment.matches) alignment = { edge, offset, matches };
        }
      }
      dateColumns.push({
        scope: describe(root), count: rows.length, edge: alignment.edge, offset: alignment.offset,
        outliers: rows.filter((row) => Math.abs(row[alignment.edge] - alignment.offset) > 1),
      });
    }
  }

  // Census: every visible element that directly holds text.
  const census = {};
  const add = (prop, value, sample) => {
    if (!census[prop]) census[prop] = {};
    if (!census[prop][value]) census[prop][value] = { count: 0, samples: [] };
    const entry = census[prop][value];
    entry.count += 1;
    if (entry.samples.length < 3 && !entry.samples.includes(sample)) entry.samples.push(sample);
  };
  for (const root of roots) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const holders = new Set();
    let node = walker.nextNode();
    while (node) {
      const el = node.parentElement;
      if (el && node.textContent.trim() && visible(el)) holders.add(el);
      node = walker.nextNode();
    }
    for (const el of holders) {
      const style = getComputedStyle(el);
      const sample = el.textContent.trim().replace(/\s+/g, " ").slice(0, 40);
      add("fontSize", style.fontSize, sample);
      add("fontWeight", style.fontWeight, sample);
      add("lineHeight", style.lineHeight, sample);
      add("fontFamily", style.fontFamily.split(",")[0].trim(), sample);
      add("color", style.color, sample);
      add("type (size/line/weight)", `${style.fontSize}/${style.lineHeight}/${style.fontWeight}`, sample);
    }
  }

  // Contrast: text colour against the colour actually behind it.
  const canvas = document.createElement("canvas");
  canvas.width = 1;
  canvas.height = 1;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  const toRgba = (value) => {
    // The canvas resolves any CSS colour (rgb, oklch, color-mix...) to pixels.
    context.clearRect(0, 0, 1, 1);
    context.fillStyle = "#000";
    context.fillStyle = value;
    context.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
    return { r, g, b, a: a / 255 };
  };
  const over = (top, bottom) => {
    const a = top.a + bottom.a * (1 - top.a);
    if (a === 0) return { r: 0, g: 0, b: 0, a: 0 };
    const mix = (t, b2) => (t * top.a + b2 * bottom.a * (1 - top.a)) / a;
    return { r: mix(top.r, bottom.r), g: mix(top.g, bottom.g), b: mix(top.b, bottom.b), a };
  };
  const luminance = ({ r, g, b }) => {
    const channel = (v) => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  };
  // null when an ancestor paints an image or gradient: the ratio is unknown.
  const backdrop = (el) => {
    const layers = [];
    for (let node = el; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.backgroundImage !== "none") return null;
      const colour = toRgba(style.backgroundColor);
      if (colour.a > 0) layers.push(colour);
      if (colour.a === 1) break;
    }
    let result = { r: 255, g: 255, b: 255, a: 1 };
    for (const layer of layers.reverse()) result = over(layer, result);
    return result;
  };
  const opacityOf = (el) => {
    let value = 1;
    for (let node = el; node; node = node.parentElement) value *= Number(getComputedStyle(node).opacity);
    return value;
  };
  const contrast = [];
  const unknownBackdrops = [];
  const contrastSeen = new Set();
  for (const root of roots) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const holders = new Set();
    let node = walker.nextNode();
    while (node) {
      const el = node.parentElement;
      if (el && node.textContent.trim() && visible(el)) holders.add(el);
      node = walker.nextNode();
    }
    for (const el of holders) {
      if (stateOf(el).includes("disabled") || el.closest("[aria-hidden='true'],[disabled],[aria-disabled='true']")) continue;
      const style = getComputedStyle(el);
      const sample = el.textContent.trim().replace(/\s+/g, " ").slice(0, 40);
      const bg = backdrop(el);
      if (!bg) {
        if (unknownBackdrops.length < 5) unknownBackdrops.push(sample);
        continue;
      }
      const text = toRgba(style.color);
      text.a *= opacityOf(el);
      const fg = over(text, bg);
      const [light, dark] = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
      const ratio = (light + 0.05) / (dark + 0.05);
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      const needed = large ? 3 : 4.5;
      if (ratio >= needed) continue;
      const key = `${style.color}|${style.backgroundColor}|${style.fontSize}`;
      if (contrastSeen.has(key)) continue;
      contrastSeen.add(key);
      contrast.push({ text: sample, ratio: Math.round(ratio * 100) / 100, needed, fontSize: style.fontSize, color: style.color, background: `rgb(${Math.round(bg.r)}, ${Math.round(bg.g)}, ${Math.round(bg.b)})` });
    }
  }
  contrast.sort((a, b) => a.ratio - b.ratio);

  // Hover-only: a title attribute on something a keyboard cannot reach.
  const reachable = (el) =>
    el.matches('a[href],button,input,select,textarea,summary,[tabindex]:not([tabindex="-1"])') ||
    Boolean(el.closest('a[href],button,[tabindex]:not([tabindex="-1"])'));
  const hoverOnly = [];
  for (const root of roots) {
    for (const el of root.querySelectorAll("[title]")) {
      if (!visible(el) || reachable(el) || !el.getAttribute("title").trim()) continue;
      hoverOnly.push({ element: describe(el), text: (el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 30), title: el.getAttribute("title").slice(0, 80) });
    }
  }
  return { groups, dateColumns, census, contrast: contrast.slice(0, 25), unknownBackdrops, hoverOnly: hoverOnly.slice(0, 25) };
}

function analyse(groups) {
  const findings = [];
  for (const group of groups) {
    const facets = {
      typography: (item) => JSON.stringify(item.type),
      color: (item) => item.color,
      box: (item) => JSON.stringify(item.box),
      height: (item) => String(item.height),
      markup: (item) => `${item.textTag}|${item.textClass}`,
    };
    for (const [facet, keyOf] of Object.entries(facets)) {
      const counts = new Map();
      for (const item of group.items) {
        // A disabled, selected or checked item may differ in colour on purpose.
        if (facet === "color" && item.state.length) continue;
        const key = keyOf(item);
        counts.set(key, (counts.get(key) || 0) + 1);
      }
      if (counts.size < 2) continue;
      const majority = [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0];
      const outliers = group.items.filter(
        (item) => !(facet === "color" && item.state.length) && keyOf(item) !== majority
      );
      findings.push({
        container: group.container,
        kind: group.kind,
        facet,
        majority,
        majorityCount: counts.get(majority),
        outliers: outliers.map((item) => ({ text: item.text, state: item.state, value: keyOf(item) })),
      });
    }
  }
  return findings;
}

function toMarkdown(label, url, findings, census, groupCount, lenses) {
  const { viewport } = lenses;
  const lines = [`# Style census: ${label}`, "", `URL: ${url}`, "", `Viewport: ${viewport.width}x${viewport.height} CSS px at scale ${viewport.scale} (${viewport.source})`, "", `Sibling groups measured: ${groupCount}`, ""];
  lines.push("## Sibling groups with differences", "");
  if (!findings.length) lines.push("None: every measured group is uniform.", "");
  for (const finding of findings) {
    lines.push(`### ${finding.container} › ${finding.kind} › ${finding.facet}`, "");
    lines.push(`Most items (${finding.majorityCount}): \`${finding.majority}\``, "");
    lines.push("| outlier | state | value |", "|---|---|---|");
    for (const outlier of finding.outliers) {
      lines.push(`| ${outlier.text.replace(/\|/g, "\\|")} | ${outlier.state.join(" ") || "none"} | \`${outlier.value.replace(/\|/g, "\\|")}\` |`);
    }
    lines.push("");
  }
  const { space, transitions } = lenses;
  lines.push("## Working space", "");
  if (space.page)
    lines.push(`Page region ${space.page.region} keeps ${space.page.height}px (${(100 * space.page.share).toFixed(1)}% of viewport height).`);
  if (!space.measured) lines.push("Not measured — " + space.reason);
  else {
    lines.push(`Visible region starts at y=${space.top}px and spans ${space.height}px (${space.viewportPercent}% of viewport height).`);
    lines.push(`Content width: ${space.width}px within ${space.scopeWidth}px visible scope.`);
    lines.push(`Approximate content coverage ${space.occupiedPercent}%, whitespace ${100 - space.occupiedPercent}%.`);
    if (space.rowCandidates) lines.push(`Rows in view: ${space.fullRows} complete, ${space.partialRows} partial.`);
  }
  lines.push("", "## Transitions", "");
  if (!transitions.length) lines.push("Not sampled. Use an observe step for changing states.");
  for (const transition of transitions) {
    lines.push(`### ${transition.name} (${transition.frames.length} samples over ${transition.frames.at(-1).ms}ms)`, "");
    if (!transition.signals.length) lines.push("No signals in sampled frames.");
    for (const signal of transition.signals)
      lines.push(`- ${signal.label} from ${signal.firstMs} to ${signal.lastMs}ms (${signal.samples} samples)`);
  }
  lines.push("");
  lines.push("## Timestamp alignment across rows", "");
  const measuredDates = lenses.dateColumns.reduce((sum, column) => sum + column.count, 0);
  lines.push(`Rows measured: ${measuredDates}`, "");
  for (const column of lenses.dateColumns) {
    for (const item of column.outliers) {
      lines.push(`- ${item.row} (${item.date}): ${column.edge} inset ${item[column.edge]}px, expected ${column.offset}px in ${column.scope}`);
    }
  }
  lines.push("");
  lines.push("## Text below WCAG AA contrast", "");
  if (!lenses.contrast.length) lines.push("None measured below 4.5:1 (3:1 for large text).", "");
  else {
    lines.push("| text | ratio | needed | size | colour on background |", "|---|---|---|---|---|");
    for (const row of lenses.contrast) lines.push(`| ${row.text.replace(/\|/g, "\\|")} | ${row.ratio}:1 | ${row.needed}:1 | ${row.fontSize} | \`${row.color}\` on \`${row.background}\` |`);
    lines.push("");
  }
  if (lenses.unknownBackdrops.length) lines.push(`Contrast not measured (image or gradient behind): ${lenses.unknownBackdrops.join(" · ")}`, "");
  lines.push("## Information reachable only by mouse hover", "");
  if (!lenses.hoverOnly.length) lines.push("None: no title attribute on a non-focusable element.", "");
  else {
    lines.push("| element | text | hover text |", "|---|---|---|");
    for (const row of lenses.hoverOnly) lines.push(`| ${row.element} | ${row.text.replace(/\|/g, "\\|")} | ${row.title.replace(/\|/g, "\\|")} |`);
    lines.push("");
  }
  if (lenses.shifts) {
    lines.push("## Layout shift between snapshots", "");
    if (!lenses.shifts.length) lines.push("None: scope and row heights are unchanged between snapshots.", "");
    for (const shift of lenses.shifts) {
      lines.push(`### ${shift.from} → ${shift.to}: scope height ${shift.rootDelta >= 0 ? "+" : ""}${shift.rootDelta}px, rows ${shift.rowCount[0]} → ${shift.rowCount[1]}`, "");
      if (shift.rows.length) {
        lines.push("| row | before | after | change |", "|---|---|---|---|");
        for (const row of shift.rows) lines.push(`| ${row.text.replace(/\|/g, "\\|")} | ${row.before}px | ${row.after}px | ${row.delta >= 0 ? "+" : ""}${row.delta}px |`);
        lines.push("");
      }
    }
  }
  lines.push("## Distinct values on this surface", "");
  for (const [prop, values] of Object.entries(census)) {
    const entries = Object.entries(values).sort((a, b) => b[1].count - a[1].count);
    lines.push(`### ${prop}: ${entries.length} distinct`, "", "| value | uses | examples |", "|---|---|---|");
    for (const [value, entry] of entries) {
      const single = entry.count === 1 ? " (used once)" : "";
      lines.push(`| \`${value}\`${single} | ${entry.count} | ${entry.samples.join(" · ").replace(/\|/g, "\\|")} |`);
    }
    lines.push("");
  }
  return lines.join("\n");
}

function chooseViewport(args) {
  if (args.viewport !== undefined) {
    const match = /^(\d+)[x×](\d+)$/.exec(String(args.viewport));
    const width = Number(match?.[1]);
    const height = Number(match?.[2]);
    if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1) {
      console.error("style-census: --viewport expects positive dimensions in WxH format");
      process.exit(2);
    }
    return { width, height, scale: 1, source: "--viewport" };
  }
  const declared = resolveEvidenceViewport();
  if (declared.declared) {
    const { width, height, scale, source } = declared;
    return { width, height, scale, source: `declared in ${source}` };
  }
  return { width: 1440, height: 900, scale: 1, source: "default" };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.url) {
    console.error("style-census: --url is required");
    process.exit(2);
  }
  const maxSeconds = Number(args["max-seconds"] ?? 300);
  if (!Number.isFinite(maxSeconds) || maxSeconds <= 0) {
    console.error("style-census: --max-seconds must be a positive number");
    process.exit(2);
  }
  setTimeout(() => {
    console.error(`style-census: gave up after ${maxSeconds}s (--max-seconds); nothing measured`);
    process.exit(2);
  }, maxSeconds * 1000).unref();
  const { chromium } = loadPlaywright();
  const viewport = chooseViewport(args);
  const { width, height, scale } = viewport;
  console.error(`style-census: viewport ${width}x${height} at scale ${scale} (${viewport.source})`);
  const outDir = path.resolve(String(args.out || "style-census-out"));
  const label = String(args.label || "surface");
  mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: { width, height },
      deviceScaleFactor: scale,
      storageState: args["storage-state"] ? String(args["storage-state"]) : undefined,
    });
    const page = await context.newPage();
    await page.goto(String(args.url), { waitUntil: "domcontentloaded" });
    await assertStorybookRendered(page, outDir, label);
    const scopeArg = args.scope ? String(args.scope) : null;
    const snapshots = [];
    const transitions = [];
    if (args.steps) {
      try {
        await runSteps(page, JSON.parse(readFileSync(String(args.steps), "utf8")), scopeArg, snapshots, transitions);
      } catch (error) {
        // Leave a picture of where the steps stopped, then fail.
        await page.screenshot({ path: path.join(outDir, `${label}-failed.png`) }).catch(() => {});
        console.error(`style-census: a step failed at ${page.url()}; see ${label}-failed.png`);
        throw error;
      }
    }
    await page.waitForTimeout(400);
    if (args["save-storage-state"]) await context.storageState({ path: String(args["save-storage-state"]) });

    const scope = args.scope ? String(args.scope) : null;
    if (scope && (await page.locator(scope).count()) === 0) {
      await page.screenshot({ path: path.join(outDir, `${label}.png`) });
      console.error(`style-census: scope ${scope} matched nothing; see ${label}.png`);
      process.exit(2);
    }
    const { groups, dateColumns, census, contrast, unknownBackdrops, hoverOnly } = await page.evaluate(measure, scope);
    if (snapshots.length) snapshots.push({ name: "final", ...(await page.evaluate(snapshotLayout, scope)) });
    const shifts = snapshots.length > 1 ? diffSnapshots(snapshots) : null;
    const space = scope && (await page.locator(scope).count()) > 1
      ? { measured: false, reason: "Choose one scope for working space" }
      : await page.evaluate(workingSpace, {
        scope, content: args.content, rows: args.rows,
      });
    const findings = analyse(groups);
    if (scope) await page.locator(scope).first().screenshot({ path: path.join(outDir, `${label}.png`) });
    else await page.screenshot({ path: path.join(outDir, `${label}.png`) });
    writeFileSync(path.join(outDir, `${label}.json`), JSON.stringify({ url: args.url, viewport, scope, space, transitions, groups, dateColumns, findings, census, contrast, unknownBackdrops, hoverOnly, shifts }, null, 2));
    const markdown = toMarkdown(label, String(args.url), findings, census, groups.length, { viewport, space, transitions, dateColumns, contrast, unknownBackdrops, hoverOnly, shifts });
    writeFileSync(path.join(outDir, `${label}.md`), markdown);
    console.log(markdown);
    console.log(`\nFiles: ${path.join(outDir, label)}.{md,json,png}`);
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error("style-census: " + (error && error.message ? error.message : String(error)));
  process.exit(2);
});
