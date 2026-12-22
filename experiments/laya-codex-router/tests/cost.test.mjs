import assert from 'node:assert/strict';
import test from 'node:test';
import { costUsd } from '../src/codex-turn.mjs';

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
