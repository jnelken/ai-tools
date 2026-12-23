import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ANSWER_CONFIDENCE_THRESHOLD } from './constants.mjs';
import { costUsd, runCodexTurn } from './codex-turn.mjs';
import { FIXTURES } from './fixtures.mjs';
import { judgeFixture, loadPinnedLaya } from './load-laya.mjs';
import {
  addTurn,
  emptyTotals,
  quality,
  roundMoney,
  routedPolicyLatencyMs,
  routedTurnLatencyMs,
} from './metrics.mjs';
import { routeTurn } from './router.mjs';
import {
  readCachedTurn,
  turnPassed,
  writeCacheFile,
  writeCachedTurn,
} from './codex-cache.mjs';
import { scoreSolution } from './score.mjs';

const root = path.dirname(fileURLToPath(import.meta.url));
const resultsDir = path.join(root, '..', 'results');
const cachePath = path.join(resultsDir, 'codex-cache.json');

async function readCache() {
  try {
    return JSON.parse(await readFile(cachePath, 'utf8'));
  } catch {
    return {};
  }
}

async function scoredTurn(turn, fixture) {
  const started = Date.now();
  const scored = await scoreSolution(turn.text, fixture);
  return {
    ...turn,
    scoreMs: Date.now() - started,
    costUsd: costUsd(turn.model, turn.usage),
    pass: turnPassed(turn, scored.pass),
    scoreError: scored.error,
  };
}

await mkdir(resultsDir, { recursive: true });
const cache = await readCache();
const loaded = await loadPinnedLaya();
const rows = [];

for (const fixture of FIXTURES) {
  const judged = loaded.ok
    ? await judgeFixture(loaded.laya, fixture)
    : { ok: false, parsed: { ok: false }, error: loaded.error, latencyMs: 0 };
  const route = routeTurn({
    loadOk: loaded.ok && judged.ok,
    error: judged.error,
    parsed: judged.parsed,
    promptFits: judged.promptFits,
  });

  let cheap = readCachedTurn(cache, fixture, 'cheap');
  let capable = readCachedTurn(cache, fixture, 'capable');
  if (!cheap) {
    cheap = await runCodexTurn('cheap', fixture);
  }
  if (!capable) {
    capable = await runCodexTurn('capable', fixture);
  }
  cheap = await scoredTurn(cheap, fixture);
  capable = await scoredTurn(capable, fixture);
  writeCachedTurn(cache, fixture, 'cheap', cheap);
  writeCachedTurn(cache, fixture, 'capable', capable);
  await writeCacheFile(cachePath, cache, FIXTURES);

  const first = route.model === 'cheap' ? cheap : capable;
  let retry = null;
  if (route.model === 'cheap' && !cheap.pass) {
    retry = capable;
  }

  rows.push({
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
  });
}

if (loaded.ok) await loaded.laya.close();

const alwaysCapable = emptyTotals();
const alwaysCheap = emptyTotals();
const cheapThenRetry = emptyTotals();
const routed = emptyTotals();
for (const row of rows) {
  addTurn(alwaysCapable, {
    pass: row.capable.pass,
    costUsd: row.capable.costUsd,
    latencyMs: row.capable.latencyMs,
  });
  addTurn(alwaysCheap, {
    pass: row.cheap.pass,
    costUsd: row.cheap.costUsd,
    latencyMs: row.cheap.latencyMs,
  });
  const cheapRetry = !row.cheap.pass;
  addTurn(cheapThenRetry, {
    pass: cheapRetry ? row.capable.pass : row.cheap.pass,
    costUsd: (row.cheap.costUsd ?? 0) + (cheapRetry ? row.capable.costUsd ?? 0 : 0),
    latencyMs: routedTurnLatencyMs({
      firstMs: row.cheap.latencyMs,
      scoreMs: row.cheap.scoreMs,
      retryMs: cheapRetry ? row.capable.latencyMs : 0,
    }),
  });
  if (cheapRetry) {
    cheapThenRetry.retries += 1;
    cheapThenRetry.retryCostUsd += row.capable.costUsd ?? 0;
  }
  const first = row.route.model === 'cheap' ? row.cheap : row.capable;
  addTurn(routed, {
    pass: row.routed.finalPass,
    costUsd: (first.costUsd ?? 0) + (row.routed.retried ? row.capable.costUsd ?? 0 : 0),
    latencyMs: routedTurnLatencyMs({
      judgeMs: row.laya.latencyMs,
      firstMs: first.latencyMs,
      scoreMs: row.route.model === 'cheap' ? row.cheap.scoreMs : 0,
      retryMs: row.routed.retried ? row.capable.latencyMs : 0,
    }),
  });
  if (row.routed.retried) {
    routed.retries += 1;
    routed.retryCostUsd += row.capable.costUsd ?? 0;
  }
}
routed.latencyMs = routedPolicyLatencyMs(routed.latencyMs, loaded.loadMs);

const labelHits = rows.filter((row) => row.route.model === row.label).length;
const report = {
  ranAt: new Date().toISOString(),
  threshold: ANSWER_CONFIDENCE_THRESHOLD,
  load: loaded.ok
    ? { ok: true, loadMs: loaded.loadMs }
    : { ok: false, error: loaded.error },
  summary: {
    fixtures: rows.length,
    labelAgreement: labelHits / rows.length,
    alwaysCapable: {
      ...alwaysCapable,
      quality: quality(alwaysCapable),
      costUsd: roundMoney(alwaysCapable.costUsd),
    },
    alwaysCheap: {
      ...alwaysCheap,
      quality: quality(alwaysCheap),
      costUsd: roundMoney(alwaysCheap.costUsd),
    },
    cheapThenRetry: {
      ...cheapThenRetry,
      quality: quality(cheapThenRetry),
      costUsd: roundMoney(cheapThenRetry.costUsd),
      retryCostUsd: roundMoney(cheapThenRetry.retryCostUsd),
    },
    layaRouted: {
      ...routed,
      quality: quality(routed),
      costUsd: roundMoney(routed.costUsd),
      retryCostUsd: roundMoney(routed.retryCostUsd),
    },
  },
  rows,
};

await mkdir(resultsDir, { recursive: true });
await writeFile(
  path.join(resultsDir, 'latest.json'),
  `${JSON.stringify(report, null, 2)}\n`,
);
console.log(JSON.stringify(report.summary, null, 2));
