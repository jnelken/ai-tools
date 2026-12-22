import assert from 'node:assert/strict';
import test from 'node:test';
import { packState } from '../src/pack-state.mjs';

test('packState puts the current prompt last', () => {
  const state = packState({
    prompt: 'current with output contract',
    judgePrompt: 'current',
    context: [{ role: 'user', content: 'older' }],
  });
  assert.equal(state.at(-1).content, 'current');
  assert.equal(state[0].content, 'older');
});

test('packState drops older turns when the budget is tight', () => {
  const state = packState(
    {
      prompt: 'KEEP-ME',
      context: [
        { role: 'user', content: 'x'.repeat(400) },
        { role: 'assistant', content: 'y'.repeat(400) },
      ],
    },
    20,
  );
  assert.equal(state.at(-1).content, 'KEEP-ME');
  assert.ok(state.length < 3);
});
