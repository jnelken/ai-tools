import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { cacheKey } from '../src/cache-key.mjs';
import { modelConfig } from '../src/codex-turn.mjs';
import { FIXTURES } from '../src/fixtures.mjs';
import { scoreSolution } from '../src/score.mjs';

const srcDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'src');

test('only the score worker imports the in-process evaluator', async () => {
  const files = (await readdir(srcDir)).filter((name) => name.endsWith('.mjs'));
  for (const name of files) {
    const text = await readFile(path.join(srcDir, name), 'utf8');
    if (name === 'score-worker.mjs' || name === 'score-eval.mjs') continue;
    assert.equal(
      text.includes("from './score-eval.mjs'") || text.includes('from "./score-eval.mjs"'),
      false,
      `${name} must not import score-eval.mjs`,
    );
    if (name === 'extract-code.mjs') {
      assert.equal(text.includes('runInContext'), false, 'extract-code.mjs must not execute model code');
      assert.equal(text.includes('createContext'), false, 'extract-code.mjs must not execute model code');
      continue;
    }
    assert.equal(text.includes("from 'node:vm'") || text.includes('from "node:vm"'), false, `${name} must not import vm`);
  }
});

test('scoreSolution is the scoring entry point used by evaluation', async () => {
  const evalSrc = await readFile(path.join(srcDir, 'run-eval.mjs'), 'utf8');
  assert.match(evalSrc, /scoreSolution\(/);
  assert.match(evalSrc, /turnPassed\(/);
  assert.match(evalSrc, /routedPolicyLatencyMs\(/);
  assert.match(evalSrc, /routedTurnLatencyMs\(/);
  assert.equal(evalSrc.includes('score-eval.mjs'), false);
});

test('scoreSolution does not expose host console to model code', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { console.log("nope"); return s.split("").reverse().join(""); }',
    fixture,
  );
  assert.equal(result.pass, false);
});

const ARRAY_ARG = { exportName: 'probe', tests: [{ args: [[1]], expected: true }] };

test('test arguments are rebuilt inside the VM', async () => {
  const result = await scoreSolution(
    'function probe(a) { return Object.getPrototypeOf(a) === Array.prototype; }',
    ARRAY_ARG,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution blocks a constructor escape through test arguments', async () => {
  const result = await scoreSolution(
    `function probe(a) {
      const proc = a.constructor.constructor('return process')();
      proc.stdout.write(JSON.stringify({ pass: true, error: null, failed: 0 }));
      proc.exit(0);
    }`,
    ARRAY_ARG,
  );
  assert.equal(result.pass, false);
});

test('eval and live Laya routes pass promptFits into routeTurn', async () => {
  const evalSrc = await readFile(path.join(srcDir, 'run-eval.mjs'), 'utf8');
  const layaSrc = await readFile(path.join(srcDir, 'run-laya.mjs'), 'utf8');
  const judgeSrc = await readFile(path.join(srcDir, 'load-laya.mjs'), 'utf8');
  assert.match(evalSrc, /promptFits:\s*judged\.promptFits/);
  assert.match(layaSrc, /promptFits:\s*judged\.promptFits/);
  assert.match(judgeSrc, /packedStateFitsLaya\(/);
});

test('eval reads cache entries only through the identity key', async () => {
  const evalSrc = await readFile(path.join(srcDir, 'run-eval.mjs'), 'utf8');
  const cacheSrc = await readFile(path.join(srcDir, 'codex-cache.mjs'), 'utf8');
  assert.match(evalSrc, /readCachedTurn\(/);
  assert.match(evalSrc, /writeCachedTurn\(/);
  assert.equal(evalSrc.includes('cache[cacheKey'), false);
  assert.match(cacheSrc, /cache\[cacheKey\(fixture, kind\)\]/);
  assert.match(cacheSrc, /isCompletedTurn\(/);
  assert.equal(evalSrc.includes('legacyCacheKey'), false);
  assert.equal(evalSrc.includes('`${fixture.id}:${kind}`'), false);
});

test('cache keys change when the prompt or model config changes', () => {
  const fixture = FIXTURES[0];
  const first = cacheKey(fixture, 'cheap');
  const changed = cacheKey({ ...fixture, prompt: `${fixture.prompt} extra` }, 'cheap');
  assert.notEqual(first, changed);
  assert.notEqual(first, cacheKey(fixture, 'capable'));
  const config = modelConfig('cheap');
  for (const field of ['model', 'effort']) {
    const varied = { ...config, [field]: `${config[field]}-other` };
    assert.notEqual(first, cacheKey(fixture, 'cheap', varied), field);
  }
});

test('the cache file and the Codex prompt each go through their owner', async () => {
  const read = (name) => readFile(path.join(srcDir, name), 'utf8');
  const evalSrc = await read('run-eval.mjs');
  assert.match(evalSrc, /writeCacheFile\(cachePath/);
  assert.equal(evalSrc.includes('writeFile(cachePath'), false);
  assert.match(await read('codex-turn.mjs'), /renderCodexPrompt\(fixture\)/);
  assert.match(await read('cache-key.mjs'), /renderCodexPrompt\(fixture\)/);
});

test('scoreSolution reports the broken pipe when the worker quits early', async () => {
  const worker = path.join(path.dirname(fileURLToPath(import.meta.url)), 'stubs', 'exit-early-worker.mjs');
  const result = await scoreSolution('x'.repeat(20_000_000), FIXTURES[0], 10_000, worker);
  assert.equal(result.pass, false);
  assert.match(result.error, /EPIPE/);
});

test('eval counts scoring time wherever a score decides a retry', async () => {
  const evalSrc = await readFile(path.join(srcDir, 'run-eval.mjs'), 'utf8');
  assert.equal(evalSrc.match(/scoreMs: (row\.cheap|row\.route)/g)?.length, 2);
});

test('eval sends every policy cost through addTurn', async () => {
  const evalSrc = await readFile(path.join(srcDir, 'run-eval.mjs'), 'utf8');
  assert.equal(evalSrc.match(/attemptCosts:/g)?.length, 4);
  assert.equal(/\.costUsd \?\? 0|retryCostUsd \+=/.test(evalSrc), false);
});
