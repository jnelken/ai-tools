// The Priority controls' one-click rule (static/marks.js), run in plain node with a fake window:
// a card with exactly one mark key toggles on click, with no menu; two or more keys keep the menu.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load(opts = {}) {
  const calls = [];
  const SB = { data: { readOnly: !!opts.readOnly }, token: 't', render() { calls.push('render'); }, pane: { render() { calls.push('pane'); } }, cards: () => opts.cards || [],
    prefs: { stale: () => false, keep: () => false },
    h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat() }) };
  const document = { addEventListener() {}, querySelector: () => null, activeElement: null };
  const posts = [];
  const fetch = async (url, init) => { posts.push(JSON.parse(init.body)); return { ok: true, json: async () => ({ ok: true }) }; };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/marks.js'), 'utf8'), { window: { SB }, document, fetch });
  return { M: SB.marks, SB, posts, calls };
}
const key = (k, label) => ({ key: k, label });
const one = (starred) => ({ id: 's1', kind: 'session', mark_keys: [key('session:s1', 'This session')], starred: starred ? ['session:s1'] : [] });
const many = (starred) => ({ id: 's2', kind: 'session', mark_keys: [key('session:s2', 'This session'), key('pr:a/b#1', 'PR #1')], starred: starred || [] });
const find = (el, pred) => { if (!el || typeof el !== 'object') return null; if (pred(el)) return el; for (const k of el.kids || []) { const r = find(k, pred); if (r) return r; } return null; };
const button = (el) => find(el, (e) => e.tag === 'button');
const click = (el) => el.attrs.onclick({ stopPropagation() {} });

(async () => {
  { // one key: the pane button is a toggle (aria-pressed), not a menu button
    const { M } = load();
    assert.equal(M.single(one()), true);
    assert.equal(M.single(many()), false);
    const w = M.button(one());
    const b = button(w);
    assert.equal(b.attrs['aria-pressed'], 'false');
    assert.equal(b.attrs['aria-haspopup'], undefined);
    assert.equal(b.attrs['aria-expanded'], undefined);
    assert.equal(b.attrs['aria-label'], 'Mark as priority');
    assert.equal(find(w, (e) => e.attrs && /mark-menu/.test(e.attrs.class || '')), null);
    const on = button(M.button(one(true)));
    assert.equal(on.attrs['aria-pressed'], 'true');
    assert.match(on.attrs.class, /\bon\b/);
    assert.match(on.attrs['aria-label'], /starred.*clear/);
  }
  { // one key: a click stars, and a click on the starred button clears, in one POST each
    const c = one();
    const { M, posts } = load({ cards: [c] });
    await click(button(M.button(c)));
    assert.deepEqual(posts, [{ token: 't', key: 'session:s1', on: true, label: 'This session' }]);
    assert.deepEqual(c.starred, ['session:s1']);
    assert.equal(M.openFor, null, 'no menu opened');
    await click(button(M.button(c)));
    assert.equal(posts[1].on, false);
    assert.deepEqual(c.starred, []);
  }
  { // two keys: the button still opens the menu of keys
    const c = many();
    const { M, calls } = load({ cards: [c] });
    const b = button(M.button(c));
    assert.equal(b.attrs['aria-haspopup'], 'true');
    assert.equal(b.attrs['aria-expanded'], 'false');
    click(b);
    assert.equal(M.openFor, 's2');
    assert(calls.includes('pane'));
    const menu = find(M.button(c), (e) => /mark-menu/.test((e.attrs || {}).class || ''));
    assert(menu, 'menu renders while open');
    assert.equal(menu.kids.flat().filter((k) => k && k.tag === 'label').length, 2);
  }
  { // a menu left open for a card that drops to one key renders no menu
    const c = one();
    const { M } = load({ cards: [c] });
    M.openFor = 's1';
    assert.equal(find(M.button(c), (e) => /mark-menu/.test((e.attrs || {}).class || '')), null);
  }
  { // no keys: no button; read-only disables the toggle
    const { M } = load({ readOnly: true });
    assert.equal(M.button({ id: 'x', mark_keys: [] }), null);
    assert.equal(button(M.button(one())).attrs.disabled, true);
  }
  { // the card star: one click by the first key, a click on a starred card clears every starred key
    const c = many(['session:s2', 'pr:a/b#1']);
    const { M, posts } = load({ cards: [c] });
    await click(M.star(many()));
    assert.equal(posts[0].key, 'session:s2');
    assert.equal(posts[0].on, true);
    await click(M.star(c));
    assert.deepEqual(posts.slice(1).map((p) => [p.key, p.on]), [['session:s2', false], ['pr:a/b#1', false]]);
    assert.equal(M.star({ id: 'n', mark_keys: [] }), null);
    assert.equal(M.star(one()).attrs['aria-pressed'], 'false');
  }
  console.log('ok');
})().catch((e) => { console.error(e); process.exit(1); });
