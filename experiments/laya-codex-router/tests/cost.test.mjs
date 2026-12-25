import assert from 'node:assert/strict';
import test from 'node:test';
import { costUsd, runCodexTurn } from '../src/codex-turn.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

test('costUsd prices uncached input and output without double-counting reasoning', () => {
  const cost = costUsd('gpt-6-sol', {
    input_tokens: 1000,
    cached_input_tokens: 200,
    output_tokens: 50,
    reasoning_output_tokens: 40,
  });
  // 800 * 2.00 + 200 * 0.20 + 50 * 10.00, per million
  assert.equal(cost, (800 * 2 + 200 * 0.2 + 50 * 10) / 1_000_000);
});

test('runCodexTurn returns a failed turn when codex cannot spawn', async () => {
  const originalPath = process.env.PATH;
  process.env.PATH = '/nonexistent-laya-codex-router';
  try {
    const turn = await runCodexTurn('cheap', FIXTURES[0]);
    assert.notEqual(turn.exitCode, 0);
    assert.ok(turn.error);
  } finally {
    process.env.PATH = originalPath;
  }
});

test('runCodexTurn accepts a zero-exit stream that emits turn.completed', async () => {
  const turn = await runCodexTurn('cheap', FIXTURES[0], {
    command: process.execPath,
    args: [
      '-e',
      [
        'console.log(JSON.stringify({type:"item.completed",item:{type:"agent_message",text:"function reverseString(s){return s}"}}));',
        'console.log(JSON.stringify({type:"turn.completed",usage:{input_tokens:10,output_tokens:4}}));',
      ].join(''),
    ],
  });
  assert.equal(turn.exitCode, 0);
  assert.equal(turn.completed, true);
  assert.equal(turn.error, null);
  assert.equal(turn.usage.output_tokens, 4);
});

test('runCodexTurn fails a zero-exit stream that never emits turn.completed', async () => {
  const turn = await runCodexTurn('cheap', FIXTURES[0], {
    command: process.execPath,
    args: [
      '-e',
      'console.log(JSON.stringify({type:"item.completed",item:{type:"agent_message",text:"function reverseString(s){return s}"}}));',
    ],
  });
  assert.notEqual(turn.exitCode, 0);
  assert.equal(turn.completed, false);
  assert.ok(turn.error);
});

test('runCodexTurn fails a turn that exits 0 after the timeout SIGTERM', async () => {
  const turn = await runCodexTurn('cheap', FIXTURES[0], {
    command: process.execPath,
    args: [
      '-e',
      [
        'process.on("SIGTERM", () => {',
        'process.stdout.write(JSON.stringify({type:"turn.completed",usage:{input_tokens:1,output_tokens:1}})+"\\n", () => process.exit(0));',
        '});',
        'setInterval(() => {}, 1000);',
      ].join(''),
    ],
    timeoutMs: 1000,
    hardKillMs: 1000,
  });
  // Usage proves the handler's completion event arrived after the timeout.
  assert.deepEqual(turn.usage, { input_tokens: 1, output_tokens: 1 });
  assert.notEqual(turn.exitCode, 0);
  assert.equal(turn.completed, false);
  assert.equal(turn.error, 'codex_timeout');
});

test('costUsd leaves incomplete or malformed usage unpriced', () => {
  for (const usage of [
    {},
    { input_tokens: 10 },
    { output_tokens: 10 },
    { input_tokens: '10', output_tokens: 1 },
    { input_tokens: 10, output_tokens: -1 },
    { input_tokens: 10, output_tokens: 1, cached_input_tokens: 11 },
    { input_tokens: 10, output_tokens: 1.5 },
    { input_tokens: 10, output_tokens: 1, cached_input_tokens: Number.NaN },
  ]) {
    assert.equal(costUsd('gpt-6-sol', usage), null, JSON.stringify(usage));
  }
});
