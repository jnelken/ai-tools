// Verify a new snapshot replaces closed sessions, and a failed refresh stays visible.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const fixture = await page.evaluate(() => {
    const d = structuredClone(SB.data), c = structuredClone(SB.cards().find(c => c.kind === 'session'));
    Object.assign(c, { id: '00000000-0000-4000-8000-000000000201', name: 'closed session fixture',
      role: 'unlinked', column: 'orchestrating', agent_worktree: false, agent_hidden: false });
    d.columns.forEach(col => { col.cards = col.id === 'orchestrating' ? [c] : []; });
    d.worktrees = [];
    return d;
  });
  let refreshed = false, fail = false;
  const updated = structuredClone(fixture);
  updated.columns.forEach(col => { col.cards = []; });
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: refreshed ? updated : fixture }));
  await page.route('**/api/refresh', route => {
    if (fail) return route.fulfill({ status: 503, json: { error: 'Session expired' } });
    refreshed = true;
    return route.fulfill({ json: updated });
  });
  await page.goto(new URL('/?q=', page.url()).toString());
  await page.waitForFunction(() => SB.data && SB.card('00000000-0000-4000-8000-000000000201'));
  assert.equal(await page.locator('.card').count(), 1);
  const button = page.getByRole('button', { name: 'Refresh board' });
  await button.click();
  await page.waitForFunction(() => SB.data && SB.cards().length === 0);
  assert.equal(await page.locator('.card').count(), 0);
  fail = true;
  await button.click();
  await page.getByText('Refresh failed: Session expired', { exact: true }).waitFor();
  assert.equal(await button.isEnabled(), true);
};
