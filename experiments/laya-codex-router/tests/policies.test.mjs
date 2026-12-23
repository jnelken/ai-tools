import assert from 'node:assert/strict';
import test from 'node:test';
import { aggregatePolicies } from '../src/policies.mjs';

// Luna fails without usage, so both retrying policies must pay for Sol.
const ROW = {
  laya: { latencyMs: 100 },
  route: { model: 'cheap' },
  cheap: { pass: false, costUsd: null, latencyMs: 1000, scoreMs: 40 },
  capable: { pass: true, costUsd: 2, latencyMs: 3000 },
  routed: { retried: true, finalPass: true },
};

test('retry policies count scoring time, the Sol retry, and unpriced Luna', () => {
  const summary = aggregatePolicies([ROW], 500);
  for (const [name, latencyMs] of [
    ['cheapThenRetry', 1000 + 40 + 3000],
    ['layaRouted', 500 + 100 + 1000 + 40 + 3000],
  ]) {
    const got = summary[name];
    assert.deepEqual(
      [got.latencyMs, got.costComplete, got.costUsd, got.knownCostUsd, got.retryCostUsd],
      [latencyMs, false, null, 2, 2],
      name,
    );
  }
});

test('single-model policies charge neither scoring nor a retry', () => {
  const summary = aggregatePolicies([ROW], 500);
  assert.deepEqual(
    [summary.alwaysCapable.latencyMs, summary.alwaysCapable.costUsd],
    [3000, 2],
  );
  assert.deepEqual(
    [summary.alwaysCheap.latencyMs, summary.alwaysCheap.costUsd],
    [1000, null],
  );
});
