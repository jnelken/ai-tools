import assert from 'node:assert/strict';
import test from 'node:test';
import {
  isCompletedTurn,
  readCachedTurn,
  turnPassed,
  writeCachedTurn,
} from '../src/codex-cache.mjs';
import { cacheKey } from '../src/cache-key.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

const TABLE = [
  { name: 'missing turn', turn: null, expected: false },
  { name: 'spawn failure', turn: { exitCode: 1, error: 'spawn codex ENOENT' }, expected: false },
  { name: 'timeout', turn: { exitCode: 1, error: 'codex_timeout' }, expected: false },
  { name: 'completed wrong answer', turn: { exitCode: 0, error: null, pass: false }, expected: true },
  { name: 'completed pass', turn: { exitCode: 0, error: null, pass: true }, expected: true },
];

test('isCompletedTurn owns cache reuse policy', () => {
  for (const row of TABLE) {
    assert.equal(isCompletedTurn(row.turn), row.expected, row.name);
  }
});

test('turnPassed requires a completed turn and a passing score', () => {
  const completed = { exitCode: 0, error: null };
  const timedOut = { exitCode: 1, error: 'codex_timeout' };
  assert.equal(turnPassed(completed, true), true);
  assert.equal(turnPassed(completed, false), false);
  assert.equal(turnPassed(timedOut, true), false);
});

test('read and write delegate to isCompletedTurn', () => {
  const fixture = FIXTURES[0];
  const cache = {};
  const failed = { exitCode: 1, error: 'spawn codex ENOENT', text: '' };
  assert.equal(writeCachedTurn(cache, fixture, 'cheap', failed), false);
  assert.equal(cache[cacheKey(fixture, 'cheap')], undefined);
  assert.equal(readCachedTurn(cache, fixture, 'cheap'), null);

  cache[cacheKey(fixture, 'cheap')] = failed;
  assert.equal(readCachedTurn(cache, fixture, 'cheap'), null);

  const completed = { exitCode: 0, error: null, text: 'function reverseString(s) { return s; }' };
  assert.equal(writeCachedTurn(cache, fixture, 'cheap', completed), true);
  assert.deepEqual(readCachedTurn(cache, fixture, 'cheap'), completed);
});
