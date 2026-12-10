// Pill order and the card sort it drives (static/order.js), run in plain node with a fake window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// stored: the order the server inlined into the page (#prefs); legacy: one a browser kept in localStorage.
function load(stored, legacy) {
  const mem = new Map(legacy ? [['sswt-board-order', JSON.stringify(legacy)]] : []);
  const posts = [];
  const SB = { renders: 0, render() { this.renders++; }, token: 't', store: { get: k => mem.get(k) ?? null, set: (k, v) => mem.set(k, v) },
    filters: { typesOf: c => c.types || ['sswt'] }, marks: { on: c => !!c.star } };
  const ctx = { window: { SB }, console, JSON, localStorage: { removeItem: k => mem.delete(k) },
    document: { getElementById: id => (id === 'prefs' ? { textContent: JSON.stringify(stored ? { order: stored } : {}) } : null) },
    setTimeout: fn => fn(), clearTimeout() {}, fetch: async (url, opts) => { posts.push([url, JSON.parse(opts.body)]); return { ok: true }; } };
  vm.createContext(ctx);
  for (const f of ['prefs.js', 'order.js']) vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/' + f), 'utf8'), ctx);
  return { SB, O: SB.order, mem, posts, saved: () => SB.prefs.values.order };
}
const card = (name, host, project, types) => ({ name, host, project, types });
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
  assert.equal(JSON.stringify(bad.O.saved), JSON.stringify({ host: [], repo: ['x'], type: [] }));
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
console.log('order logic ok');
