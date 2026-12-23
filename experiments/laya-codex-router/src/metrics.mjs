export function emptyTotals() {
  return {
    fixtures: 0,
    passed: 0,
    costUsd: 0,
    latencyMs: 0,
    retries: 0,
    retryCostUsd: 0,
  };
}

export function addTurn(totals, turn) {
  totals.fixtures += 1;
  if (turn.pass) totals.passed += 1;
  totals.costUsd += turn.costUsd ?? 0;
  totals.latencyMs += turn.latencyMs ?? 0;
  return totals;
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
