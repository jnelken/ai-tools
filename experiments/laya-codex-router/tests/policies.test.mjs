import assert from 'node:assert/strict';
import test from 'node:test';
import { CAPABLE_MODEL, CHEAP_MODEL } from '../src/constants.mjs';
import { measuredRow, scoredTurn } from '../src/measure.mjs';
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

test('measured rows carry scoring time and the Sol cost into both retry policies', async () => {
  const usage = { input_tokens: 1_000_000, output_tokens: 0 };
  const base = { exitCode: 0, error: null, completed: true, usage, latencyMs: 1000 };
  const fixture = { id: 'f', label: 'cheap', difficulty: 'easy' };
  let clock = 0;
  const measure = (model, pass) =>
    scoredTurn({ ...base, model, text: '' }, fixture, {
      score: async () => {
        clock += 40;
        return { pass, error: null };
      },
      now: () => clock,
    });
  const cheap = await measure(CHEAP_MODEL, false);
  const capable = await measure(CAPABLE_MODEL, true);
  const row = measuredRow({
    fixture,
    judged: { latencyMs: 100 },
    route: { model: 'cheap' },
    cheap,
    capable,
  });
  const summary = aggregatePolicies([row], 0);
  for (const [name, latencyMs] of [
    ['cheapThenRetry', 2040],
    ['layaRouted', 2140],
  ]) {
    const got = summary[name];
    assert.deepEqual(
      [got.latencyMs, got.knownCostUsd, got.retryCostUsd],
      [latencyMs, 2.1, 2],
      name,
    );
  }
});
