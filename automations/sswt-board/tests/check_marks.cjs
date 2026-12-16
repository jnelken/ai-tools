// Priority stars: the pane's Priority menu, the ★ chip, lane and Priority-sort order, the
// "N starred" toggle, and the star surviving a reload (server state, dry-run file).
const assert = require('node:assert/strict');
module.exports = async function (page) {
  await page.setViewportSize({ width: 1440, height: 1000 }); // below 720 the open pane covers the header toggles
  await page.unroute('**/api/board'); // the real (dry-run) board: a star must round-trip through the server
  await page.evaluate(() => history.replaceState(null, '', location.pathname));
  await page.reload();
  await page.waitForFunction(() => SB.data);
  await page.evaluate(() => { if (SB.selected) SB.pane.close(); SB.priority.set('stage'); SB.filters.clear(); });
  // the last card of the most crowded lane, so starring it has to move it
  const id = await page.evaluate(() => { const lane = SB.view.slice().sort((a, b) => b.cards.length - a.cards.length)[0];
    const c = lane.cards.at(-1); return (c.mark_keys || []).length && lane.cards.length > 1 ? c.id : null; });
  if (!id) return;
  await page.evaluate(i => SB.select(i), id);
  const star = page.locator('#pane .btn.star');
  assert.equal(await star.getAttribute('aria-label'), 'Mark as priority');
  const single = await page.evaluate(i => SB.marks.single(SB.card(i)), id);
  if (single) { // one key: Priority is a one-click toggle with no menu
    assert.equal(await star.getAttribute('aria-haspopup'), null);
    assert.equal(await star.getAttribute('aria-pressed'), 'false');
    await star.click();
    assert.equal(await page.locator('#pane .mark-menu').count(), 0, 'no menu for a single key');
  } else {
    assert.equal(await star.getAttribute('aria-haspopup'), 'true');
    await star.click();
    const rows = page.locator('#pane .mark-menu .menu-row');
    assert((await rows.count()) >= 2, 'the menu lists the card keys');
    await rows.last().locator('input').check();
  }
  await page.waitForFunction(i => SB.marks.on(SB.card(i)), id);
  await page.waitForFunction(() => !SB.marks.busy);
  assert.equal(await page.locator(`.card[data-id="${id}"] .card-star.on`).count(), 1, 'the card shows its star filled');
  assert(await page.locator(`.card[data-id="${id}"]`).evaluate(e => e.classList.contains('starred')));
  assert.equal(await page.evaluate(i => SB.view.find(l => l.cards.some(c => c.id === i)).cards[0].id, id), id, 'a starred card leads its lane');
  await page.evaluate(() => SB.priority.set('priority'));
  if (await page.evaluate(() => SB.priority.on())) assert.equal(await page.evaluate(() => SB.view[0].cards[0].id), id, 'and the Priority sort');
  await page.evaluate(() => SB.priority.set('stage'));
  const toggle = page.locator('#counts .pill.toggle').filter({ hasText: 'starred' });
  await toggle.click();
  assert(await page.evaluate(() => SB.view.every(l => l.cards.every(c => SB.marks.on(c)))), 'the toggle keeps only starred cards');
  await toggle.click();
  await toggle.click();
  await page.keyboard.press('Escape');
  await page.reload();
  await page.waitForFunction(i => SB.data && SB.card(i), id);
  assert(await page.evaluate(i => SB.marks.on(SB.card(i)), id), 'the star survives a reload');
  await page.evaluate(i => SB.select(i), id);
  if (single) {
    assert.equal(await page.locator('#pane .btn.star').getAttribute('aria-pressed'), 'true');
    await page.locator('#pane .btn.star').click(); // the same click clears it
    await page.waitForFunction(() => !SB.marks.busy);
    assert.equal(await page.locator('#pane .btn.star').getAttribute('aria-pressed'), 'false');
    assert(await page.evaluate(() => document.activeElement.matches('#pane .btn.star')), 'focus returns to the button');
  } else await page.locator('#pane .btn.star').click();
  for (const k of await page.locator('#pane .mark-menu input:checked').evaluateAll(es => es.map(e => e.dataset.k))) {
    await page.locator(`#pane .mark-menu input[data-k="${k}"]`).uncheck(); await page.waitForFunction(() => !SB.marks.busy);
    assert(await page.evaluate(() => document.activeElement.matches('#pane .mark-menu input')), 'focus stays in the menu');
  }
  assert(await page.evaluate(i => !SB.marks.on(SB.card(i)), id), 'unstarred');
};
