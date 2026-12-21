// The Chat tab (/chat) against routed /api/board, /api/chat and /api/action fixtures: the three
// columns, the rail, the pane following the surfaced card despite a board filter that hides it,
// pairwise picks, advancing after a dry-run Send, the composer, unsent work, and the narrow layout.
// Run by check_ui.cjs, or alone: BOARD_URL=http://127.0.0.1:8426/ node tests/check_chat.cjs (under
// bin/playwright-lock, against a dry-run server). CHAT_SHOTS=<dir> also saves screenshots there.
const assert = require('node:assert/strict');
const ID = (n) => '00000000-0000-4000-8000-0000000004' + n;
const [A, B, CC, D, E, W, Z] = ['01', '02', '03', '04', '05', '06', '07'].map(ID);
const shoot = (page, name) => process.env.CHAT_SHOTS && page.screenshot({ path: `${process.env.CHAT_SHOTS}/${name}.png` });

async function checkChat(page) {
  const errors = [];
  const onError = (e) => errors.push(e.message);
  page.on('pageerror', onError);
  await page.unroute('**/api/board');
  await page.unroute('**/api/refresh');
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(new URL('/', page.url()).toString());
  await page.waitForFunction(() => window.SB?.data);
  assert(await page.evaluate(() => SB.data.dryRun), 'refuse to test actions on a live server');
  const fixture = await page.evaluate(([A, B, CC, D, E, W, Z]) => {
    const d = structuredClone(SB.data);
    const now = Date.now() / 1000;
    const card = (id, name, project, host, extra) => Object.assign({ id, name, project, host, repo: 'acme/' + project, branch: 'jake/' + id.slice(-2),
      kind: 'session', agent: 'claude', state: 'idle', glyph: '🤷', local: true, role: 'worker', column: 'pr_open', needs_jake: ['decisions pending'],
      actions: ['focus', 'send', 'reply'], chips: [[project, 'm']], terminals: [], ws_terminals: [], targets: [], last_activity: now - 900,
      agent_hidden: false, stale: false }, extra);
    const ask = (hash, text, x, y) => ({ hash, questions: [{ text, opts: [{ letter: x, text: 'Yes, ship it', recommended: true }, { letter: y, text: 'Drop it' }] }] });
    const cards = [
      card(A, '🤷 export-drawer <img src=x onerror=alert(1)>', 'woodrow', 'jake1', { decisions: ask('a1', 'Ship the export drawer?', 'A', 'B') }),
      card(B, '🤷 usage-metering', 'api', 'jake1', { decisions: ask('b1', 'Backfill the old rows?', 'C', 'D') }),
      card(CC, '⬜ design-tokens', 'folio-platform', 'jake1', { needs_jake: [], glyph: '⬜', tail: { kind: 'next', title: 'Next', text: '1. Publish the package', hash: 'n1' } }),
      card(D, '🟢 nightly-sweep', 'ai-tools', 'jake1', { needs_jake: [], glyph: '🟢', state: 'working' }),
      card(E, '🤷 offline-work', 'woodrow', 'JMIV', { local: false }),
      card(W, '🏁 changelog', 'woodrow', 'jake1', { needs_jake: [], glyph: '🏁' }),
      card(Z, '🤷 snoozed-spike', 'api', 'jake1', { snoozed: { until: now + 3600, column: 'pr_open' } }),
    ];
    d.hosts = [{ name: 'jake1', local: true, online: true, ok: true }, { name: 'JMIV', local: false, online: false, ok: false }];
    d.columns.forEach((col) => { col.cards = col.id === 'pr_open' ? cards : []; });
    d.worktrees = []; d.banners = []; d.readOnly = false; d.counts.total = cards.length;
    // Snoozed cards hidden and a board filter that hides every card on jake1: the chat must not care.
    SB.settings.set('snoozed', false);
    SB.filters.set({ hosts: new Set(), xhosts: new Set(['jake1']), q: '' });
    return d;
  }, [A, B, CC, D, E, W, Z]);
  await page.waitForTimeout(700);  // the debounced prefs POST lands

  // A stand-in for chat.py: enough of the queue to answer what the page posts.
  const posts = [];
  const why = { [A]: 'blocking a release', [B]: 'short question', [CC]: 'waiting on next' };
  const state = { seq: 1, busy: false, wants_rank: false, engine: { name: 'fake', label: 'Fake' },
    memory: [{ date: '2026-12-21', text: 'woodrow before api' }, { date: '2026-12-21', text: 'short questions first' }],
    session: { id: 's1', started_at: 1, surfaced: A, by: 'queue', focus: 'woodrow first', later: [],
      ask: { a: A, b: B, prompt: 'Which first?' },
      messages: [{ role: 'jake', text: 'woodrow first today', at: 1 },
        { role: 'agent', text: 'Start with **export-drawer**. [details](https://example.com/x) <b>bold</b>', at: 2 }],
      queue: [A, B, CC].map((id) => ({ id, why: why[id], ranked: true })) } };
  const s = state.session;
  const bump = () => { state.seq += 1; };
  const drop = (id) => { s.queue = s.queue.filter((q) => q.id !== id); if (s.surfaced === id) s.surfaced = s.queue[0]?.id || null; };
  await page.route('**/api/board', (route) => route.fulfill({ json: fixture }));
  await page.route('**/api/action', (route) => route.fulfill({ json: { ok: true, dryRun: true, commands: [], note: 'send' } }));
  await page.route('**/api/chat', (route) => {
    if (route.request().method() === 'POST') {
      const { token, ...body } = route.request().postDataJSON();
      assert(token, 'every POST carries the page token');
      posts.push(body);
      if (body.kind === 'pick') { s.surfaced = body.choose; s.ask = null; s.queue.sort((q) => (q.id === body.choose ? -1 : 0)); }
      if (body.kind === 'event' && body.type === 'jumped') { s.surfaced = body.id; s.by = 'jump'; }
      if (body.kind === 'event' && body.type === 'answered') drop(body.id);
      if (body.kind === 'event' && body.type === 'skipped') s.surfaced = s.queue.find((q) => q.id !== body.id)?.id || null;
      if (body.kind === 'event' && body.type === 'later') { drop(body.id); s.later.push(body.id); }
      if (body.kind === 'say') { s.messages.push({ role: 'jake', text: body.text, at: 3 }); state.busy = true; }
      if (body.kind === 'forget') state.memory.splice(body.index, 1);
      bump();
    }
    return route.fulfill({ json: state });
  });

  const paneName = () => page.locator('#pane .ph .pn').innerText();
  const shows = async (id, name) => {
    await page.waitForFunction((i) => SB.selected === i && !document.getElementById('pane').hidden, id);
    assert.match(await paneName(), new RegExp(name));
  };
  const poll = () => page.evaluate(() => SB.chat.poll());
  const ids = (sel) => page.locator(sel).evaluateAll((es) => es.map((e) => e.dataset.id));
  const lastPost = () => posts.at(-1);

  await page.locator('nav.board-tabs a', { hasText: 'Chat' }).click();
  await page.waitForFunction(() => window.SB?.data && window.SB.chat?.data);
  await shows(A, 'export-drawer');
  assert.equal(await page.locator('.board-tabs [aria-current]').innerText(), 'Chat');

  // Three columns at 1280: a 240px rail, the chat, the 440px pane.
  const box = async (sel) => page.locator(sel).boundingBox();
  const [rail, convo, pane] = [await box('.rail'), await box('.convo'), await box('#pane')];
  assert.equal(Math.round(rail.width), 240);
  assert.equal(Math.round(pane.width), 440);
  assert(rail.x + rail.width <= convo.x && convo.x + convo.width <= pane.x, 'rail, chat, pane, left to right');
  assert(convo.width > 300);
  for (const sel of ['#fchips', '#counts', '#search', '#layout']) assert.equal(await page.locator(sel).isVisible(), false, sel);

  // Every session on every host is in the rail, filters or not; the queue is numbered in order.
  assert.deepEqual((await ids('.rail-item')).sort(), [A, B, CC, D, E, W, Z].sort());
  assert.deepEqual(await ids('.rail-up .rail-item'), [A, B, CC]);
  assert.deepEqual(await page.locator('.rail-up .rail-n').allInnerTexts(), ['1', '2', '3']);
  assert.match(await page.locator(`.rail-item[data-id="${B}"]`).getAttribute('title'), /short question/);
  assert.match(await page.locator(`.rail-rest .rail-item[data-id="${E}"]`).innerText(), /offline/);
  assert.match(await page.locator(`.rail-rest .rail-item[data-id="${Z}"]`).innerText(), /💤/);
  assert.match(await page.locator('.chat-head').innerText(), /Focus: woodrow first/);

  // The model's reply is formatted, but no link or HTML in it (or in a card name) comes alive.
  assert.equal(await page.locator('.msg.agent strong').innerText(), 'export-drawer');
  assert.equal(await page.locator('.messages a, .messages b, .rail img, #pane img').count(), 0);

  if (process.env.CHAT_SHOTS) await shots(page, process.env.CHAT_SHOTS);

  // A snoozed card is never queued, but Jake can still open it from the rail.
  await page.locator(`.rail-item[data-id="${Z}"]`).click();
  await shows(Z, 'snoozed-spike');
  await shoot(page, 'chat-snoozed-open');
  await page.locator(`.rail-item[data-id="${A}"]`).click();
  await shows(A, 'export-drawer');

  // A pairwise click posts the pick and opens that pane.
  await page.locator(`.pair .pick[data-id="${B}"]`).click();
  await shows(B, 'usage-metering');
  assert.deepEqual(lastPost(), { kind: 'pick', choose: B, over: A });
  assert.equal(await page.locator('.pair').isVisible(), false);

  // A dry-run Send advances to the next card in the queue.
  await page.keyboard.press('C');
  assert.deepEqual(await page.evaluate((i) => SB.picks[i].sel[0], B), ['C']);
  await page.locator('#pane .sendbar .btn.primary').click();
  await shows(A, 'export-drawer');
  assert.deepEqual(lastPost(), { kind: 'event', type: 'answered', id: B });
  assert.deepEqual(await ids('.rail-up .rail-item'), [A, CC]);

  // Typing in the composer picks no letter and moves no card, even across a busy flip.
  const input = page.locator('#chat-input');
  await input.click();
  const handle = await input.elementHandle();
  await page.keyboard.type('a b AB /');
  state.busy = true; bump(); await poll();
  await page.waitForSelector('.msg.thinking');
  await page.keyboard.type('a');
  state.busy = false; bump(); await poll();
  await page.waitForSelector('.msg.thinking', { state: 'detached' });
  await page.keyboard.press('ArrowUp');
  assert(await handle.evaluate((e) => e.isConnected && e === document.activeElement), 'the composer is never replaced');
  assert.equal(await input.inputValue(), 'a b AB /a');
  assert.deepEqual(await page.evaluate((i) => SB.picks[i]?.sel || {}, A), {});
  await shows(A, 'export-drawer');
  const before = posts.length;
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => !document.getElementById('chat-input').value);
  assert.deepEqual(posts.slice(before), [{ kind: 'say', text: 'a b AB /a' }]);
  state.busy = false; bump(); await poll();

  // A result that would swap the pane waits while the open card holds unsent work.
  await page.locator('#pane #reply-text').fill('half-typed answer');
  await input.click();
  s.surfaced = CC; bump(); await poll();
  await page.locator('.chat-open', { hasText: 'Up next: ' }).waitFor();
  await shows(A, 'export-drawer');
  await page.locator('.chat-open').click();
  await shows(CC, 'design-tokens');
  assert.deepEqual(lastPost(), { kind: 'event', type: 'jumped', id: CC });
  await page.evaluate((i) => { delete SB.pane.drafts[i]; SB.pane.persist(); }, A);

  // Esc leaves the pane and the board's filters alone; × skips; Later puts it off.
  await page.locator('.rail-item[data-id="' + A + '"]').click();
  await shows(A, 'export-drawer');
  const posted = posts.length;
  await page.keyboard.press('Escape');
  assert.equal(posts.length, posted);
  await shows(A, 'export-drawer');
  await page.getByRole('button', { name: 'Skip this card' }).click();
  await shows(CC, 'design-tokens');
  assert.deepEqual(lastPost(), { kind: 'event', type: 'skipped', id: A });
  await page.locator('#pane .btn', { hasText: 'Later' }).click();
  await shows(A, 'export-drawer');
  assert.deepEqual(lastPost(), { kind: 'event', type: 'later', id: CC });
  assert.deepEqual(await ids('.rail-later .rail-item'), [CC]);
  await shoot(page, 'chat-later');

  // The memory fold lists what it learned, and × forgets one.
  await page.locator('.memory > summary').click();
  await shoot(page, 'chat-memory');
  await page.getByRole('button', { name: 'Forget: woodrow before api' }).click();
  await page.waitForFunction(() => document.querySelectorAll('.memory-list li').length === 1);
  assert.deepEqual(lastPost(), { kind: 'forget', index: 0, text: 'woodrow before api' });
  await page.locator('.memory > summary').click();

  // 460px: the rail is a strip of Up next chips and the pane lies over the chat until put away.
  await page.setViewportSize({ width: 460, height: 900 });
  assert.equal(await page.locator('.rail-rest').isVisible(), false);
  assert.equal(await page.locator('.rail-later').isVisible(), false);
  assert.equal(await page.locator('.rail-up .rail-list').evaluate((e) => getComputedStyle(e).flexDirection), 'row');
  assert.equal(await page.locator('#pane').evaluate((e) => getComputedStyle(e).position), 'fixed');
  await page.locator('#pane .to-chat').click();
  assert.equal(await page.locator('#pane').isVisible(), false);
  assert(await input.isVisible());
  await page.locator('body').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('A');
  assert.deepEqual(await page.evaluate((i) => SB.picks[i]?.sel || {}, A), {}, 'no letter lands on a hidden pane');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no sideways scroll');
  await page.locator('.chat-open', { hasText: 'Open ' }).click();
  assert(await page.locator('#pane').isVisible());
  await page.locator('#pane .to-chat').click();
  await input.fill('api next');
  await input.press('Enter');
  await page.waitForSelector('.msg.thinking');
  assert.equal(await page.locator('#pane').isVisible(), false, 'the chat stays up while it answers');

  // With no chat state (the request fails), the rail still opens a pane and × closes it.
  await page.unroute('**/api/chat');
  await page.route('**/api/chat', (route) => route.fulfill({ status: 500, json: { error: 'chat is down' } }));
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.reload();
  await page.locator('.chat-note .note', { hasText: 'chat is down' }).waitFor();
  await page.waitForFunction(() => /Couldn't load the chat/.test(document.querySelector('.messages').textContent));
  assert.match(await page.locator('.rail-up').innerText(), /Queue not loaded/);
  await shoot(page, 'chat-error');
  await page.locator(`.rail-item[data-id="${CC}"]`).click();
  await shows(CC, 'design-tokens');
  assert.equal(await page.locator('#pane .btn', { hasText: /^(Skip|Later)$/ }).count(), 0);
  await page.getByRole('button', { name: 'Skip this card' }).click();
  await page.locator('#pane').waitFor({ state: 'hidden' });

  // The board is as it was: its own filter, no chat controls, and Close still closes.
  await page.unroute('**/api/chat');
  await page.unroute('**/api/action');
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(new URL('/', page.url()).toString());
  await page.waitForFunction(() => window.SB?.data);
  assert.equal(await page.evaluate(() => SB.chat.on), false);
  assert(await page.evaluate(() => SB.filters.xhosts.has('jake1')), 'the chat left the board filter alone');
  assert.equal(await page.locator('.chatroot').count(), 0);
  // chat.css loads here too: none of its rules may match anything on the board.
  const leaked = await page.evaluate(() => {
    const walk = (rules) => [...rules].flatMap((r) => (r.cssRules ? walk(r.cssRules) : [r.selectorText]));
    const sheet = [...document.styleSheets].find((s) => /chat\.css$/.test(s.href || ''));
    return walk(sheet.cssRules).filter((sel) => document.querySelector(sel));
  });
  assert.deepEqual(leaked, []);
  await page.evaluate(() => SB.filters.clear());
  await page.locator('.card').first().click();
  assert.equal(await page.locator('#pane .to-chat, #pane [aria-label="Skip this card"]').count(), 0);
  await page.getByRole('button', { name: 'Close', exact: true }).click();
  await page.waitForTimeout(700);
  await page.unroute('**/api/board');
  await page.goto(new URL('/productivity', page.url()).toString());
  assert.equal(await page.locator('.board-tabs a', { hasText: 'Chat' }).getAttribute('href'), 'chat');
  await shoot(page, 'productivity-nav');
  await page.goto(new URL('/', page.url()).toString());
  await page.waitForFunction(() => window.SB?.data);
  page.off('pageerror', onError);
  assert.deepEqual(errors, []);
}

// Wide and narrow, light and dark, of the populated queue with the pairwise question showing.
async function shots(page, dir) {
  require('node:fs').mkdirSync(dir, { recursive: true });
  const size = page.viewportSize();
  await page.emulateMedia({ reducedMotion: 'reduce' });  // the pane slides in: shoot it in place
  for (const theme of ['light', 'dark']) {
    await page.evaluate((t) => document.documentElement.setAttribute('data-theme', t), theme);
    for (const [name, width] of [['wide', 1280], ['medium', 900], ['narrow', 460]]) {
      await page.setViewportSize({ width, height: 900 });
      if (width >= 720) await page.screenshot({ path: `${dir}/chat-${name}-${theme}.png` });
      else {  // the pane over the chat, then put away
        await page.screenshot({ path: `${dir}/chat-${name}-pane-${theme}.png` });
        await page.locator('#pane .to-chat').click();
        await page.screenshot({ path: `${dir}/chat-${name}-${theme}.png` });
        await page.locator('.chat-open').click();
      }
    }
  }
  await page.evaluate(() => document.documentElement.removeAttribute('data-theme'));
  await page.emulateMedia({ reducedMotion: null });
  await page.setViewportSize(size);
}

module.exports = checkChat;

if (require.main === module) {
  const { chromium } = require('playwright');
  (async () => {
    const browser = await chromium.launch({ headless: true });
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.goto(process.env.BOARD_URL || 'http://127.0.0.1:8426/');
      await page.waitForFunction(() => window.SB?.data);
      await checkChat(page);
      console.log('PASS: Chat tab');
    } finally { await browser.close(); }
  })().catch((e) => { console.error(e); process.exitCode = 1; });
}
