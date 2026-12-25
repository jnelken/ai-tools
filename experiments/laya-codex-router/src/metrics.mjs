export function emptyTotals() {
  return {
    fixtures: 0,
    passed: 0,
    latencyMs: 0,
    retries: 0,
    knownCostUsd: 0,
    knownRetryCostUsd: 0,
    unpricedAttempts: 0,
    unpricedRetries: 0,
  };
}

/**
 * Single owner of policy cost totals. `attemptCosts` lists every model call the
 * policy made for one fixture: the first attempt, then the retry if any. A call
 * without token usage is counted as unpriced, never as free.
 */
export function addTurn(totals, { pass, latencyMs, attemptCosts }) {
  totals.fixtures += 1;
  if (pass) totals.passed += 1;
  totals.latencyMs += latencyMs ?? 0;
  attemptCosts.forEach((cost, attempt) => {
    const isRetry = attempt > 0;
    if (isRetry) totals.retries += 1;
    if (typeof cost !== 'number') {
      totals.unpricedAttempts += 1;
      if (isRetry) totals.unpricedRetries += 1;
      return;
    }
    totals.knownCostUsd += cost;
    if (isRetry) totals.knownRetryCostUsd += cost;
  });
  return totals;
}

/** Totals are null when incomplete; the known subtotal is reported separately. */
export function summarizeTotals(totals) {
  const costComplete = totals.unpricedAttempts === 0;
  return {
    fixtures: totals.fixtures,
    passed: totals.passed,
    quality: quality(totals),
    latencyMs: totals.latencyMs,
    retries: totals.retries,
    costComplete,
    costUsd: costComplete ? roundMoney(totals.knownCostUsd) : null,
    knownCostUsd: roundMoney(totals.knownCostUsd),
    retryCostUsd:
      totals.unpricedRetries === 0 ? roundMoney(totals.knownRetryCostUsd) : null,
    unpricedAttempts: totals.unpricedAttempts,
  };
}

/**
 * Per-turn latency of a routed or retrying policy: judge, the model that ran,
 * the scoring that decides whether to retry, and the retry if any.
 */
export function routedTurnLatencyMs({
  judgeMs = 0,
  firstMs = 0,
  scoreMs = 0,
  retryMs = 0,
} = {}) {
  return (judgeMs ?? 0) + (firstMs ?? 0) + (scoreMs ?? 0) + (retryMs ?? 0);
}

/** Cold routed policy latency includes the one-time Laya load. */
export function routedPolicyLatencyMs(turnLatencyMs, loadMs = 0) {
  return (turnLatencyMs ?? 0) + (loadMs ?? 0);
}

export function quality(totals) {
  if (!totals.fixtures) return 0;
  return totals.passed / totals.fixtures;
}

export function roundMoney(value) {
  return Number((value ?? 0).toFixed(6));
}
