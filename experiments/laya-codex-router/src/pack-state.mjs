import { STATE_TOKEN_BUDGET } from './constants.mjs';

const AVG_CHARS_PER_TOKEN = 4;

/** Prior turns of a fixture, shared by the Laya state and the Codex prompt. */
export function contextTurns(fixture) {
  return (fixture.context ?? []).map((item) => ({
    role: item.role === 'assistant' ? 'assistant' : 'user',
    content: String(item.content ?? ''),
  }));
}

/**
 * Build a Laya list state. List states keep the newest end when truncated to
 * 512 tokens, so the current prompt is last.
 *
 * A character budget is used because the spike must still pack state when the
 * tokenizer is unavailable. 4 chars/token is conservative for English.
 */
export function packState(fixture, tokenBudget = STATE_TOKEN_BUDGET) {
  const charBudget = tokenBudget * AVG_CHARS_PER_TOKEN;
  const turns = contextTurns(fixture);
  turns.push({
    role: 'user',
    content: String(fixture.judgePrompt ?? fixture.prompt ?? ''),
  });

  const kept = [];
  let used = 0;
  for (let i = turns.length - 1; i >= 0; i -= 1) {
    const serialized = JSON.stringify(turns[i]);
    if (kept.length > 0 && used + serialized.length > charBudget) break;
    kept.push(turns[i]);
    used += serialized.length;
  }
  kept.reverse();
  return kept;
}

export function packedCharCount(state) {
  return JSON.stringify(state).length;
}

export function packedCharBudget(tokenBudget = STATE_TOKEN_BUDGET) {
  return tokenBudget * AVG_CHARS_PER_TOKEN;
}

/**
 * True only when the packed list still contains the complete current prompt
 * and the serialized state fits the character budget. An oversized prompt is
 * kept by packState() so it is not silently dropped, but it does not fit.
 */
export function currentPromptFits(fixture, tokenBudget = STATE_TOKEN_BUDGET) {
  const prompt = String(fixture.judgePrompt ?? fixture.prompt ?? '');
  const state = packState(fixture, tokenBudget);
  return (
    state.at(-1)?.content === prompt &&
    packedCharCount(state) <= packedCharBudget(tokenBudget)
  );
}
