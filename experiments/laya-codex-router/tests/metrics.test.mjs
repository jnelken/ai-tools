import assert from 'node:assert/strict';
import test from 'node:test';
import {
  routedPolicyLatencyMs,
  routedTurnLatencyMs,
} from '../src/metrics.mjs';

test('routedTurnLatencyMs adds judge, first model, and retry', () => {
  assert.equal(
    routedTurnLatencyMs({ judgeMs: 300, firstMs: 4000, retryMs: 5000 }),
    9300,
  );
  assert.equal(routedTurnLatencyMs({ judgeMs: 300, firstMs: 4000 }), 4300);
  assert.equal(
    routedTurnLatencyMs({ firstMs: 4000, scoreMs: 4000, retryMs: 5000 }),
    13000,
  );
});

test('routedPolicyLatencyMs includes one-time Laya load', () => {
  assert.equal(routedPolicyLatencyMs(81137, 1484), 82621);
  assert.equal(routedPolicyLatencyMs(81137, 0), 81137);
});
