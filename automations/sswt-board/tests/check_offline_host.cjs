// An offline host has no banner: its filter pill is struck through, aria-disabled and inert (it stays in the compact chip row),
// its cards' reply UI shows why it is off, and it all comes back when the host does. Reuses the locked browser and routes its own fixture.
const assert = require('node:assert/strict');
module.exports = async function (page) {
  const base = await page.evaluate(() => {
    const d = structuredClone(SB.data), sample = structuredClone(SB.cards().find(c => c.kind === 'session') || SB.cards()[0]);
    const mk = (n, host) => Object.assign({}, sample, { id: '00000000-0000-4000-8000-0000000003' + n, name: 'off-' + n, kind: 'session', host,
      needs_jake: [], ask_user: null, tail: null, sections: null, state: 'idle', actions: ['focus', 'reply', 'send'],
      decisions: { hash: 'offh' + n, questions: [{ text: 'Ship?', opts: [{ letter: 'A', text: 'Yes' }, { letter: 'B', text: 'No' }] }] } });
    d.hosts = [{ name: 'jake1', local: true, online: true, ok: true }, { name: 'JMIV', local: false, online: false, ok: false }];
    d.banners = [{ kind: 'host', host: 'JMIV', error: 'offline' }];
    const cards = [mk('01', 'jake1'), mk('02', 'JMIV')];
    d.columns.forEach(col => { col.cards = []; });
    d.columns[0].cards = cards;
    d.worktrees = []; d.counts.total = cards.length; d.readOnly = false;
    return d;
  });
  let variant = base;
  await page.unroute('**/api/board');
  await page.route('**/api/board', route => route.fulfill({ json: variant }));
  const load = async (v) => { variant = v; await page.evaluate(() => SB.refresh()); await page.waitForTimeout(100); };
  // undefined fields drop out of the JSON: a host with no status
  const withHost = (patch) => { const v = structuredClone(base); Object.assign(v.hosts[1], patch); return v; };
  await page.setViewportSize({ width: 460, height: 900 });
  await page.evaluate(() => { localStorage.setItem('sswt-board-filters-open', '0'); SB.filters.open = false; SB.filters.clear(); SB.order.reset(); SB.selected = null; });
  await load(base);
  const pill = page.locator('#fchips .fchip[data-k="host:JMIV"]');
  const ok = page.locator('#fchips .fchip[data-k="host:jake1"]');

  // Compact mode: only the offline host's pill shows (it replaces the banner), struck through, muted and inert.
  assert.equal(await ok.count(), 0, 'an online, unused host stays folded away');
  assert.equal(await pill.count(), 1, 'the offline pill shows even in the compact row');
  assert.equal(await pill.getAttribute('aria-disabled'), 'true');
  assert.match(await pill.evaluate(e => getComputedStyle(e).textDecorationLine), /line-through/);
  assert.match(await pill.getAttribute('title'), /JMIV is offline.*last known cards.*replies can't be sent/);
  assert.equal(await pill.getAttribute('aria-label'), 'JMIV, offline');
  assert.equal(await page.locator('#banners .banner', { hasText: 'JMIV' }).count(), 0, 'no offline banner');
  assert.match(await page.locator('#hosts').innerText(), /JMIV/, 'the header dot stays');
  assert.match(await page.locator('#hosts > span', { hasText: 'JMIV' }).evaluate(e => getComputedStyle(e).textDecorationLine), /line-through/);
  assert.equal(await page.locator('.card').count(), 2, 'its last known cards still show');
  await pill.click({ force: true });
  await pill.press('Enter');
  assert.equal(await pill.getAttribute('data-state'), 'off', 'clicking an offline pill does nothing');
  assert.equal(await page.evaluate(() => SB.filters.active()), false);
  assert.equal(await page.locator('.fclear', { hasText: 'Clear' }).count(), 0);

  // Online host pills still cycle; "Show all filters" lists every host and the counts hold.
  await page.locator('[data-k="ftoggle"]').click();
  await ok.click();
  assert.equal(await ok.getAttribute('data-state'), 'on');
  assert.equal(await page.locator('.card').count(), 1);
  assert.match(await page.locator('.fcount').innerText(), /^1\/2/);
  await page.locator('.fclear', { hasText: 'Clear' }).click();
  await page.locator('[data-k="ftoggle"]').click();

  // A filter already on the offline host keeps its state and applies; Clear resets it.
  await page.evaluate(() => SB.filters.set({ hosts: new Set(['JMIV']) }));
  assert.equal(await pill.getAttribute('data-state'), 'on');
  assert.equal(await pill.getAttribute('aria-label'), 'JMIV, offline, included');
  assert.match(await pill.getAttribute('title'), /Clear resets it/);
  assert.equal(await page.locator('.card').count(), 1);
  await pill.click({ force: true });
  assert.equal(await pill.getAttribute('data-state'), 'on', 'the pill cannot be clicked off');
  await page.locator('.fclear', { hasText: 'Clear' }).click();
  assert.equal(await pill.getAttribute('data-state'), 'off');
  assert.equal(await page.locator('.card').count(), 2);
  await page.evaluate(() => SB.filters.set({ xhosts: new Set(['JMIV']) }));
  assert.equal(await pill.getAttribute('aria-label'), 'JMIV, offline, excluded');
  assert.equal(await page.locator('.card').count(), 1);
  await page.locator('.fclear', { hasText: 'Clear' }).click();

  // Its card: reply, letters, go and Focus are off with the reason; an online host's card is untouched.
  const lock = () => page.evaluate((id) => { SB.selected = id; SB.render(); const p = document.getElementById('pane');
    return { reply: p.querySelector('#reply-text').disabled, send: [...p.querySelectorAll('.sendbar .btn')].every(b => b.disabled),
      opts: [...p.querySelectorAll('.opt')].every(o => o.getAttribute('aria-disabled') === 'true'),
      focus: document.querySelector(`.card[data-id="${id}"] [data-act="focus"]`).disabled, text: p.innerText }; }, id);
  var id = '00000000-0000-4000-8000-000000000302';
  const off = await lock();
  assert(off.reply && off.send && off.opts && off.focus);
  assert.match(off.text, /JMIV is offline: replies can't be sent/);
  await page.keyboard.press('B');
  assert.deepEqual(await page.evaluate((i) => SB.picks[i]?.sel || {}, id), {}, 'a typed letter picks nothing');
  id = '00000000-0000-4000-8000-000000000301';
  const on = await lock();
  assert(!on.reply && !on.send && !on.opts && !on.focus);
  assert.doesNotMatch(on.text, /offline/);

  // Back online: the pill works again without a reload, and the card too. An unknown status counts as usable.
  for (const patch of [{ online: true, ok: true }, { online: undefined, ok: undefined }]) {
    await page.evaluate(() => SB.pane.close());  // the pane covers the chip row at 460
    await load(withHost(patch));
    await page.locator('[data-k="ftoggle"]').click();
    const back = page.locator('#fchips .fchip[data-k="host:JMIV"]');
    assert.equal(await back.getAttribute('aria-disabled'), null);
    assert.doesNotMatch(await back.evaluate(e => getComputedStyle(e).textDecorationLine), /line-through/);
    await back.click();
    assert.equal(await back.getAttribute('data-state'), 'on');
    await page.locator('.fclear', { hasText: 'Clear' }).click();
    await page.locator('[data-k="ftoggle"]').click();
    id = '00000000-0000-4000-8000-000000000302';
    assert(!(await lock()).reply);
  }
  // An online host that fails still gets its banner (the stale-data dot and the error are not in the pill).
  await load(Object.assign(withHost({ online: true, ok: false }), { banners: [{ kind: 'host', host: 'JMIV', error: 'timed out' }] }));
  assert.match(await page.locator('#banners').innerText(), /Host JMIV: timed out/);
  await page.evaluate(() => { SB.selected = null; SB.filters.clear(); });
};
