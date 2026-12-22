// Run against serve.py with SSWT_BOARD_DRY_RUN=1, under bin/playwright-lock.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const checkFailedFilter = require('./check_failed_filter.cjs');
const checkMarks = require('./check_marks.cjs');
const checkOrder = require('./check_order.cjs');
const checkSort = require('./check_sort.cjs');
const checkRefresh = require('./check_refresh.cjs');
const checkHygiene = require('./check_hygiene.cjs');
const checkAgent = require('./check_agent.cjs');
const checkOfflineHost = require('./check_offline_host.cjs');
const checkChat = require('./check_chat.cjs');
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 460, height: 900 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(process.env.BOARD_URL || 'http://127.0.0.1:8426/');
    await page.waitForFunction(() => window.SB?.data);
    assert(await page.evaluate(() => SB.data.dryRun), 'refuse to test actions on a live server');
    // Filters, pill order and display prefs persist on the (dry-run) server between runs: start from defaults.
    await page.evaluate(() => {
      localStorage.setItem('sswt-board-filters-open', '1'); SB.filters.open = true;  // pills unfolded at 460
      SB.filters.clear(); SB.order.reset(); SB.priority.set('stage'); SB.prefs.setDisplay('theme', 'auto');
      for (const [k, v] of Object.entries({ agentwt: false, vacant: true, group: false, snoozed: false })) SB.settings.set(k, v);
    });
    await page.waitForTimeout(700);
    await page.getByRole('button', { name: 'Rows', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('.card').length > 0);
    const counts = await page.evaluate(() => ({ api: SB.base.length, dom: document.querySelectorAll('.card').length }));
    assert.equal(counts.dom, counts.api);
    await page.getByRole('button', { name: 'More settings', exact: true }).click();
    const vacant = page.getByLabel('Show worktrees without a session', { exact: true });
    assert(await vacant.isChecked());
    await vacant.uncheck();
    assert(await page.evaluate(() => SB.base.every(c => c.kind === 'session')));
    await vacant.check();
    await page.getByRole('button', { name: 'More settings', exact: true }).click();
    const supa = page.locator('.card').filter({ hasText: 'workflows-supademo' }).first();
    if (await supa.count()) {
      assert.match(await supa.innerText(), /turn failed/);
      assert.equal(await supa.evaluate(e => e.closest('.lane').dataset.col), 'orchestrating');
    }
    // Facts (folded by default; its content is still in the DOM) list host > workspace > tabs; the card's own tab says "(this session)"; no Tabs sections.
    const sess = await page.evaluate(() => { const c = SB.cards().find(x => x.kind === 'session' && (x.ws_terminals || []).length > 1);
      if (!c) return null; SB.selected = c.id; SB.pane.render(); const p = document.getElementById('pane');
      return { heads: [...p.querySelectorAll('h3')].map(h => h.textContent), tabs: p.querySelectorAll('.where .l2').length,
        want: c.ws_terminals.length, self: [...p.querySelectorAll('.where .l2')].filter(t => t.textContent.includes('(this session)')).length };
    });
    if (sess) {
      assert(!sess.heads.some(h => /tabs/i.test(h)));
      assert.equal(sess.tabs, sess.want);
      assert.equal(sess.self, 1);
    }
    assert(await page.evaluate(() => { SB.selected = SB.cards().find(x => x.kind === 'worktree').id; SB.pane.render();
      return !document.querySelector('#pane .where .l2') && ![...document.querySelectorAll('#pane h3')].some(h => /tabs/i.test(h.textContent)); }));
    // Actions sit right under the title with no "Actions" header, right-aligned; the workspace tree follows the facts rows.
    const layout = await page.evaluate(() => { const c = SB.cards().find(x => (x.actions || []).includes('focus')); if (!c) return null;
      SB.selected = c.id; SB.pane.render(); const p = document.getElementById('pane'); const kids = [...p.children];
      const acts = p.querySelector('.acts'), btn = acts.querySelector('.btn');
      return { second: kids[1] === acts, noHeader: ![...p.querySelectorAll('h3')].some(h => h.textContent === 'Actions'),
        right: getComputedStyle(acts).justifyContent, named: !!btn.getAttribute('aria-label'),
        treeAfterRows: !!p.querySelector('.kv + .where') }; });
    if (layout) { assert(layout.second && layout.noHeader && layout.named && layout.treeAfterRows); assert.equal(layout.right, 'flex-end'); }
    await page.evaluate(() => { SB.selected = null; SB.pane.render(); });
    // The reply's sections show as Notes, Verdict, Next, Decisions with a one-line snippet each; only the last is open.
    const secs = await page.evaluate(() => {
      const c = SB.cards().find(x => x.kind === 'session');
      const keep = { sections: c.sections, decisions: c.decisions, tail: c.tail };
      c.sections = [{ kind: 'next', title: 'Next', text: '1. Close the tab\n2. Push' }, { kind: 'notes', title: 'Notes', text: '- A very long first surprise line' }, { kind: 'verdict', title: 'Verdict', text: 'It worked.' }];
      c.decisions = { hash: 'secs', questions: [{ text: 'Ship it?', opts: [{ letter: 'A', text: 'Yes', recommended: true }, { letter: 'B', text: 'Drop it' }] }] }; c.tail = null;
      SB.sections.state = {}; SB.selected = c.id; SB.pane.render();
      const ds = [...document.querySelectorAll('#pane .sec:not(.facts):not(.attribution)')];  // Facts and Attribution are folds too, tested elsewhere
      const out = { order: ds.map(d => d.querySelector('.st').textContent), open: ds.map(d => d.open), snip: ds.map(d => d.querySelector('.snip').textContent),
        opts: document.querySelectorAll('#pane .sec.decisions .opt').length };
      ds[0].open = true;  // a click on a fold opens it and keeps the last open
      return new Promise(r => setTimeout(() => { SB.pane.render(); out.sticky = document.querySelector('#pane .sec.notes').open;
        Object.assign(c, keep); SB.sections.state = {}; SB.selected = null; SB.pane.render(); r(out); }, 50));
    });
    assert.equal(secs.order.join(), 'Notes,Verdict,Next,Decisions');
    assert.equal(secs.open.join(), 'false,false,false,true');
    assert.equal(secs.snip.join('|'), 'A very long first surprise line|It worked.|Close the tab|Ship it?');
    assert.equal(secs.opts, 2);
    assert.equal(secs.sticky, true);
    // Pick options are role=button divs so their links are live: a link click opens it and leaves the pick alone, the
    // recommended letter has a green chip border (no visible "recommended" word), and Space toggles a focused option.
    const optsUi = await page.evaluate(() => {
      const c = SB.cards().find(x => x.kind === 'session');
      const keep = { decisions: c.decisions, tail: c.tail };
      c.decisions = { hash: 'optlinks', questions: [{ text: 'Which?', opts: [
        { letter: 'A', text: 'See [the preview](https://example.com/p) or https://example.com/q', recommended: true }, { letter: 'B', text: 'Plain' }] }] };
      c.tail = null; SB.selected = c.id; SB.pane.render();
      const [a, b] = [...document.querySelectorAll('#pane .sec.decisions .opt')];
      const links = [...a.querySelectorAll('a')];
      // Toggling rebuilds the pane. Read the newly rendered options after each click.
      const pressed = () => [...document.querySelectorAll('#pane .sec.decisions .opt')].map(o => o.getAttribute('aria-pressed')).join();
      const out = { tags: [a.tagName, a.getAttribute('role')], hrefs: links.map(l => l.href + '|' + l.target + '|' + l.rel), noRec: !document.querySelector('#pane .opt .rec'),
        recBorder: getComputedStyle(a.querySelector('.key')).borderTopColor !== getComputedStyle(b.querySelector('.key')).borderTopColor, sr: a.querySelector('.sr').textContent };
      links[0].addEventListener('click', e => e.preventDefault());
      links[0].click(); out.afterLink = pressed();
      a.querySelector('.ot').click(); out.afterText = pressed();
      Object.assign(c, keep); SB.selected = null; SB.pane.render();
      return out;
    });
    assert.deepEqual(optsUi.tags, ['DIV', 'button']);
    assert.deepEqual(optsUi.hrefs, ['https://example.com/p|_blank|noopener noreferrer', 'https://example.com/q|_blank|noopener noreferrer']);
    assert(optsUi.noRec && optsUi.recBorder);
    assert.equal(optsUi.afterLink, 'false,false');
    assert.equal(optsUi.afterText, 'true,false');
    // A sent decision goes stale at once and closes the pane; command details fold away at the bottom.
    const stale = await page.evaluate(async () => {
      const c = SB.cards().find(x => x.decisions && x.decisions.questions.length && x.actions.includes('send'));
      if (!c) return null;
      const real = window.fetch;
      window.fetch = (u, o) => String(u).includes('api/action') && !String(u).includes('preview')
        ? Promise.resolve(new Response(JSON.stringify({ ok: true, commands: [['paradev', 'terminals', 'send']], note: 'send' }))) : real(u, o);
      SB.selected = c.id; SB.render(); SB.pane.pickLetter(c.decisions.questions[0].opts[0].letter); SB.pane.send();
      await new Promise(r => setTimeout(r, 300));
      window.fetch = real;
      const closed = document.getElementById('pane').hidden;
      SB.selected = c.id; SB.render();
      const p = document.getElementById('pane');
      return { closed, opts: [...p.querySelectorAll('.opt')].every(o => o.getAttribute('aria-disabled') === 'true'), hint: p.querySelector('.sendbar .hint').textContent,
        folded: p.lastElementChild.tagName === 'DETAILS' && !p.lastElementChild.open };
    });
    if (stale) { assert(stale.closed && stale.opts && stale.folded); assert.match(stale.hint, /stale/); }
    await page.evaluate(() => { SB.pane.answered = {}; SB.selected = null; SB.pane.render(); });
    // A card's Focus runs without opening the pane and says so on the button for 3s.
    const focus = page.locator('.card [data-act="focus"]:enabled').first();  // an offline host's Focus is disabled
    await focus.click();
    await page.waitForFunction(() => document.querySelector('.card [data-act="focus"].done'));
    assert.equal(await page.locator('#pane').isHidden(), true);
    assert.match(await focus.innerText(), /Dry run/);
    await page.waitForFunction(() => !document.querySelector('.card [data-act="focus"].done'), null, { timeout: 5000 });
    assert.equal(await focus.locator('.sr').textContent(), 'Focus');
    await page.selectOption('#sort', 'priority');
    assert(await page.evaluate(() => {
      const cs = SB.view.flatMap(c => c.cards);
      return cs.every((c, i) => !i || SB.priority.tier(cs[i - 1]) <= SB.priority.tier(c));
    }));
    await page.reload();
    await page.waitForFunction(() => SB.data && SB.priority.on());
    await page.screenshot({ path: '/tmp/sswt-rows.png', fullPage: true });
    await page.selectOption('#sort', 'stage');
    await page.getByRole('button', { name: 'Columns', exact: true }).click();
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: '/tmp/sswt-columns.png', fullPage: true });
    if (await page.evaluate(() => !!SB.groups)) {
      await page.getByRole('button', { name: 'Rows', exact: true }).click();
      await page.setViewportSize({ width: 460, height: 900 });
      await page.getByRole('button', { name: 'More settings', exact: true }).click();
      await page.getByLabel('Group by worktree', { exact: true }).check();
      await page.getByRole('button', { name: 'More settings', exact: true }).click();
      assert(await page.locator('.group-head').count() > 0);
      assert.equal(await page.locator('.card [data-act="reap"]').count(), 0);
      assert(await page.evaluate(() => [...document.querySelectorAll('[data-act="reap"]')].every(e => e.closest('.group-head'))));
      await page.reload();
      await page.waitForFunction(() => SB.data && SB.settings.group && SB.view[0].groups);
      await page.screenshot({ path: '/tmp/sswt-rows-grouped.png', fullPage: true });
      const placements = await page.locator('.card').evaluateAll(els => els.map(e => [e.dataset.id, e.dataset.place]));
      await page.locator('.card').first().click();
      await page.keyboard.press('ArrowDown');
      assert.deepEqual(await page.evaluate(() => [SB.selected, SB.placement]), placements[1]);
      await page.getByRole('button', { name: 'Close', exact: true }).click();
      const rootChip = page.locator('#fchips').getByRole('button', { name: 'root', exact: true });
      await rootChip.click();
      assert(await page.evaluate(() => SB.view.flatMap(c => c.cards).every(c => SB.filters.typesOf(c).includes('root'))));
      await page.locator('#fchips button[data-state="on"]').click();
      assert(await page.evaluate(() => SB.view.flatMap(c => c.cards).every(c => !SB.filters.typesOf(c).includes('root'))), 'second click hides root');
      await page.locator('#fchips button[data-state="not"]').click();
      assert.equal(await page.locator('#fchips button[data-state]:not([data-state="off"])').count(), 0);
      await page.getByRole('button', { name: 'Columns', exact: true }).click();
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.screenshot({ path: '/tmp/sswt-columns-grouped.png', fullPage: true });
      await page.getByRole('button', { name: 'More settings', exact: true }).click();
      await page.getByLabel('Group by worktree', { exact: true }).uncheck();
      await page.getByRole('button', { name: 'More settings', exact: true }).click();
    }
    if (await page.evaluate(() => !!SB.evidence)) {
      await page.locator('.card').first().click();
      assert.equal(await page.locator('.attribution > summary .st').textContent(), 'Attribution');
      await page.getByRole('button', { name: 'Close', exact: true }).click();
      const fixture = await page.evaluate(() => {
        const data = structuredClone(SB.data);
        const c = structuredClone(SB.cards().find(c => c.kind === "session"));
        Object.assign(c, { id: '00000000-0000-4000-8000-000000000095', name: 'folio-platform#95', project: 'folio-platform', host: 'jake2',
          role: 'worker', column: 'pr_open', agent_hidden: false, agent_worktree: false, worktree_id: '00000000-0000-4000-8000-000000000096',
          pr: { number: 95, state: 'OPEN', url: 'https://github.com/acme/folio-platform/pull/95' },
          link: { source: 'transcript', confidence: 'high', evidence: ['command (+3): acme/folio-platform updates'] } });
        if (data.worktrees) {
          const t = { id: c.worktree_id, workspace_id: c.workspace_id, kind: 'git_worktree',
            worktree_kind: 'git_worktree', branch: 'updates', name: 'updates', repo: 'acme/folio-platform',
            column: 'pr_open', pr: c.pr, actions: ['open_pr'], path: '/worktrees/folio-platform' };
          c.targets = [t]; data.worktrees = [Object.assign({}, t, { kind: 'worktree' })];
        }
        data.columns.forEach(col => { col.cards = col.id === 'pr_open' ? [c] : []; });
        return data;
      });
      await page.route('**/api/board', route => route.fulfill({ json: fixture }));
      await page.waitForTimeout(700); // the debounced POST that turned Group by worktree off lands first
      await page.reload();
      await page.waitForFunction(() => SB.data && SB.card('00000000-0000-4000-8000-000000000095'));
      const pr95 = page.locator('.card').filter({ hasText: 'folio-platform#95' });
      assert.equal(await pr95.evaluate(e => e.closest('.lane').dataset.col), 'pr_open');
      await pr95.click();
      assert.equal(await page.locator('.attribution').evaluate(e => e.open), false, 'Attribution starts folded');
      assert.equal(await page.locator('.sec.facts').evaluate(e => e.open), false, 'Facts starts folded');
      await page.locator('.attribution > summary').click();
      assert.equal(await page.locator('.attribution').evaluate(e => e.open), true);
      await page.waitForFunction(() => SB.sections.foldOpen('attribution')); // details dispatches toggle asynchronously
      assert.deepEqual(JSON.parse(await page.evaluate(() => localStorage.getItem('sswt-board-pane-folds'))), { attribution: true }, 'the choice is remembered');
      assert.match(await page.locator('.attribution').innerText(), /transcript.*high confidence/s);
      assert.match(await page.locator('.attribution').innerText(), /command \(\+3\)/);
      await page.locator('.attribution > summary').click(); // leave the folds as a fresh browser has them
      await page.evaluate(() => localStorage.removeItem('sswt-board-pane-folds'));
      if (await page.evaluate(() => !!SB.groups)) {
        await page.getByRole('button', { name: 'Close', exact: true }).click();
        await page.getByRole('button', { name: 'More settings', exact: true }).click();
        await page.getByLabel('Group by worktree', { exact: true }).check();
        await page.getByRole('button', { name: 'More settings', exact: true }).click();
        assert.equal(await page.locator('[data-group="00000000-0000-4000-8000-000000000096"] .card').count(), 1);
      }
    }
    await checkOrder(page);
    await checkSort(page);
    await checkFailedFilter(page);
    await checkRefresh(page);
    await checkHygiene(page);
    await checkAgent(page);
    await checkOfflineHost(page);
    await checkMarks(page);
    await checkChat(page);
    assert.deepEqual(errors, []);
    console.log('PASS: session cards, vacant toggle, dry-run Focus, priority, Rows/Columns, failed-turn filters, wrapped cards and UI hygiene');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
