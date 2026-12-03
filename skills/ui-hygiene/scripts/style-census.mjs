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
//        [--viewport 1440x900] [--out <dir>] [--label <name>]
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
// "eval" runs a JavaScript expression in the page and prints its result to
// stderr; use it to seed or inspect data, never to change what is measured.
// A "$ENV:NAME" value is read from the environment, so secrets never appear
// in a file or in the process arguments.
//
// Exit code: 0 measured (outliers or not), 2 could not measure.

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

async function runSteps(page, steps) {
  for (const step of steps) {
    if (step.goto) await page.goto(step.goto, { waitUntil: "domcontentloaded" });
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

// Runs in the page. Returns { groups, census }.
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
  return { groups, census };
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

function toMarkdown(label, url, findings, census, groupCount) {
  const lines = [`# Style census: ${label}`, "", `URL: ${url}`, "", `Sibling groups measured: ${groupCount}`, ""];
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

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.url) {
    console.error("style-census: --url is required");
    process.exit(2);
  }
  const { chromium } = loadPlaywright();
  const [width, height] = String(args.viewport || "1440x900").split("x").map(Number);
  const outDir = path.resolve(String(args.out || "style-census-out"));
  const label = String(args.label || "surface");
  mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: { width, height },
      storageState: args["storage-state"] ? String(args["storage-state"]) : undefined,
    });
    const page = await context.newPage();
    await page.goto(String(args.url), { waitUntil: "domcontentloaded" });
    if (args.steps) {
      try {
        await runSteps(page, JSON.parse(readFileSync(String(args.steps), "utf8")));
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
    const { groups, census } = await page.evaluate(measure, scope);
    const findings = analyse(groups);
    if (scope) await page.locator(scope).first().screenshot({ path: path.join(outDir, `${label}.png`) });
    else await page.screenshot({ path: path.join(outDir, `${label}.png`) });
    writeFileSync(path.join(outDir, `${label}.json`), JSON.stringify({ url: args.url, scope, groups, findings, census }, null, 2));
    const markdown = toMarkdown(label, String(args.url), findings, census, groups.length);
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
