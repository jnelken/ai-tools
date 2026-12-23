import assert from 'node:assert/strict';
import test from 'node:test';
import {
  addTurn,
  emptyTotals,
  summarizeTotals,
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

test('addTurn owns cost totals and never prices missing usage as free', () => {
  const table = [
    { costs: [1], complete: true, cost: 1, known: 1, retries: 0, retryCost: 0 },
    { costs: [1, 2], complete: true, cost: 3, known: 3, retries: 1, retryCost: 2 },
    { costs: [null], complete: false, cost: null, known: 0, retries: 0, retryCost: 0 },
    { costs: [null, 2], complete: false, cost: null, known: 2, retries: 1, retryCost: 2 },
    { costs: [1, null], complete: false, cost: null, known: 1, retries: 1, retryCost: null },
  ];
  for (const row of table) {
    const got = summarizeTotals(
      addTurn(emptyTotals(), { pass: true, latencyMs: 1, attemptCosts: row.costs }),
    );
    assert.deepEqual(
      [got.costComplete, got.costUsd, got.knownCostUsd, got.retries, got.retryCostUsd],
      [row.complete, row.cost, row.known, row.retries, row.retryCost],
      JSON.stringify(row.costs),
    );
  }
});
