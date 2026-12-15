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
  let refreshed = false, fail = false, variant = null;
  const updated = structuredClone(fixture);
  updated.columns.forEach(col => { col.cards = []; });
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: variant || (refreshed ? updated : fixture) }));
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
  // A submitted prompt greys the card out until there is something to act on again: it stays grey on
  // a refresh that shows the agent idle with the old block, and on one that shows it working, and
  // clears once the agent is idle again (or its block changed).
  const sid = '00000000-0000-4000-8000-000000000201';
  const served = (state, tail) => { const d = structuredClone(fixture); const c = d.columns[0].cards[0]; c.state = state; c.tail = tail; return d; };
  const refresh = async v => { variant = v; await page.evaluate(() => new Promise(r => setTimeout(r, 20)).then(() => SB.refresh())); };
  const submit = () => page.evaluate(id => { SB.markSubmitted(SB.card(id)); SB.render(); }, sid);
  const dimmed = () => page.locator('.card.submitted').count();
  await refresh(served('idle', { hash: 'old', kind: 'verdict', title: 'Verdict', text: 'x' }));
  await submit();
  assert.equal(await dimmed(), 1);
  await refresh(served('idle', { hash: 'old', kind: 'verdict', title: 'Verdict', text: 'x' }));
  assert.equal(await dimmed(), 1, 'still idle with the old block: nothing to act on yet');
  await refresh(served('working', { hash: 'old', kind: 'verdict', title: 'Verdict', text: 'x' }));
  assert.equal(await dimmed(), 1, 'working: still waiting on the agent');
  await refresh(served('idle', { hash: 'old', kind: 'verdict', title: 'Verdict', text: 'x' }));
  assert.equal(await dimmed(), 0, 'idle again after working: actionable');
  await submit();
  await refresh(served('idle', { hash: 'new', kind: 'verdict', title: 'Verdict', text: 'y' }));
  assert.equal(await dimmed(), 0, 'a changed block is actionable even if working was never seen');
  variant = null;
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
