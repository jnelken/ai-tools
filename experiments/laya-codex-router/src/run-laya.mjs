import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { FIXTURES } from './fixtures.mjs';
import { judgeFixture, loadPinnedLaya } from './load-laya.mjs';
import { routeTurn } from './router.mjs';

const root = path.dirname(fileURLToPath(import.meta.url));
const resultsDir = path.join(root, '..', 'results');

const loaded = await loadPinnedLaya();
const rows = [];
for (const fixture of FIXTURES) {
  if (!loaded.ok) {
    rows.push({
      id: fixture.id,
      label: fixture.label,
      route: routeTurn({ loadOk: false, error: loaded.error }),
    });
    continue;
  }
  const judged = await judgeFixture(loaded.laya, fixture);
  rows.push({
    id: fixture.id,
    label: fixture.label,
    difficulty: fixture.difficulty,
    judged,
    route: routeTurn({
      loadOk: true,
      parsed: judged.parsed,
      promptFits: judged.promptFits,
    }),
  });
}
if (loaded.ok) await loaded.laya.close();

const report = {
  ranAt: new Date().toISOString(),
  load: loaded.ok
    ? { ok: true, loadMs: loaded.loadMs, modelDir: loaded.modelDir }
    : { ok: false, error: loaded.error, loadMs: loaded.loadMs },
  rows,
};

await mkdir(resultsDir, { recursive: true });
await writeFile(
  path.join(resultsDir, 'laya.json'),
  `${JSON.stringify(report, null, 2)}\n`,
);
console.log(JSON.stringify(report, null, 2));
if (!loaded.ok) process.exit(1);
