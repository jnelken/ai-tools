// The lease-issue chip's pure logic (static/leases.js), run in plain node with a fake window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load(leases) {
  const made = [];
  const SB = { data: { leases }, render() {}, h: (tag, attrs, ...kids) => { const el = { tag, attrs: attrs || {}, kids: kids.flat() }; made.push(el); return el; } };
  const document = { addEventListener() {}, querySelector: () => null, querySelectorAll: () => [], documentElement: {}, body: {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/leases.js'), 'utf8'), { window: { SB, addEventListener() {} }, document });
  return SB.leases;
}
const issue = (state, extra) => Object.assign({ repo: 'api', root: '/r/api', item: 'x', session: 's', provider: 'claude', host: 'h', expected: '2026-12-10T18:00Z', state }, extra);

{ // nothing to report: no chip at all, whatever else the payload says
  for (const data of [undefined, {}, { issues: [], total: 0, live: 3 }, { issues: 'bad' }]) assert.equal(load(data).chip(), null);
}
{ // the chip is a popover button, red when any owner is dead, amber when all are unknown
  const L = load({ issues: [issue('unknown'), issue('dead')], total: 2 });
  const chip = L.chip();
  assert.equal(chip.tag, 'button');
  assert.equal(chip.kids[0], '2 lease issues');
  assert.match(chip.attrs.class, /\bred\b/);
  assert.equal(chip.attrs['aria-haspopup'], 'true');
  assert.equal(chip.attrs['aria-expanded'], 'false');
  assert.equal(chip.attrs['data-k'], 'leases');
  const one = load({ issues: [issue('unknown')], total: 1 });
  assert.equal(one.chip().kids[0], '1 lease issue');
  assert.match(one.chip().attrs.class, /\bamber\b/);
}
{ // the count is the server's total even when its list is capped
  assert.equal(load({ issues: [issue('dead')], total: 60 }).count(), 60);
  assert.equal(load({ issues: [issue('dead')] }).count(), 1);
}
{ // expected time, relative to now
  const L = load({});
  const now = Date.parse('2026-12-16T12:00Z');
  assert.equal(L.when('2026-12-14T12:00Z', now), 'due 2d ago');
  assert.equal(L.when('2026-12-16T09:00Z', now), 'due 3h ago');
  assert.equal(L.when('2026-12-16T12:30Z', now), 'due in 30m');
  assert.equal(L.when('2026-12-16T12:00Z', now), 'due now');
  assert.equal(L.when('garbage', now), '');
  assert.equal(L.when('', now), '');
}
{ // session names stay whole, ids are shortened
  const L = load({});
  assert.equal(L.session('73e1e05a-1111-2222-3333-444455556666'), '73e1e05a');
  assert.equal(L.session('value-verification'), 'value-verification');
  assert.equal(L.session(''), '?');
  assert.equal(L.stateText('dead'), 'owner gone');
  assert.equal(L.stateText('unknown'), 'owner unknown');
}
console.log('leases logic ok');
