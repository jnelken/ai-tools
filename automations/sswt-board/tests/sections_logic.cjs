// The pane's reply sections (static/sections.js), run in plain node with a fake window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load() {
  const SB = { h: () => ({}) };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/sections.js'), 'utf8'), { window: { SB } });
  return SB.sections;
}
const S = load();
const same = (a, b) => assert.equal(JSON.stringify(a), JSON.stringify(b));  // arrays from the vm have another realm
const sec = (kind, text) => ({ kind, title: kind[0].toUpperCase() + kind.slice(1), text });
const decisions = (n) => ({ questions: [{ text: 'Ship it?' }, { text: 'And push?' }], hash: 'h' + (n || 1) });

{ // the snippet is the first line without its list marker
  assert.equal(S.snippet('- First surprise\n- Second'), 'First surprise');
  assert.equal(S.snippet('\n  1. Close the tab\n2. Push'), 'Close the tab');
  assert.equal(S.snippet('It worked.\nCommitted'), 'It worked.');
  assert.equal(S.snippet(''), '');
  assert.equal(S.snippet('Merge [internal-tools #225](https://github.com/a/b/pull/225) first?'), 'Merge internal-tools #225 first?');
  assert.equal(S.snippet(null), '');
}
{ // Notes, Verdict, Next, then Decisions, whatever order they arrive in
  const c = { id: 'a', sections: [sec('next', '1. x'), sec('notes', '- n'), sec('verdict', 'v')], decisions: decisions(), decision_tabs: 3 };
  const list = S.list(c);
  same(list.map(s => s.kind), ['notes', 'verdict', 'next', 'decisions']);
  assert.equal(list[3].title, 'Decisions (from 1 of 3 tabs)');
  assert.equal(list[3].text, 'Ship it? · And push?');
}
{ // a lone tail section appears even if the server sent no sections, and is not doubled
  const t = { kind: 'next', title: 'Next', text: '1. go' };
  same(S.list({ id: 'b', tail: t }).map(s => s.kind), ['next']);
  same(S.list({ id: 'b', tail: t, sections: [sec('next', '1. go')] }).map(s => s.kind), ['next']);
  same(S.list({ id: 'b' }), []);
}
{ // only the last section is open by default
  const c = { id: 'c', sections: [sec('notes', '- n'), sec('verdict', 'v'), sec('next', '1. x')], decisions: decisions() };
  const list = S.list(c);
  same(list.map(s => S.isOpen(c, list, s)), [false, false, false, true]);
  const noDecisions = { id: 'c2', sections: [sec('notes', '- n'), sec('verdict', 'v')] };
  const l2 = S.list(noDecisions);
  same(l2.map(s => S.isOpen(noDecisions, l2, s)), [false, true]);
}
{ // what a person opened or folded sticks until the reply changes
  const c = { id: 'd', sections: [sec('notes', '- n')], decisions: decisions() };
  let list = S.list(c);
  S.isOpen(c, list, list[0]);  // rendering creates the fold state; a toggle then writes into it
  S.state.d.open.notes = true;
  S.state.d.open.decisions = false;
  list = S.list(c);
  same(list.map(s => S.isOpen(c, list, s)), [true, false]);
  c.sections = [sec('notes', '- changed')];
  list = S.list(c);
  same(list.map(s => S.isOpen(c, list, s)), [false, true]);
}
{ // a letter pick opens a folded Decisions section; an absent kind is ignored
  const c = { id: 'e', sections: [sec('notes', '- n')], decisions: decisions() };
  let list = S.list(c);
  S.state.e = undefined;
  S.show(c, 'decisions');
  S.show(c, 'verdict');
  list = S.list(c);
  same(Object.keys(S.state.e.open), ['decisions']);
  S.state.e.open.decisions = false;
  assert.equal(S.isOpen(c, list, list[1]), false);
  S.show(c, 'decisions');
  assert.equal(S.isOpen(c, list, list[1]), true);
}
console.log('ok');
