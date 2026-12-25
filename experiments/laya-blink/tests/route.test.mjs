import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createJudge } from '../src/judge.mjs';
import { misroute, scoreRow } from '../src/metrics.mjs';
import { recommend } from '../src/recommend.mjs';
import { routeTree } from '../src/route.mjs';
import { encode, fakeLaya, ids, makeSnapshot } from './helpers.mjs';

const entries = (n) =>
  Array.from({ length: n }, (_, i) => ({ name: `f${i}`, path: `d/f${i}`, dir: null, summary: 's' }));

test('noul asks one question per child, in bounded batches', async () => {
  const laya = fakeLaya('d/f33');
  const ranked = await createJudge({ laya, encode, ids }).rankNoul('q', entries(40));
  assert.deepEqual(laya.calls.map((c) => Object.keys(c.questions).length), [16, 16, 8]);
  assert.equal(ranked.length, 40);
  assert.equal(ranked[0].entry.name, 'f33');
});

test('choice batches keep options few and unique, then the winners meet again', async () => {
  const laya = fakeLaya('f33');
  const ranked = await createJudge({ laya, encode, ids }).rankChoice('q', 'd', entries(40));
  assert.equal(ranked[0].entry.name, 'f33');
  assert.ok(laya.calls.length > 5);
  for (const { questions } of laya.calls) {
    const labels = questions.pick.criteria;
    assert.ok(labels.length <= 8);
    assert.equal(new Set(labels).size, labels.length);
  }
});

test('a long summary is shortened to fit the windows, never silently cut', async () => {
  const laya = fakeLaya();
  const summary = 'word '.repeat(600);
  await createJudge({ laya, encode, ids }).rankNoul('q', [{ ...entries(1)[0], summary }]);
  assert.ok(encode(laya.calls[0].questions.c0.instructions).length < 192);
});

const fixture = {
  'README.md': '# Root\n',
  'alpha/one.js': '// first helper module\n',
  'beta/deep/target.js': '// the thing we want\n',
  'gamma/two.js': '// second helper module\n',
};

for (const mode of ['noul', 'choice']) {
  test(`${mode} routing follows the favored branch and reports reasons`, async (t) => {
    const snapshot = makeSnapshot(t, fixture);
    const judge = createJudge({ laya: fakeLaya('beta'), encode, ids });
    const result = await routeTree({ question: 'q', mode, snapshot, judge, beamWidth: 1, k: 2 });
    assert.deepEqual(result.expanded, ['beta', 'beta/deep']);
    assert.equal(result.paths.length, 2);
    assert.ok(result.hops.every((hop) => hop.reason === 'name'));
  });
}

test('depth limit stops the search above deeper files', async (t) => {
  const snapshot = makeSnapshot(t, fixture);
  const judge = createJudge({ laya: fakeLaya('beta'), encode, ids });
  const result = await routeTree({ question: 'q', mode: 'noul', snapshot, judge, depthLimit: 2 });
  assert.ok(!result.paths.includes('beta/deep/target.js'));
  assert.deepEqual(result.expanded.includes('beta/deep'), false);
});

test('a lone child adds no score of its own', async (t) => {
  const snapshot = makeSnapshot(t, { 'pair/a.js': 'x\n', 'pair/b.js': 'x\n', 'solo/only.js': 'x\n' });
  const scores = { pair: 0.9, solo: 0.4, 'pair/a.js': 0.36, 'pair/b.js': 0.1 };
  const judge = {
    rankNoul: async (_, entries) => entries.map((entry) => ({ entry, p: scores[entry.path] })),
    reasons: async (_, entries) => entries.map(() => 'name'),
  };
  const result = await routeTree({ question: 'q', mode: 'noul', snapshot, judge });
  assert.deepEqual(result.paths, ['pair/a.js', 'solo/only.js', 'pair/b.js']);
  assert.equal(result.hops.find((hop) => hop.path === 'solo/only.js').score, 0.4);
});

test('misroute names the depth of the dropped branch, or a ranking miss', () => {
  assert.deepEqual(misroute(['a/b/c.js'], []), { kind: 'branch', depth: 1 });
  assert.deepEqual(misroute(['a/b/c.js'], ['a']), { kind: 'branch', depth: 2 });
  assert.deepEqual(misroute(['a/b/c.js'], ['a', 'a/b']), { kind: 'ranking' });
  assert.deepEqual(misroute(['x/y.js', 'a/b/c.js'], ['a']), { kind: 'branch', depth: 2 });
  assert.deepEqual(misroute(['root.md'], []), { kind: 'ranking' });
});

test('scoreRow charges the list plus files read up to the first answer', () => {
  const files = new Map([['a', 'one two'], ['b', 'three'], ['c', 'four five six']]);
  const countTokens = (text) => encode(text).length;
  const question = { answers: ['b'] };
  const hit = scoreRow({ question, result: { paths: ['a', 'b', 'c'] }, files, countTokens });
  assert.deepEqual(
    [hit.hit, hit.rank, hit.filesRead, hit.listTokens, hit.readTokens, hit.misroute],
    [true, 2, 2, 3, 3, null],
  );
  const miss = scoreRow({ question, result: { paths: ['a', 'c'], expanded: [] }, files, countTokens });
  assert.deepEqual([miss.hit, miss.filesRead, miss.readTokens], [false, 2, 5]);
});

test('recommend applies the pre-registered rule', () => {
  const grep = { hits: 10, tokens: 100 };
  const blink = (over) => ({ hits: 10, tokens: 100, medianMs: 1000, fallbacks: 0, ...over });
  const cases = [
    [blink({ hits: 12 }), 0, 'go'],
    [blink({ hits: 12, tokens: 101 }), 0, 'revisit'],
    [blink({ hits: 12, medianMs: 5001 }), 0, 'revisit'],
    [blink({ hits: 8 }), 0, 'revisit'],
    [blink({ hits: 7 }), 3, 'revisit'],
    [blink({ hits: 7 }), 2, 'no-go'],
    [blink({ fallbacks: 1 }), 0, 'invalid-run'],
  ];
  for (const [arm, rescues, expected] of cases) {
    assert.equal(recommend({ grep, blink: arm, rescues }), expected);
  }
});
