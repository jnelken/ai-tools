// Pill order and the card sort it drives (static/order.js), run in plain node with a fake window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load(stored) {
  const mem = new Map(stored ? [['sswt-board-order', JSON.stringify(stored)]] : []);
  const SB = { renders: 0, render() { this.renders++; }, store: { get: k => mem.get(k) ?? null, set: (k, v) => mem.set(k, v) },
    filters: { typesOf: c => c.types || ['sswt'] } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/order.js'), 'utf8'), { window: { SB }, document: {} });
  return { SB, O: SB.order, mem };
}
const card = (name, host, project, types) => ({ name, host, project, types });
const names = (O, cards) => O.sort(cards).map(c => c.name).join('');

{ // nothing reordered: pill order is the usual order and the sort is a no-op
  const { O } = load();
  assert.equal(O.sorted('host', ['a', 'b', 'c']).join(), 'a,b,c');
  assert.equal(O.any(), false);
  const cards = [card('1', 'b', 'x'), card('2', 'a', 'y')];
  assert.equal(O.sort(cards), cards);
  assert.equal(O.cmp(cards[0], cards[1]), 0);
}
{ // placing a pill before or after another renumbers the group and is remembered
  const { SB, O, mem } = load();
  O.place('host', ['a', 'b', 'c'], 'c', 'a', false);
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['c', 'a', 'b']);
  O.place('host', ['a', 'b', 'c'], 'c', 'b', true);
  assert.deepEqual(O.sorted('host', ['a', 'b', 'c']), ['a', 'b', 'c']);
  O.place('host', ['a', 'b', 'c'], 'a', 'b', true);
  assert.equal(JSON.parse(mem.get('sswt-board-order')).host.join(), 'b,a,c');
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
  assert.deepEqual(load(first.mem.size ? JSON.parse(first.mem.get('sswt-board-order')) : null).O.sorted('repo', ['x', 'y']), ['y', 'x']);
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
console.log('order logic ok');
