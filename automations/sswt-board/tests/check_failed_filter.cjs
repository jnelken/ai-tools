// Deterministic failures, unrelated CI failures, and long card content. Reuses the locked browser.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const fixture = await page.evaluate(() => {
    const data = structuredClone(SB.data), sample = structuredClone(SB.cards()[0]);
    const target = (id, repo) => ({ id, kind: 'git_worktree', worktree_kind: 'git_worktree',
      name: 'demo', branch: 'demo', repo, column: 'pr_open', actions: [] });
    const t1 = target('00000000-0000-4000-8000-000000000111', 'acme/woodrow');
    const t2 = target('00000000-0000-4000-8000-000000000112', 'acme/api');
    const supa = Object.assign({}, sample, {
      id: '00000000-0000-4000-8000-000000000101', kind: 'session', role: 'orchestrator',
      name: 'workflows-supademo: coordinate the next demonstration across workflow records, tasks, review workspaces and the rollout plan',
      turn_failed: true, needs_jake: ['turn failed', 'decisions pending'], project: 'woodrow', host: 'jake1',
      column: 'orchestrating', workspace: { type: 'local', name: 'local' }, targets: [t1, t2],
      worktree_id: null, pr: null, branch: '', manual: null, actions: ['focus'],
      decisions: { hash: 'fixture', questions: [{ text: 'Should we record the workflow demonstration now, or wait until the record detail changes and the task review flow are ready so that the walkthrough shows the complete experience?', opts: [] }] },
    });
    const worker = Object.assign({}, supa, { id: '00000000-0000-4000-8000-000000000102',
      name: 'failed worker', role: 'worker', column: 'pr_open', targets: [t1], worktree_id: t1.id, decisions: null });
    const ci = Object.assign({}, worker, { id: '00000000-0000-4000-8000-000000000103',
      name: 'CI failure only', host: 'jake2', turn_failed: false, needs_jake: ['changes requested'],
      pr: { state: 'OPEN', checks: 'fail', number: 95 } });
    data.columns.forEach(col => { col.cards = [supa, worker, ci].filter(c => c.column === col.id); });
    data.worktrees = [t1, t2].map(t => Object.assign({}, t, { kind: 'worktree' }));
    return data;
  });
  // An earlier check leaves Group by worktree on in the server's prefs; this one starts ungrouped.
  await page.evaluate(() => SB.settings.set('group', false));
  await page.waitForTimeout(700); // the debounced POST to api/prefs lands
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: fixture }));
  const url = new URL(page.url());
  url.search = '?group=0&q=';
  await page.goto(url.toString());
  await page.waitForFunction(() => SB.data && SB.cards().length === 3);
  const failed = page.getByRole('button', { name: /^\d+ failed turns?(, (in|ex)cluded)?$/ });
  assert.equal(await failed.innerText(), '2 failed turns');
  await failed.click();
  assert.equal(await page.locator('.card').count(), 2);
  assert.equal(await page.locator('.card[data-id$="103"]').count(), 0, 'CI failure is not a failed turn');
  assert.equal(new URL(page.url()).searchParams.get('failed'), '1');
  await page.reload();
  await page.waitForFunction(() => SB.data && SB.filters.failed);
  assert.equal(await page.locator('.card').count(), 2);
  assert(await page.evaluate(() => SB.prefs.values.filters.failed));
  await page.waitForTimeout(700); // the debounced POST to api/prefs lands
  await page.evaluate(() => { history.replaceState(null, '', location.pathname); localStorage.clear(); localStorage.setItem('sswt-board-filters-open', '1'); }); // the server remembers, not the browser (the pills stay unfolded at 460)
  await page.reload();
  await page.waitForFunction(() => SB.data && SB.filters.failed);
  const remote = page.locator('#fchips .fchip', { hasText: 'jake2' });
  await remote.click();
  assert.equal(await page.locator('.card').count(), 0, 'failed turns compose with host filtering');
  await remote.click();
  assert.equal(await remote.getAttribute('data-state'), 'not', 'second click excludes the host');
  assert.equal(new URL(page.url()).searchParams.get('xhost'), 'jake2');
  assert(await page.locator('.card').count() > 0, 'excluding jake2 keeps the other hosts');
  await remote.click();
  assert.equal(await remote.getAttribute('data-state'), 'off', 'third click clears it');
  assert.equal(new URL(page.url()).searchParams.has('xhost'), false);

  async function wrapped() {
    const dimensions = await page.locator('.card[data-id$="101"]').first().evaluate(card => {
      const name = card.querySelector('.name'), q = card.querySelector('.qt'), footer = card.querySelector('.card-meta');
      const text = el => ({ height: el.getBoundingClientRect().height, line: parseFloat(getComputedStyle(el).lineHeight),
        fits: el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1 });
      return { name: text(name), question: text(q), footerBelow: footer.getBoundingClientRect().top >= q.getBoundingClientRect().bottom,
        headerHasMetadata: !!card.querySelector('.l1 .status, .l1 .age'),
        footerHasMetadata: !!footer.querySelector('.status') && !!footer.querySelector('.age') };
    });
    for (const t of [dimensions.name, dimensions.question]) {
      assert(t.fits, 'full text fits without clipping or ellipsis');
      assert(t.height > t.line * 1.5, 'long text wraps onto multiple lines');
    }
    assert(dimensions.footerBelow && dimensions.footerHasMetadata && !dimensions.headerHasMetadata);
  }
  await page.setViewportSize({ width: 460, height: 900 });
  await page.getByRole('button', { name: 'Rows', exact: true }).click();
  await wrapped();
  await page.screenshot({ path: '/tmp/sswt-failed-turns-rows.png', fullPage: true });
  await page.getByRole('button', { name: 'Columns', exact: true }).click();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await wrapped();
  await page.screenshot({ path: '/tmp/sswt-failed-turns-columns.png', fullPage: true });
  await page.getByRole('button', { name: 'Rows', exact: true }).click();
  await page.getByRole('button', { name: 'More settings', exact: true }).click();
  await page.getByLabel('Group by worktree', { exact: true }).check();
  await page.getByRole('button', { name: 'More settings', exact: true }).click();
  assert.equal(await page.locator('.card').count(), 3, 'shared orchestrator appears in both target groups');
  assert.equal(await failed.innerText(), '2 failed turns', 'count unique sessions, not group placements');
  await page.setViewportSize({ width: 460, height: 900 });
  await wrapped();
  await page.locator('#fchips').getByRole('button', { name: 'Clear', exact: true }).click();
  assert.equal(await failed.getAttribute('aria-pressed'), 'false');
  assert.equal(new URL(page.url()).searchParams.has('failed'), false);
  await failed.click();
  fixture.columns.forEach(col => col.cards.forEach(c => { c.turn_failed = false; }));
  await page.evaluate(() => SB.refresh());
  assert.equal(await page.locator('.card').count(), 0);
  assert.equal(await failed.innerText(), '0 failed turns');
  assert.equal(await failed.getAttribute('aria-pressed'), 'true');
  await failed.click();
  assert(await page.locator('.card').count() > 0, 'excluding failed turns shows everything once none fail');
  await page.getByRole('button', { name: '0 failed turns, excluded', exact: true }).click();
  assert(await page.locator('.card').count() > 0, 'can leave the filter after all failures clear');
  assert.equal(await failed.count(), 0);
};
