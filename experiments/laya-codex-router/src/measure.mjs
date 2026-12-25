import { turnPassed } from './codex-cache.mjs';
import { costUsd } from './codex-turn.mjs';
import { scoreSolution } from './score.mjs';

/** Score one Codex turn and time the scoring, which gates any retry. */
export async function scoredTurn(turn, fixture, { score = scoreSolution, now = Date.now } = {}) {
  const started = now();
  const scored = await score(turn.text, fixture);
  return {
    ...turn,
    scoreMs: now() - started,
    costUsd: costUsd(turn.model, turn.usage),
    pass: turnPassed(turn, scored.pass),
    scoreError: scored.error,
  };
}

/** The per-fixture record that policy aggregation replays. */
export function measuredRow({ fixture, judged, route, cheap, capable }) {
  const first = route.model === 'cheap' ? cheap : capable;
  const retry = route.model === 'cheap' && !cheap.pass ? capable : null;
  return {
    id: fixture.id,
    label: fixture.label,
    difficulty: fixture.difficulty,
    laya: judged,
    route,
    cheap: {
      pass: cheap.pass,
      costUsd: cheap.costUsd,
      latencyMs: cheap.latencyMs,
      scoreMs: cheap.scoreMs,
    },
    capable: {
      pass: capable.pass,
      costUsd: capable.costUsd,
      latencyMs: capable.latencyMs,
    },
    routed: {
      firstModel: route.model,
      firstPass: first.pass,
      retried: Boolean(retry),
      finalPass: retry ? retry.pass : first.pass,
    },
  };
}
