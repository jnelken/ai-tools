import { cacheKey } from './cache-key.mjs';

/**
 * Cache owner for Codex turns. Only a completed CLI turn may be reused.
 * Test failures still count as completed: the model answered. Spawn errors,
 * timeouts, and non-zero exits must be retried on the next eval.
 */
export function isCompletedTurn(turn) {
  return Boolean(turn) && turn.exitCode === 0 && !turn.error;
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
