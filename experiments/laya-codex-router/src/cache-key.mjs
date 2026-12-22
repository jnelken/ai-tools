import { createHash } from 'node:crypto';
import { modelConfig } from './codex-turn.mjs';

export function cacheKey(fixture, kind) {
  const { model, effort } = modelConfig(kind);
  const material = JSON.stringify({
    id: fixture.id,
    prompt: fixture.prompt,
    exportName: fixture.exportName,
    tests: fixture.tests,
    model,
    effort,
  });
  const digest = createHash('sha256').update(material).digest('hex').slice(0, 16);
  return `${fixture.id}:${kind}:${digest}`;
}

export function legacyCacheKey(fixture, kind) {
  return `${fixture.id}:${kind}`;
}
