// Agent tag and family / model filter chips, and the shown/total count in the filter row. Reuses the locked
// browser; routes its own fixture (a claude opus card, a claude sonnet card, a codex astra card, a card with no
// model and a vacant worktree) so it doesn't depend on which agents happen to be running.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const fixture = await page.evaluate(() => {
    const d = structuredClone(SB.data), sample = structuredClone(SB.cards().find(c => c.kind === 'session') || SB.cards()[0]);
    const mk = (n, family, model, raw) => Object.assign({}, sample, { id: '00000000-0000-4000-8000-0000000002' + n, name: 'agent-' + n, kind: 'session',
      agent_family: family, agent_model: model, agent_model_raw: raw, needs_jake: [], decisions: null, ask_user: null });
    const cards = [mk('01', 'claude', 'opus', 'claude-opus-5-5'), mk('02', 'claude', 'sonnet', 'claude-sonnet-5-5'), mk('03', 'codex', 'astra', 'gpt-6.3-astra'),
      mk('04', 'claude', null, null), Object.assign(mk('05', null, null, null), { kind: 'worktree' })];
    d.columns.forEach(col => { col.cards = []; });
    d.columns[0].cards = cards;
    d.counts.total = cards.length;
    return d;
  });
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: fixture }));
  await page.setViewportSize({ width: 460, height: 900 });
  await page.evaluate(() => { localStorage.setItem('sswt-board-filters-open', '1'); SB.filters.open = true; SB.filters.clear(); SB.order.reset(); });
  await page.evaluate(() => SB.refresh());
  await page.waitForFunction(() => SB.base.length === 5);
  // the tag: model name only, family and raw id in the title; none without a model
  const tags = await page.evaluate(() => [...document.querySelectorAll('.card')].map(c => { const t = c.querySelector('.chip.agent'); return t && [t.textContent, t.title]; }));
  assert.deepEqual(tags.filter(Boolean), [['opus', 'claude · opus (claude-opus-5-5)'], ['sonnet', 'claude · sonnet (claude-sonnet-5-5)'], ['astra', 'codex · astra (gpt-6.3-astra)']]);
  assert.equal(tags.filter(t => !t).length, 2, 'no tag without a known model');
  // the chips: the families and models present, numbered per group
  const keys = await page.evaluate(() => [...document.querySelectorAll('#fchips .fchip')].map(b => b.dataset.k).filter(k => /^(family|model):/.test(k)));
  assert.deepEqual(keys, ['family:claude', 'family:codex', 'model:opus', 'model:sonnet', 'model:astra']);
  // include > exclude > off, with the URL and the server pref following
  const chip = k => page.locator(`#fchips .fchip[data-k="${k}"]`);
  await chip('model:opus').click();
  assert.equal(await chip('model:opus').getAttribute('data-state'), 'on');
  assert.deepEqual(await page.evaluate(() => SB.view.flatMap(c => c.cards.map(x => x.name))), ['agent-01']);
  assert.equal(new URL(page.url()).searchParams.get('model'), 'opus');
  assert.equal((await page.locator('#fchips .fcount').innerText()).trim().split(/\s/)[0], '1/5');
  await chip('model:opus').click();
  assert.equal(new URL(page.url()).searchParams.get('xmodel'), 'opus');
  assert.deepEqual(await page.evaluate(() => SB.view.flatMap(c => c.cards.map(x => x.name)).sort()), ['agent-02', 'agent-03', 'agent-04', 'agent-05']);
  await chip('family:codex').click();
  assert.deepEqual(await page.evaluate(() => SB.view.flatMap(c => c.cards.map(x => x.name))), ['agent-03']);
  // folded: only the active chips and the count stay in the row
  await page.evaluate(() => { SB.filters.open = false; SB.filters.renderChips(); });
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('#fchips .fchip')].map(b => b.dataset.k)), ['ftoggle', 'family:codex', 'model:opus']);
  assert(await page.locator('#fchips .fcount').isVisible());
  assert.equal(await page.evaluate(() => document.querySelector('#counts [title="Shown of all workspaces"]')), null, 'the shown count left the header');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'no sideways scroll at 460');
  // a reload restores it from the URL
  await page.reload();
  await page.waitForFunction(() => SB.data);
  assert.equal(await page.evaluate(() => [...SB.filters.families].join() + '|' + [...SB.filters.xmodels].join()), 'codex|opus');
  await page.evaluate(() => SB.filters.clear());
  await page.unroute('**/api/board');
};
