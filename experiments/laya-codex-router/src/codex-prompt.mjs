import { contextTurns } from './pack-state.mjs';

/**
 * Single owner of what a coding model is asked. Both the Codex call and the
 * cache key render through here, so a cached answer always matches its prompt.
 * The context is the same recent history Laya judges.
 */
const CODEX_INSTRUCTIONS = [
  'You are solving one isolated coding exercise.',
  'Do not read or write the repository. Do not run shell commands.',
];

export function renderCodexPrompt(fixture) {
  const history = contextTurns(fixture).map(
    (turn) => `${turn.role}: ${turn.content}`,
  );
  return [
    ...CODEX_INSTRUCTIONS,
    ...(history.length ? [`Earlier conversation:\n${history.join('\n')}`] : []),
    fixture.prompt,
  ].join('\n\n');
}
