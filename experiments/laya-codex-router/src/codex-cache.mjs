import { cacheKey } from './cache-key.mjs';

/**
 * Cache owner for Codex turns. Only a CLI turn that emitted `turn.completed`
 * may be reused or counted as quality. Test failures still count as completed:
 * the model answered. Spawn errors, timeouts, non-zero exits, and a zero exit
 * without that event must be retried on the next eval.
 *
 * Invariant: cache read/write and quality scoring all enter through this
 * function. Owner: isCompletedTurn().
 */
export function isCompletedTurn(turn) {
  if (!turn || turn.exitCode !== 0 || turn.error) return false;
  if (turn.completed === true) return true;
  // Rows written before `completed` existed recorded usage only from turn.completed.
  return turn.completed !== false && turn.usage != null;
}

/** Quality pass requires a completed CLI turn and a passing score. */
export function turnPassed(turn, scoredPass) {
  return isCompletedTurn(turn) && scoredPass === true;
}

export function readCachedTurn(cache, fixture, kind) {
  const turn = cache[cacheKey(fixture, kind)] ?? null;
  return isCompletedTurn(turn) ? turn : null;
}

export function writeCachedTurn(cache, fixture, kind, turn) {
  const key = cacheKey(fixture, kind);
  if (!isCompletedTurn(turn)) {
    delete cache[key];
    return false;
  }
  cache[key] = turn;
  return true;
}
