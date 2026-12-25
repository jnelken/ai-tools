import assert from 'node:assert/strict';
import { homedir } from 'node:os';
import { test } from 'node:test';
import { grepSearch } from '../src/grep.mjs';
import { createJudge } from '../src/judge.mjs';
import { search } from '../src/search.mjs';
import { encode, fakeLaya, ids, makeSnapshot } from './helpers.mjs';

const tree = { 'a/lease.py': 'lease items\n', 'a/b.py': 'other\n', 'c.md': 'notes\n' };
const judgeWith = (systemOne) => async () => createJudge({ laya: { systemOne }, encode, ids });

const cases = [
  [
    'load failure',
    async () => {
      throw new Error(`load_failed: no weights in ${homedir()}/x`);
    },
    'load_failed: no weights in ~/x',
  ],
  [
    'model throws',
    judgeWith(async () => {
      throw new Error('onnx crashed');
    }),
    'onnx crashed',
  ],
  ['no answers', judgeWith(async () => ({})), 'invalid_output'],
  ['non-probability', judgeWith(async () => ({ answers: { c0: { noul: 2 } } })), 'invalid_output'],
  [
    'prompt overflow',
    async () => createJudge({ laya: fakeLaya(), encode: () => Array(600).fill(0), ids }),
    'prompt_overflow',
  ],
];

for (const [name, loadJudge, reason] of cases) {
  test(`${name} falls back to plain grep and says so`, async (t) => {
    const snapshot = makeSnapshot(t, tree);
    const question = 'lease items';
    const result = await search({ question, mode: 'noul', snapshot, loadJudge });
    assert.equal(result.method, 'grep-fallback');
    assert.equal(result.fallback, reason);
    assert.deepEqual(result.paths, grepSearch({ snapshot, question }).paths);
    assert.equal(result.paths[0], 'a/lease.py');
  });
}

test('a working judge is not reported as a fallback', async (t) => {
  const snapshot = makeSnapshot(t, tree);
  const loadJudge = async () => createJudge({ laya: fakeLaya('lease'), encode, ids });
  const result = await search({ question: 'lease', mode: 'noul', snapshot, loadJudge });
  assert.deepEqual([result.method, result.fallback], ['blink-noul', null]);
});
