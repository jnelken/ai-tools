// Numbered filter pills: drag and keyboard reorder, server-side persistence, and the card sort they drive.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  await page.unroute('**/api/board'); // the real (dry-run) board: an earlier check's one-card fixture has too few pills to reorder
  await page.evaluate(() => SB.settings.set('group', false)); // ungrouped, so cards sort by the pills alone
  await page.waitForTimeout(700); // the debounced POST to api/prefs lands
  await page.reload();
  await page.waitForFunction(() => SB.data);
  await page.evaluate(() => { if (SB.selected) SB.pane.close(); SB.priority.set('stage'); SB.order.reset(); });
  const pills = kind => page.evaluate(k => [...document.querySelectorAll(`#fchips .fchip[data-okind="${k}"]`)]
    .map(b => b.querySelector('.fnum').textContent + b.dataset.okey), kind);
  const hosts = await pills('host');
  assert(hosts.length > 1 && hosts.every((p, i) => p.startsWith(String(i + 1))), 'hosts are numbered 1..n');
  assert.equal(await page.locator('#fchips .note').count(), 0, 'no Type label');
  const [first, second] = hosts.map(p => p.slice(1));
  await page.locator(`#fchips .fchip[data-okind="host"][data-okey="${second}"]`)
    .dragTo(page.locator(`#fchips .fchip[data-okind="host"][data-okey="${first}"]`), { targetPosition: { x: 2, y: 8 } });
  assert.deepEqual((await pills('host')).slice(0, 2), ['1' + second, '2' + first], 'drag moves the pill and renumbers');
  const rank = await page.evaluate(() => SB.prefs.values.order.host);
  assert.equal(rank[0], second);
  await page.waitForTimeout(700); // the debounced POST to api/prefs lands
  await page.evaluate(() => localStorage.removeItem('sswt-board-order')); // preserve the filter drawer's open state
  await page.reload();
  await page.waitForFunction(() => SB.data);
  assert.equal((await pills('host'))[0], '1' + second, 'the order survives a reload');
  const sorted = await page.evaluate(order => SB.view.every(col => col.cards.every((c, i) =>
    i === 0 || order.indexOf(c.host) >= order.indexOf(col.cards[i - 1].host))), rank);
  assert(sorted, 'cards sort by the host pill order');
  const repo = page.locator('#fchips .fchip[data-okind="repo"]').last();
  await repo.focus();
  const before = await pills('repo');
  await page.keyboard.press('Alt+ArrowLeft');
  assert.notDeepEqual(await pills('repo'), before, 'Alt+Left moves the focused pill');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.okind), 'repo', 'focus stays on the moved pill');
  await page.getByRole('button', { name: 'Reset order', exact: true }).click();
  assert.deepEqual(await pills('host'), hosts, 'Reset order restores the usual order');
  assert.equal(await page.getByRole('button', { name: 'Reset order', exact: true }).count(), 0);
};
