import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { confirmEnvironment, judgeFixture, loadPinnedLaya } from './load-laya.mjs';
import { FIXTURES } from './fixtures.mjs';

const root = path.dirname(fileURLToPath(import.meta.url));
const resultsDir = path.join(root, '..', 'results');

const env = await confirmEnvironment();
const loaded = await loadPinnedLaya();
let sample = null;
if (loaded.ok) {
  sample = await judgeFixture(loaded.laya, FIXTURES[0]);
  await loaded.laya.close();
}

const report = {
  confirmedAt: new Date().toISOString(),
  env,
  load: loaded.ok
    ? { ok: true, loadMs: loaded.loadMs, modelDir: loaded.modelDir }
    : { ok: false, loadMs: loaded.loadMs, error: loaded.error },
  sample,
};

await mkdir(resultsDir, { recursive: true });
const out = path.join(resultsDir, 'load.json');
await writeFile(out, `${JSON.stringify(report, null, 2)}\n`);
console.log(JSON.stringify(report, null, 2));
if (!loaded.ok) process.exit(1);
