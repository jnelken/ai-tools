// The Rows sort (static/priority.js), run in plain node with a fake window: the activity
// comparator, the flat lanes, and ?sort= / pref loading.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load({ url = '', display = {}, layout = 'rows', cmp = () => 0 } = {}) {
  const saved = {};
  const SB = { layout, renders: 0, render() { this.renders++; }, marks: { on: c => !!c.star }, order: { cmp },
    prefs: { display: k => display[k], setDisplay: (k, v) => { saved[k] = v; } } };
  const ctx = { window: { SB }, URLSearchParams, document: { getElementById: () => null, addEventListener() {}, querySelector: () => null },
    location: { search: url, pathname: '/', hash: '' }, history: { replaceState: (_s, _t, u) => { ctx.url = u; } }, url: '' };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/priority.js'), 'utf8'), ctx);
  SB.priority.load();
  return { SB, P: SB.priority, saved, ctx };
}
const c = (name, last_activity, extra) => Object.assign({ name, last_activity }, extra);
const names = (xs) => xs.map(x => x.name).join('');
const cards = [c('a', 100), c('b', 300), c('c', 0), c('d', 200), c('e', undefined), c('f', null), c('g', 300)];

{ // most recent first, oldest first; no-activity cards (0, undefined, null) last in both; ties keep incoming order
  const { P } = load();
  assert.equal(names(P.byActivity(cards, 'recent')), 'bgdacef');
  assert.equal(names(P.byActivity(cards, 'oldest')), 'adbgcef');
  assert.equal(names(cards), 'abcdefg', 'the input is not reordered');
}
{ // a starred card leads in both directions; ties fall back to the pill order
  const { P } = load({ cmp: (a, b) => (a.host || 0) - (b.host || 0) });
  const xs = [c('a', 100), c('b', 100, { host: 1 }), c('s', 50, { star: true }), c('z', 100, { host: -1 })];
  assert.equal(names(P.byActivity(xs, 'recent')), 'szab');
  assert.equal(names(P.byActivity(xs, 'oldest')), 'szab');
}
{ // lanes: Stage and Columns keep the lifecycle columns; Priority and Activity are one flat lane, Rows only
  const cols = [{ id: 'x', label: 'X', cards: [c('a', 1), c('b', 3)] }, { id: 'y', label: 'Y', cards: [c('c', 2)] }];
  const { SB, P } = load();
  assert.equal(P.lanes(cols), cols);
  P.sort = 'recent';
  assert.equal(JSON.stringify(P.lanes(cols).map(l => [l.id, names(l.cards)])), '[["activity","bca"]]');
  P.sort = 'oldest';
  assert.equal(JSON.stringify(P.lanes(cols).map(l => [l.id, names(l.cards)])), '[["activity","acb"]]');
  P.sort = 'priority';
  assert.equal(P.lanes(cols).map(l => l.id).join(), 'priority');
  SB.layout = 'columns';
  assert.equal(P.on(), false);
  assert.equal(P.lanes(cols), cols, 'Columns stays lifecycle for every sort');
}
{ // load: a valid ?sort= wins over the pref; an unknown one falls back to the pref, then Stage
  assert.equal(load({ url: '?sort=oldest', display: { sort: 'priority' } }).P.sort, 'oldest');
  assert.equal(load({ url: '?sort=priority' }).P.sort, 'priority');
  assert.equal(load({ url: '?sort=stage', display: { sort: 'recent' } }).P.sort, 'stage');
  assert.equal(load({ url: '?sort=bogus', display: { sort: 'recent' } }).P.sort, 'recent');
  assert.equal(load({ display: { sort: 'nope' } }).P.sort, 'stage');
  assert.equal(load().P.sort, 'stage');
}
{ // set: validates, saves the pref, and keeps the URL to the non-default sorts
  const { SB, P, saved, ctx } = load({ url: '?q=x' });
  P.set('recent');
  assert.equal(P.sort, 'recent'); assert.equal(saved.sort, 'recent'); assert.equal(ctx.url, '/?q=x&sort=recent'); assert.equal(SB.renders, 1);
  P.set('nonsense');
  assert.equal(P.sort, 'stage'); assert.equal(saved.sort, 'stage'); assert.equal(ctx.url, '/?q=x');
}
console.log('PASS: sort logic');
