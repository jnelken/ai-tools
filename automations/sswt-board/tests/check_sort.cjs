// The Sort dropdown: each option's order against last_activity, selection kept in view, ?sort= and
// the server pref surviving a reload, old links still working, and no overflow at 400px.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  await page.unroute('**/api/board');
  await page.evaluate(() => { SB.settings.set('group', false); SB.filters.clear(); SB.order.reset(); SB.setLayout('rows'); SB.priority.set('stage'); });
  await page.waitForTimeout(700);
  await page.reload();
  await page.waitForFunction(() => SB.data && document.querySelectorAll('.card').length > 1);
  const sel = page.locator('#sort');
  assert.deepEqual(await sel.locator('option').allInnerTexts(), ['Stage', 'Priority', 'Activity: most recent', 'Activity: least recent']);
  const act = () => page.evaluate(() => [...document.querySelectorAll('.card')].map(e => SB.card(e.dataset.id).last_activity || 0));
  const starFree = () => page.evaluate(() => SB.view.flatMap(c => c.cards).every(c => !SB.marks.on(c)));
  const mono = (xs, dir) => {  // dated cards ordered by dir, then every card with no activity
    const n = xs.filter(x => x > 0), none = xs.slice(n.length);
    return none.every(x => !x) && n.every((x, i) => !i || (dir === 'recent' ? n[i - 1] >= x : n[i - 1] <= x));
  };
  const first = await page.evaluate(() => SB.view.flatMap(c => c.cards)[2].id);
  await page.evaluate(i => SB.select(i), first);
  for (const dir of ['recent', 'oldest']) {
    await sel.selectOption(dir);
    await page.waitForFunction(d => SB.priority.sort === d && SB.priority.on(), dir);
    assert.equal(await page.locator('.lane').count(), 1, 'one flat list');
    assert.equal(await page.locator('.lane h2').count(), 0, 'no lifecycle lanes');
    if (await starFree()) assert(mono(await act(), dir), 'ordered by last_activity, ' + dir);
    assert.equal(await page.evaluate(() => SB.selected), first, 'the selection stays');
    assert.equal(await page.locator(`.card.selected[data-id="${first}"]`).count(), 1);
    assert.equal(new URL(page.url()).searchParams.get('sort'), dir);
  }
  // the pref and the URL survive a reload; a URL wins over the pref; the old links work
  await page.waitForTimeout(700);
  await page.goto(page.url().split('?')[0]);
  await page.waitForFunction(() => SB.data);
  assert.equal(await sel.inputValue(), 'oldest', 'the server pref restores');
  assert.equal(await page.evaluate(() => SB.priority.sort), 'oldest');
  for (const [q, want] of [['priority', 'priority'], ['stage', 'stage'], ['recent', 'recent'], ['bogus', 'oldest']]) {
    await page.goto(page.url().split('?')[0] + '?sort=' + q);
    await page.waitForFunction(() => SB.data);
    assert.equal(await sel.inputValue(), want, '?sort=' + q);
  }
  await sel.selectOption('stage');
  await page.waitForFunction(() => !SB.priority.on() && document.querySelectorAll('.lane h2').length > 1);
  // Columns: the control is hidden and the lifecycle columns stay whatever the saved sort
  await sel.selectOption('recent');
  await page.evaluate(() => SB.setLayout('columns'));
  assert.equal(await page.locator('#sortsel').isHidden(), true);
  assert.equal(await page.evaluate(() => SB.priority.on()), false);
  assert((await page.locator('.lane h2').count()) > 1);
  await page.evaluate(() => { SB.setLayout('rows'); SB.priority.set('stage'); });
  // the header fits at 400px
  await page.setViewportSize({ width: 400, height: 900 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector('.main').scrollWidth <= document.querySelector('.main').clientWidth), true, 'no horizontal overflow at 400px');
  await page.setViewportSize({ width: 460, height: 900 });
};
