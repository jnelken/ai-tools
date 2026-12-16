// UI hygiene: pills keep their width in every filter state, the header has its final height before
// data lands, focus survives a poll and a menu's Esc, a failed Focus stays on the card, and empty
// states render on screen. Reuses the locked browser; routes its own fixture.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const fixture = await page.evaluate(() => {
    const d = structuredClone(SB.data);
    const cards = d.columns.flatMap(c => c.cards);
    const c = cards.find(x => x.kind === 'session') || cards[0];
    Object.assign(c, { needs_jake: ['decisions pending'], decisions: null, ask_user: null });
    return d;
  });
  let delay = 0, focusError = null;
  await page.unroute('**/api/board');
  await page.route('**/api/board', async route => { if (delay) await new Promise(r => setTimeout(r, delay)); route.fulfill({ json: fixture }); });
  await page.route('**/api/action', route => route.fulfill({ json: focusError ? { ok: false, error: focusError } : { ok: true, dryRun: true, commands: [], note: 'focus' } }));
  const url = new URL(page.url());
  url.search = '?q=&group=0';
  await page.evaluate(() => localStorage.setItem('sswt-board-filters-open', '0'));  // folded, the default at 460
  // Earlier loads in this browser have seen the hosts and repos, so the unfolded 460 row already has them.
  for (const [width, open] of [[1440, '0'], [460, '0'], [460, '1']]) {
    await page.setViewportSize({ width, height: 900 });
    await page.evaluate((o) => localStorage.setItem('sswt-board-filters-open', o), open);
    delay = 1200;
    await page.goto(url.toString());
    const before = await page.evaluate(() => document.querySelector('.top').getBoundingClientRect().height);
    await page.waitForFunction(() => window.SB?.data);
    const after = await page.evaluate(() => document.querySelector('.top').getBoundingClientRect().height);
    assert.equal(before, after, `header height at ${width}${open === '1' ? ' unfolded' : ''} is final before data lands`);
    delay = 0;
  }
  await page.evaluate(() => localStorage.setItem('sswt-board-filters-open', '1'));  // show all: an inactive host pill is only in the row then
  // A pill is the same width off, included and excluded; the state is in its accessible name.
  await page.setViewportSize({ width: 1440, height: 900 });
  const widths = await page.evaluate(() => {
    const host = SB.data.hosts[0].name, out = { chip: [], names: [] };
    for (let i = 0; i < 3; i++) {
      const b = document.querySelector(`#fchips .fchip[data-k="host:${CSS.escape(host)}"]`);
      out.chip.push(b.getBoundingClientRect().width); out.names.push(b.getAttribute('aria-label'));
      SB.filters.cycle('host', host);
    }
    out.toggle = [];
    for (let i = 0; i < 3; i++) {
      out.toggle.push(document.querySelector('#counts [data-k="flag:focus"]').getBoundingClientRect().width);
      SB.filters.cycle('flag', 'focus');
    }
    return out;
  });
  assert.equal(new Set(widths.chip).size, 1, 'filter chip width is the same in all three states');
  assert.equal(new Set(widths.toggle).size, 1, 'count toggle width is the same in all three states');
  assert.deepEqual(widths.names.map(n => n && n.split(', ').pop()), [null, 'included', 'excluded']);
  // Inactive pills fold behind the Show all filters toggle (at any width); Hide inactive folds them back.
  await page.setViewportSize({ width: 460, height: 900 });
  await page.evaluate(() => { SB.filters.clear(); SB.filters.open = false; SB.filters.renderChips(); });
  assert.equal(await page.locator('#fchips .fchip:not(.ftoggle):visible').count(), 0, 'inactive pills are folded');
  assert.equal(await page.locator('#fchips .ftoggle').getAttribute('aria-expanded'), 'false');
  await page.locator('#fchips .ftoggle').click();
  assert.equal(await page.locator('#fchips .ftoggle').getAttribute('aria-expanded'), 'true');
  assert(await page.locator('#fchips .fchip:not(.ftoggle):visible').count() > 0);
  // Focus on a pill, a count toggle and the Filters toggle survives a poll.
  for (const sel of ['#fchips .fchip:not(.ftoggle)', '#counts .pill.toggle', '#fchips .ftoggle']) {
    await page.locator(sel).first().focus();
    const k = await page.evaluate(() => document.activeElement.dataset.k);
    await page.evaluate(() => SB.refresh());
    assert.equal(await page.evaluate(() => document.activeElement.dataset.k), k, `focus kept on ${sel} across a poll`);
  }
  // An active pill stays in the folded row, and turning it off removes it without stranding focus.
  await page.evaluate(() => { SB.filters.open = false; SB.filters.cycle('type', 'root'); });
  assert.equal(await page.locator('#fchips .fchip[data-k="type:root"]').count(), 1, 'an included pill stays when inactive ones fold');
  await page.locator('#fchips .fchip[data-k="type:root"]').focus();
  await page.keyboard.press('Enter');  // include -> exclude: still active
  await page.keyboard.press('Enter');  // exclude -> off: the pill folds away
  assert.equal(await page.locator('#fchips .fchip[data-k="type:root"]').count(), 0);
  assert.equal(await page.evaluate(() => document.activeElement.dataset.k), 'ftoggle', 'focus moves to the toggle');
  // The Snooze menu takes focus when opened by keyboard and gives it back on Esc.
  await page.evaluate(() => SB.select(SB.cards().find(c => c.kind === 'session').id));
  await page.locator('#pane .btn.snooze').focus();
  await page.keyboard.press('Enter');
  assert(await page.evaluate(() => document.activeElement.closest('.snooze-menu')), 'focus moves into the menu');
  await page.keyboard.press('Escape');
  assert(await page.evaluate(() => document.activeElement.matches('#pane .btn.snooze')), 'Esc returns focus to Snooze');
  await page.evaluate(() => SB.pane.close());
  // A failed Focus leaves its reason on the card after the button's 3s.
  focusError = 'paradev: workspace not found';
  await page.locator('.card [data-act="focus"]:enabled').first().click();
  await page.waitForTimeout(3300);
  assert.match(await page.locator('.card .focus-err').first().innerText(), /Focus failed: paradev: workspace not found/);
  await page.locator('.card .focus-err button').first().click();
  assert.equal(await page.locator('.card .focus-err').count(), 0, 'Dismiss clears it');
  focusError = null;
  // Empty states render in place of the lanes, on screen in Columns.
  await page.setViewportSize({ width: 1100, height: 900 });
  await page.evaluate(() => { SB.setLayout('columns'); SB.filters.set({ q: 'zzzz-no-such-card' }); });
  const empty = await page.evaluate(() => { const e = document.querySelector('#board .empty'); const r = e.getBoundingClientRect(); return { x: r.x, right: r.right, lanes: document.querySelectorAll('#board .lane').length }; });
  assert(empty.right <= 1100 && empty.lanes === 0, 'no-match message is on screen');
  await page.evaluate(() => { SB.filters.clearSearch(); SB.setLayout('rows'); });
  await page.setViewportSize({ width: 460, height: 900 });
  await page.evaluate(() => localStorage.setItem('sswt-board-filters-open', '1'));
  await page.unroute('**/api/action');
};
