/**
 * Difficulty questions for one coding turn.
 *
 * Option text is kept short so every choice fits Laya's 192-token head limit.
 * Reason codes live in the instructions so the judge has a closed vocabulary.
 */

export const ROUTE_INSTRUCTIONS =
  'Which coding model should take this turn? cheap = a small model is enough. capable = the turn needs the stronger model. Prefer capable when the request is ambiguous, multi-step, or correctness is hard to check from the prompt alone.';

export const ROUTE_CRITERIA = {
  cheap: 'local, well-specified, mechanical coding work',
  capable: 'hard reasoning, ambiguous bugs, design, or multi-step work',
};

export const DIFFICULTY_INSTRUCTIONS =
  'How hard is this coding turn for a small model?';

export const DIFFICULTY_CRITERIA = [
  'trivial: one obvious edit',
  'easy: a short well-specified function',
  'moderate: several interacting rules',
  'hard: non-obvious algorithm or bug',
  'expert: design, concurrency, or incomplete context',
];

export const NEEDS_CAPABLE_INSTRUCTIONS =
  'Does this coding turn need the more capable model to be likely to succeed on the first try?';

export const NEEDS_CAPABLE_CRITERIA = {
  true: 'a small model is likely to fail or need a retry',
  false: 'a small model is likely to succeed',
};

export const REASON_INSTRUCTIONS =
  'What is the main reason this turn is easy or hard? Reason codes: mechanical, local_bugfix, multi_rule, algorithm, debugging, design, incomplete_context.';

export const REASON_CRITERIA = {
  mechanical: 'rename, format, or copy a clear snippet',
  local_bugfix: 'one function with a clear expected behavior',
  multi_rule: 'several interacting requirements',
  algorithm: 'non-obvious algorithm or data structure',
  debugging: 'find and fix a bug from failing behavior',
  design: 'API, architecture, or tradeoff choice',
  incomplete_context: 'the prompt omits facts needed to be sure',
};

export function difficultyQuestions() {
  return {
    route: {
      type: 'choice',
      instructions: ROUTE_INSTRUCTIONS,
      criteria: ROUTE_CRITERIA,
    },
    difficulty: {
      type: 'score',
      instructions: DIFFICULTY_INSTRUCTIONS,
      criteria: DIFFICULTY_CRITERIA,
    },
    needs_capable: {
      type: 'noul',
      instructions: NEEDS_CAPABLE_INSTRUCTIONS,
      criteria: NEEDS_CAPABLE_CRITERIA,
    },
    reason: {
      type: 'choice',
      instructions: REASON_INSTRUCTIONS,
      criteria: REASON_CRITERIA,
    },
  };
}
