// Verify a new snapshot replaces closed sessions, and a failed refresh stays visible.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const fixture = await page.evaluate(() => {
    const d = structuredClone(SB.data), c = structuredClone(SB.cards().find(c => c.kind === 'session'));
    Object.assign(c, { id: '00000000-0000-4000-8000-000000000201', name: 'closed session fixture',
      role: 'unlinked', column: 'orchestrating', agent_worktree: false, agent_hidden: false });
    d.columns.forEach(col => { col.cards = col.id === 'orchestrating' ? [c] : []; });
    d.worktrees = []; d.banners = []; // live host or GitHub banners would push the card around
    return d;
  });
  let refreshed = false, fail = false;
  const updated = structuredClone(fixture);
  updated.columns.forEach(col => { col.cards = []; });
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: refreshed ? updated : fixture }));
  await page.route('**/api/refresh', route => {
    if (fail) return route.fulfill({ status: 503, json: { error: 'Session expired' } });
    return new Promise(resolve => setTimeout(resolve, 800)).then(() => {
      refreshed = true;
      return route.fulfill({ json: updated });
    });
  });
  await page.goto(new URL('/?q=', page.url()).toString());
  await page.waitForFunction(() => SB.data && SB.card('00000000-0000-4000-8000-000000000201'));
  assert.equal(await page.locator('.card').count(), 1);
  // A submitted prompt greys the card out until a refresh that starts afterwards lands.
  const sid = '00000000-0000-4000-8000-000000000201';
  await page.evaluate(id => { SB.submitted[id] = Date.now(); SB.render(); }, sid);
  assert.equal(await page.locator('.card.submitted').count(), 1);
  await page.evaluate(() => new Promise(r => setTimeout(r, 20)).then(() => SB.refresh()));
  assert.equal(await page.locator('.card.submitted').count(), 0);
  assert.equal(await page.locator('.card').count(), 1);
  const button = page.getByRole('button', { name: 'Refresh board' });
  await button.click();
  const busy = page.getByRole('button', { name: 'Refreshing board' });
  assert.equal(await busy.getAttribute('aria-busy'), 'true');
  assert.equal(await busy.isDisabled(), true);
  assert.match(await busy.innerText(), /Refreshing…/);
  await page.waitForFunction(() => SB.data && SB.cards().length === 0);
  assert.equal(await page.locator('.card').count(), 0);
  assert.equal(await button.getAttribute('aria-busy'), null);
  fail = true;
  await button.click();
  await page.getByText('Refresh failed: Session expired', { exact: true }).waitFor();
  assert.equal(await button.isEnabled(), true);
  assert.equal(await button.getAttribute('aria-busy'), null);
  refreshed = false;
  await page.route('**/evidence.js', route => route.abort());
  await page.reload();
  await page.waitForFunction(() => SB.data && SB.card('00000000-0000-4000-8000-000000000201'));
  await page.locator('.card').first().click();
  await page.getByText('Attribution unavailable. Reload the page to try again.').waitFor();
  assert.equal(await page.getByText(/Board unreachable:/).count(), 0);
};
