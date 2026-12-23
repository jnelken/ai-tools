import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {
  isCompletedTurn,
  persistableCache,
  readCacheFile,
  readCachedTurn,
  turnPassed,
  writeCacheFile,
  writeCachedTurn,
} from '../src/codex-cache.mjs';
import { cacheKey } from '../src/cache-key.mjs';
import { renderCodexPrompt } from '../src/codex-prompt.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

const USAGE = { input_tokens: 10, output_tokens: 4 };

const TABLE = [
  { name: 'missing turn', turn: null, expected: false },
  { name: 'spawn failure', turn: { exitCode: 1, error: 'spawn codex ENOENT' }, expected: false },
  { name: 'timeout', turn: { exitCode: 1, error: 'codex_timeout' }, expected: false },
  {
    name: 'zero exit without turn.completed',
    turn: { exitCode: 0, error: null, completed: false, text: 'function reverseString(s) { return s; }' },
    expected: false,
  },
  {
    name: 'completed wrong answer',
    turn: { exitCode: 0, error: null, completed: true, pass: false },
    expected: true,
  },
  {
    name: 'completed pass',
    turn: { exitCode: 0, error: null, completed: true, pass: true },
    expected: true,
  },
  {
    name: 'legacy cache row with usage from turn.completed',
    turn: { exitCode: 0, error: null, usage: USAGE, pass: true },
    expected: true,
  },
];

test('isCompletedTurn owns cache reuse policy', () => {
  for (const row of TABLE) {
    assert.equal(isCompletedTurn(row.turn), row.expected, row.name);
  }
});

test('turnPassed requires a completed turn and a passing score', () => {
  const completed = { exitCode: 0, error: null, completed: true };
  const incomplete = { exitCode: 0, error: null, completed: false };
  const timedOut = { exitCode: 1, error: 'codex_timeout' };
  assert.equal(turnPassed(completed, true), true);
  assert.equal(turnPassed(completed, false), false);
  assert.equal(turnPassed(incomplete, true), false);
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

  const incomplete = {
    exitCode: 0,
    error: null,
    completed: false,
    text: 'function reverseString(s) { return s; }',
  };
  assert.equal(writeCachedTurn(cache, fixture, 'cheap', incomplete), false);
  assert.equal(readCachedTurn(cache, fixture, 'cheap'), null);

  const completed = {
    exitCode: 0,
    error: null,
    completed: true,
    text: 'function reverseString(s) { return s; }',
  };
  assert.equal(writeCachedTurn(cache, fixture, 'cheap', completed), true);
  assert.deepEqual(readCachedTurn(cache, fixture, 'cheap'), completed);
});

test('persistableCache keeps only current-key completed turns', () => {
  const [fixture] = FIXTURES;
  for (const row of TABLE) {
    const key = cacheKey(fixture, 'cheap');
    const kept = persistableCache({ [key]: row.turn }, [fixture]);
    assert.equal(key in kept, row.expected, row.name);
  }
  const done = { exitCode: 0, error: null, completed: true };
  assert.deepEqual(persistableCache({ 'stale:cheap:0000': done }, [fixture]), {});
});

test('renderCodexPrompt carries the context Laya judges and keys the cache', () => {
  const bare = { ...FIXTURES[0], context: [] };
  const withHistory = { ...bare, context: [{ role: 'assistant', content: 'prior-turn-marker' }] };
  assert.match(renderCodexPrompt(withHistory), /assistant: prior-turn-marker/);
  assert.notEqual(cacheKey(bare, 'cheap'), cacheKey(withHistory, 'cheap'));
});

test('readCacheFile treats anything but a JSON object as empty', async () => {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'laya-cache-'));
  const file = path.join(dir, 'cache.json');
  try {
    assert.deepEqual(await readCacheFile(file), {});
    for (const [text, expected] of [
      ['null', {}],
      ['[1]', {}],
      ['7', {}],
      ['not json', {}],
      ['{"a":1}', { a: 1 }],
    ]) {
      await writeFile(file, text);
      assert.deepEqual(await readCacheFile(file), expected, text);
    }
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('writeCacheFile puts only valid current-key rows on disk', async () => {
  const fixture = FIXTURES[0];
  const done = { exitCode: 0, error: null, completed: true };
  const cache = {
    [cacheKey(fixture, 'cheap')]: done,
    [cacheKey(fixture, 'capable')]: { exitCode: 0, error: null, completed: false },
    'reverse-string:cheap:stale': done,
  };
  const dir = await mkdtemp(path.join(os.tmpdir(), 'laya-cache-'));
  try {
    const file = path.join(dir, 'cache.json');
    await writeCacheFile(file, cache, [fixture]);
    assert.deepEqual(JSON.parse(await readFile(file, 'utf8')), {
      [cacheKey(fixture, 'cheap')]: done,
    });
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
