import { ANSWER_CONFIDENCE_THRESHOLD } from './constants.mjs';

/**
 * Single owner of the routing side effect: which coding model gets the turn.
 *
 * Invariant: every path that cannot prove a confident cheap answer returns
 * `capable`. That includes load failure, judge error, missing fields,
 * confidence below the gate, and a current prompt that does not fit Laya's
 * state budget. Owner: decideRoute().
 */
export function decideRoute(input, threshold = ANSWER_CONFIDENCE_THRESHOLD) {
  if (input?.promptFits === false) {
    return { model: 'capable', reason: 'prompt_overflow' };
  }
  if (!input || input.layaOk !== true) {
    return {
      model: 'capable',
      reason: input?.error ? 'fallback_error' : 'fallback_load',
    };
  }

  const confidence = input.answerConfidence;
  const choice = input.routeChoice;
  if (choice !== 'cheap' && choice !== 'capable') {
    return { model: 'capable', reason: 'invalid_output' };
  }
  if (
    typeof confidence !== 'number' ||
    !Number.isFinite(confidence) ||
    confidence < 0 ||
    confidence > 1
  ) {
    return { model: 'capable', reason: 'invalid_output' };
  }
  if (confidence < threshold) {
    return { model: 'capable', reason: 'low_confidence' };
  }
  if (choice === 'cheap') {
    return { model: 'cheap', reason: 'laya_cheap' };
  }
  return { model: 'capable', reason: 'laya_capable' };
}

export function parseLayaAnswers(result) {
  const answers = result?.answers;
  if (!answers || typeof answers !== 'object') {
    return { ok: false, error: 'missing_answers' };
  }
  const route = answers.route;
  const difficulty = answers.difficulty;
  const needsCapable = answers.needs_capable;
  const reason = answers.reason;
  if (!route || typeof route.choice !== 'string') {
    return { ok: false, error: 'missing_route' };
  }
  return {
    ok: true,
    routeChoice: route.choice,
    answerConfidence:
      typeof route.answer_confidence === 'number'
        ? route.answer_confidence
        : Number.NaN,
    routeProbabilities: route.probabilities ?? null,
    difficultyScore:
      typeof difficulty?.score === 'number' ? difficulty.score : null,
    needsCapable:
      typeof needsCapable?.noul === 'number' ? needsCapable.noul : null,
    reasonChoice: typeof reason?.choice === 'string' ? reason.choice : null,
  };
}

/** Eval and live wrappers both enter the owner through this function. */
export function routeTurn({ loadOk, error, parsed, promptFits }) {
  if (promptFits === false) {
    return decideRoute({ layaOk: true, promptFits: false });
  }
  if (!loadOk) {
    return decideRoute({ layaOk: false, error: error ?? null });
  }
  if (!parsed?.ok) {
    return decideRoute({
      layaOk: true,
      routeChoice: null,
      answerConfidence: Number.NaN,
    });
  }
  return decideRoute({
    layaOk: true,
    routeChoice: parsed.routeChoice,
    answerConfidence: parsed.answerConfidence,
  });
}
