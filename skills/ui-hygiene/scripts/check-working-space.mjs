// Run under playwright-lock from a directory with Playwright installed.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { workingSpace } from "./working-space.mjs";

const require = createRequire(resolve("package.json"));
const playwrightName = ["playwright", "@playwright/test", "playwright-core"].find(name => {
  try {
    require.resolve(name);
    return true;
  } catch {
    return false;
  }
});
if (!playwrightName) throw new Error("Run from a directory with Playwright installed");

const { chromium } = require(playwrightName);
const browser = await chromium.launch({ ignoreDefaultArgs: ["--hide-scrollbars"] });
try {
  const page = await browser.newPage({ viewport: { width: 800, height: 820 } });
  await page.goto(new URL("./fixtures/row-clipping.html", import.meta.url).href);
  const folio = await page.locator("#bottom .port").evaluate(port => {
    const rect = port.getBoundingClientRect();
    return [rect.height, port.clientHeight, port.firstElementChild.getBoundingClientRect().bottom - rect.bottom];
  });
  assert.deepEqual(folio, [353.5, 354, 1.5]);

  const gutters = await page.locator("#scrollbars .port").evaluate(port => [
    port.offsetWidth - port.clientWidth,
    port.offsetHeight - port.clientHeight,
  ]);
  assert.deepEqual(gutters, [12, 12], "Expected 12px vertical and horizontal scrollbar gutters");

  // Each expected triple is [full, partial, candidates]. Completely clipped rows
  // are still candidates, including the row entirely within the scrollbar gutter.
  for (const [id, expected] of Object.entries({
    top: [0, 1, 1],
    bottom: [0, 1, 1],
    full: [1, 0, 1],
    borders: [0, 2, 2],
    nested: [0, 2, 3],
    scrollbars: [0, 1, 2],
  })) {
    const { measured, fullRows, partialRows, rowCandidates } = await page.evaluate(workingSpace, {
      scope: "#" + id, rows: ".row",
    });
    if (!measured) throw new Error(`Unmeasured fixture ${id}`);
    const actual = [fullRows, partialRows, rowCandidates];
    if (expected.every((value, index) => value === actual[index])) {
      console.log(`ok   ${id}: ${actual.join(",")}`);
    } else {
      console.error(`FAIL ${id}: expected ${expected.join(",")}, got ${actual.join(",")}`);
      process.exitCode = 1;
    }
  }
} finally {
  await browser.close();
}
