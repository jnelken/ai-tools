// Pill order and the card sort it drives (static/order.js), run in plain node with a fake window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// stored: the order the server inlined into the page (#prefs); legacy: one a browser kept in localStorage.
// display: the inlined display prefs; raw: other localStorage entries as the old page kept them.
function load(stored, legacy, display, raw = {}, opts = {}) {
  const mem = new Map([...(legacy ? [['sswt-board-order', JSON.stringify(legacy)]] : []), ...Object.entries(raw)]);
  const posts = [];
  const SB = { renders: 0, render() { this.renders++; }, token: 't', reloads: 0, reloadForToken() { this.reloads++; return true; }, store: { get: k => mem.get(k) ?? null, set: (k, v) => mem.set(k, v) },
    filters: { typesOf: c => c.types || ['sswt'] }, marks: { on: c => !!c.star } };
  const ctx = { window: { SB }, console, JSON, localStorage: { removeItem: k => mem.delete(k) },
    document: { getElementById: id => (id === 'prefs' ? { textContent: JSON.stringify(Object.assign(stored ? { order: stored } : {}, display ? { display } : {})) } : null) },
    setTimeout: fn => (opts.held ? 0 : fn()), clearTimeout() {}, Promise,
    sessionStorage: opts.session ? { getItem: k => opts.session.get(k) ?? null, setItem: (k, v) => opts.session.set(k, v) } : undefined,
    fetch: async (url, o) => { posts.push([url, JSON.parse(o.body)]); return opts.stale ? { ok: false, status: 403, json: async () => ({ error: 'bad token; reload the page' }) } : { ok: true }; } };
  vm.createContext(ctx);
  for (const f of ['prefs.js', 'order.js']) vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/' + f), 'utf8'), ctx);
  return { SB, O: SB.order, mem, posts, saved: () => SB.prefs.values.order };
}
const card = (name, host, project, types) => ({ name, host, project, types });
const plain = (v) => JSON.parse(JSON.stringify(v));  // the vm's objects are from another realm
const names = (O, cards) => O.sort(cards).map(c => c.name).join('');

{ // nothing reordered: pill order is the usual order and the sort is a no-op
  const { O } = load();
  assert.equal(O.sorted('host', ['a', 'b', 'c']).join(), 'a,b,c');
  assert.equal(O.any(), false);
  const cards = [card('1', 'b', 'x'), card('2', 'a', 'y')];
  assert.deepEqual(O.sort(cards), cards);
  assert.equal(O.cmp(cards[0], cards[1]), 0);
}
{ // placing a pill before or after another renumbers the group and is remembered
  const { SB, O, saved, posts } = load();
  O.place('host', ['a', 'b', 'c'], 'c', 'a', false);
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['c', 'a', 'b']);
  O.place('host', ['a', 'b', 'c'], 'c', 'b', true);
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['a', 'b', 'c']);
  O.place('host', ['a', 'b', 'c'], 'a', 'b', true);
  assert.equal(saved().host.join(), 'b,a,c');
  assert.equal(posts.at(-1)[0], 'api/prefs');
  assert.equal(posts.at(-1)[1].name, 'order');
  assert.equal(posts.at(-1)[1].value.host.join(), 'b,a,c');
  assert.equal(SB.renders, 3);
  O.shift('host', ['a', 'b', 'c'], 'c', -1);
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['b', 'c', 'a']);
  O.shift('host', ['a', 'b', 'c'], 'b', -1); // already first: nothing moves
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['b', 'c', 'a']);
  assert.equal(SB.renders, 4);
}
{ // a new key appears after the remembered ones; a vanished key is ignored
  const { O } = load({ repo: ['gone', 'y', 'x'] });
  assert.deepEqual(O.sorted('repo', ['x', 'y', 'z']), ['y', 'x', 'z']);
}
{ // the order survives a reload, and a corrupt value is ignored
  const first = load();
  first.O.place('repo', ['x', 'y'], 'y', 'x', false);
  assert.deepEqual(load(first.saved()).O.sorted('repo', ['x', 'y']), ['y', 'x']);
  const bad = load({ host: 'nope', repo: [1, 'x'] });
  assert.equal(JSON.stringify(bad.O.saved), JSON.stringify({ host: [], repo: ['x'], type: [], family: [], model: [] }));
}
{ // card sort: host, then repo, then type; ties keep their incoming order; unranked keys go last
  const { O } = load({ host: ['b', 'a'], repo: ['y', 'x'], type: ['root', 'sswt'] });
  const cards = [card('A', 'a', 'x'), card('B', 'b', 'x'), card('C', 'b', 'y'), card('D', 'a', 'y'), card('E', 'c', 'x'), card('F', 'a', 'y'), card('G', 'a', 'y', ['sswt', 'root'])];
  assert.equal(names(O, cards), 'CBGDFAE');
  const only = load({ repo: ['y', 'x'] }).O; // only the repo group is customized
  assert.equal(names(only, [card('1', 'z', 'x'), card('2', 'a', 'y'), card('3', 'z', 'y'), card('4', 'a', 'x')]), '2314');
}
{ // an order a browser kept in localStorage moves to the server once and leaves the browser
  const { O, mem, posts } = load(null, { host: ['b', 'a'] });
  assert.deepEqual(O.sorted('host', ['a', 'b']), ['b', 'a']);
  assert.equal(mem.has('sswt-board-order'), false);
  assert.equal(posts.length, 1);
  assert.equal(posts[0][1].value.host.join(), 'b,a');
  const kept = load({ host: ['a', 'b'] }, { host: ['b', 'a'] }); // the server wins over a leftover
  assert.deepEqual(kept.O.sorted('host', ['a', 'b']), ['a', 'b']);
  assert.equal(kept.posts.length, 0);
  assert.equal(kept.mem.has('sswt-board-order'), false, 'and the leftover is removed');
  const same = load({ type: ['root'], repo: [], host: ['b'] }); // the same order in another key order: no POST
  same.SB.prefs.set('order', { host: ['b'], repo: [], type: ['root'] });
  assert.equal(same.posts.length, 0);
  same.SB.prefs.set('order', { host: ['b'], repo: ['x'], type: ['root'] });
  assert.equal(same.posts.length, 1);
}
{ // starred cards lead, ahead of the pill order, and keep their order among themselves
  const { O } = load({ host: ['b', 'a'] });
  const cards = [card('1', 'b', 'x'), Object.assign(card('2', 'a', 'x'), { star: true }), card('3', 'b', 'x'), Object.assign(card('4', 'b', 'x'), { star: true })];
  assert.equal(names(O, cards), '4213');
  assert.equal(names(load().O, cards), '2413');
}
{ // display prefs: the old localStorage keys move once (layout under this width class), bad ones dropped
  const { SB, mem, posts } = load(null, null, undefined, { 'sswt-board-theme': 'dark', 'sswt-board-layout': 'rows',
    'sswt-board-agentwt': '1', 'sswt-board-sort': 'bogus', 'sswt-board-vacant': 'yes' });
  assert.deepEqual(plain(SB.prefs.values.display), { theme: 'dark', layout_wide: 'rows', agentwt: true });
  assert.equal([...mem.keys()].filter(k => k !== 'sswt-board-order').length, 0, 'every old key is removed');
  assert.equal(posts.length, 3, 'each key POSTs as it is set (timers fire at once here)');
  assert.deepEqual(posts.map(p => p[1].value), [{ theme: 'dark' }, { layout_wide: 'rows' }, { agentwt: true }]);
}
{ // the server wins over a leftover; setting an unchanged value doesn't POST; a change POSTs that key only
  const { SB, posts } = load(null, null, { theme: 'light', group: true }, { 'sswt-board-theme': 'dark' });
  assert.equal(SB.prefs.display('theme'), 'light');
  SB.prefs.setDisplay('group', true);
  assert.equal(posts.length, 0);
  SB.prefs.setDisplay('sort', 'priority');
  assert.deepEqual(posts.map(p => [p[1].name, p[1].value]), [['display', { sort: 'priority' }]]);
  assert.deepEqual(plain(SB.prefs.values.display), { theme: 'light', group: true, sort: 'priority' });
}
(async () => { // a stale token (the server restarted): the change is kept, the page reloads, and the next load applies and re-sends it
  const session = new Map();
  const before = load(null, null, { theme: 'auto' }, {}, { session, stale: true });
  before.SB.prefs.setDisplay('theme', 'dark');
  await new Promise(r => setImmediate(r));
  assert.equal(before.SB.reloads, 1);
  assert.deepEqual(JSON.parse(session.get('sswt-board-pending')), [{ path: 'api/prefs', body: { name: 'display', value: { theme: 'dark' } } }]);
  const after = load(null, null, { theme: 'auto', group: true }, {}, { session });
  assert.deepEqual(plain(after.SB.prefs.values.display), { theme: 'dark', group: true }, 'applied before the first paint');
  assert.deepEqual(after.posts.map(p => [p[0], p[1].name, p[1].token]), [['api/prefs', 'display', 't']]);
  assert.equal(session.get('sswt-board-pending'), '[]', 'sent once');

  // a pref still waiting on its debounce when a star's stale token reloads the page is kept too
  const held = new Map();
  const page = load(null, null, { theme: 'auto' }, {}, { session: held, held: true });
  page.SB.prefs.setDisplay('theme', 'light');
  assert.equal(page.SB.prefs.keep('api/mark', { key: 'ticket:CON-1', on: true }), true);
  assert.deepEqual(JSON.parse(held.get('sswt-board-pending')).map(p => [p.path, p.body.key || p.body.value]),
    [['api/mark', 'ticket:CON-1'], ['api/prefs', { theme: 'light' }]]);
  console.log('order logic ok');
})().catch((e) => { console.error(e); process.exit(1); });

{ // agent pills order and sort too: model, then ties keep their order; no model goes last; unreordered groups are a no-op
  const { O } = load({ model: ['sol', 'opus'] });
  const cards = [{ name: 'A', agent_model: 'opus' }, { name: 'B' }, { name: 'C', agent_model: 'sol' }, { name: 'D', agent_model: 'opus' }];
  assert.equal(names(O, cards), 'CADB');
  assert.equal(O.sorted('model', ['opus', 'sol', 'astra']).join(), 'sol,opus,astra');
  const f = load({ family: ['codex', 'claude'] }).O;
  assert.equal(names(f, [{ name: 'A', agent_family: 'claude' }, { name: 'B', agent_family: 'codex' }]), 'BA');
  assert.equal(names(load().O, cards), 'ABCD');
}
