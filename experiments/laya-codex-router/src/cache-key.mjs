import { createHash } from 'node:crypto';
import { renderCodexPrompt } from './codex-prompt.mjs';
import { modelConfig } from './codex-turn.mjs';

export function cacheKey(fixture, kind, config = modelConfig(kind)) {
  const { model, effort } = config;
  const material = JSON.stringify({
    id: fixture.id,
    prompt: renderCodexPrompt(fixture),
    exportName: fixture.exportName,
    tests: fixture.tests,
    model,
    effort,
  });
  const digest = createHash('sha256').update(material).digest('hex').slice(0, 16);
  return `${fixture.id}:${kind}:${digest}`;
}
