import {
  addTurn,
  emptyTotals,
  routedPolicyLatencyMs,
  routedTurnLatencyMs,
  summarizeTotals,
} from './metrics.mjs';

/** Totals for each policy, replayed over the per-fixture measurements. */
export function aggregatePolicies(rows, loadMs = 0) {
  const alwaysCapable = emptyTotals();
  const alwaysCheap = emptyTotals();
  const cheapThenRetry = emptyTotals();
  const routed = emptyTotals();
  for (const row of rows) {
    addTurn(alwaysCapable, {
      pass: row.capable.pass,
      attemptCosts: [row.capable.costUsd],
      latencyMs: row.capable.latencyMs,
    });
    addTurn(alwaysCheap, {
      pass: row.cheap.pass,
      attemptCosts: [row.cheap.costUsd],
      latencyMs: row.cheap.latencyMs,
    });
    const cheapRetry = !row.cheap.pass;
    addTurn(cheapThenRetry, {
      pass: cheapRetry ? row.capable.pass : row.cheap.pass,
      attemptCosts: [row.cheap.costUsd, ...(cheapRetry ? [row.capable.costUsd] : [])],
      latencyMs: routedTurnLatencyMs({
        firstMs: row.cheap.latencyMs,
        scoreMs: row.cheap.scoreMs,
        retryMs: cheapRetry ? row.capable.latencyMs : 0,
      }),
    });
    const first = row.route.model === 'cheap' ? row.cheap : row.capable;
    addTurn(routed, {
      pass: row.routed.finalPass,
      attemptCosts: [first.costUsd, ...(row.routed.retried ? [row.capable.costUsd] : [])],
      latencyMs: routedTurnLatencyMs({
        judgeMs: row.laya.latencyMs,
        firstMs: first.latencyMs,
        scoreMs: row.route.model === 'cheap' ? row.cheap.scoreMs : 0,
        retryMs: row.routed.retried ? row.capable.latencyMs : 0,
      }),
    });
  }
  routed.latencyMs = routedPolicyLatencyMs(routed.latencyMs, loadMs);

  return {
    alwaysCapable: summarizeTotals(alwaysCapable),
    alwaysCheap: summarizeTotals(alwaysCheap),
    cheapThenRetry: summarizeTotals(cheapThenRetry),
    layaRouted: summarizeTotals(routed),
  };
}
