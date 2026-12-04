// Run against serve.py with SSWT_BOARD_DRY_RUN=1, under bin/playwright-lock.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 460, height: 900 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(process.env.BOARD_URL || 'http://127.0.0.1:8426/');
    await page.waitForFunction(() => window.SB?.data);
    assert(await page.evaluate(() => SB.data.dryRun), 'refuse to test actions on a live server');
    await page.getByRole('button', { name: 'Rows', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('.card').length > 0);
    const counts = await page.evaluate(() => ({ api: SB.base.length, dom: document.querySelectorAll('.card').length }));
    assert.equal(counts.dom, counts.api);
    await page.getByRole('button', { name: 'More settings', exact: true }).click();
    const vacant = page.getByLabel('Show worktrees without a session', { exact: true });
    assert(await vacant.isChecked());
    await vacant.uncheck();
    assert(await page.evaluate(() => SB.base.every(c => c.kind === 'session')));
    await vacant.check();
    await page.getByRole('button', { name: 'More settings', exact: true }).click();
    const supa = page.locator('.card').filter({ hasText: 'workflows-supademo' }).first();
    if (await supa.count()) {
      assert.match(await supa.innerText(), /turn failed/);
      assert.equal(await supa.evaluate(e => e.closest('.lane').dataset.col), 'orchestrating');
    }
    const focus = page.locator('.card [data-act="focus"]').first();
    await focus.click();
    await page.waitForFunction(() => SB.pane.result?.text.includes('Dry run, nothing ran'));
    assert.match(await page.locator('.result').innerText(), /superset:\/\/v2-workspace|panes focus/);
    await page.getByRole('button', { name: 'Close', exact: true }).click();
    await page.getByRole('button', { name: 'Priority', exact: true }).click();
    assert(await page.evaluate(() => {
      const cs = SB.view.flatMap(c => c.cards);
      return cs.every((c, i) => !i || SB.priority.tier(cs[i - 1]) <= SB.priority.tier(c));
    }));
    await page.reload();
    await page.waitForFunction(() => SB.data && SB.priority.on());
    await page.screenshot({ path: '/tmp/sswt-rows.png', fullPage: true });
    await page.getByRole('button', { name: 'Stage', exact: true }).click();
    await page.getByRole('button', { name: 'Columns', exact: true }).click();
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: '/tmp/sswt-columns.png', fullPage: true });
    assert.deepEqual(errors, []);
    console.log('PASS: session cards, vacant toggle, dry-run Focus, priority, Rows and Columns');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
