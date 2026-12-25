/** Run grep and both Blink arms on the same frozen questions. */
import { execFileSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { homedir, totalmem } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  LAYA_MODEL_REPO,
  LAYA_MODEL_REVISION,
  LAYA_PACKAGE_VERSION,
} from '../../laya-codex-router/src/constants.mjs';
import { loadPinnedLaya } from '../../laya-codex-router/src/load-laya.mjs';
import {
  loadLayaTokenizer,
  resolveLayaModelDir,
} from '../../laya-codex-router/src/token-fit.mjs';
import { BENCH_REPOS } from './config.mjs';
import { grepSearch } from './grep.mjs';
import { createJudge } from './judge.mjs';
import { scoreRow, summarize } from './metrics.mjs';
import { recommend } from './recommend.mjs';
import { search } from './search.mjs';
import { loadSnapshot } from './snapshot.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const [questionsFile = 'bench/questions.json', outFile = 'results/bench.json'] =
  process.argv.slice(2);

function repoDir(name) {
  if (name === 'ai-tools') return path.resolve(root, '../..');
  const codeDir =
    process.env.BLINK_REPOS_DIR ??
    execFileSync(path.join(homedir(), '.ai-tools/bin/personal-code-dir'), { encoding: 'utf8' }).trim();
  return path.join(codeDir, name);
}

const questions = JSON.parse(await readFile(path.resolve(root, questionsFile), 'utf8'));

const snapshotStarted = performance.now();
const snapshots = Object.fromEntries(
  Object.entries(BENCH_REPOS).map(([name, sha]) => [name, loadSnapshot(repoDir(name), sha)]),
);
const snapshotMs = Math.round(performance.now() - snapshotStarted);

const loaded = await loadPinnedLaya();
// Token counts and prompt checks both need Laya's tokenizer. Without it Laya is
// unusable, and counts fall back to four characters per token.
const tokenizer = await loadLayaTokenizer(loaded.modelDir ?? resolveLayaModelDir()).catch(
  () => null,
);
const countTokens = tokenizer
  ? (text) => tokenizer.encode(text).length
  : (text) => Math.ceil(text.length / 4);
const judge = loaded.ok && tokenizer ? createJudge({ laya: loaded.laya, ...tokenizer }) : null;
const loadJudge = async () => {
  if (!judge) throw new Error(`load_failed: ${loaded.error ?? 'tokenizer unavailable'}`);
  return judge;
};
// One throwaway pass, so the first question does not pay for graph warm-up. A
// failure here shows up again per question, where search() handles it.
await judge?.rankNoul('warm up', [{ path: 'a', dir: null, summary: 'a' }]).catch(() => {});

const rows = [];
for (const question of questions) {
  const snapshot = snapshots[question.repo];
  const methods = {
    grep: async () => ({ method: 'grep', ...grepSearch({ snapshot, question: question.question }) }),
    'blink-noul': () => search({ question: question.question, mode: 'noul', snapshot, loadJudge }),
    'blink-choice': () => search({ question: question.question, mode: 'choice', snapshot, loadJudge }),
  };
  for (const [arm, runArm] of Object.entries(methods)) {
    const before = { ...(judge?.usage ?? { calls: 0, inputTokens: 0 }) };
    const started = performance.now();
    const result = await runArm();
    const ms = Math.round(performance.now() - started);
    const score = scoreRow({ question, result, files: snapshot.files, countTokens });
    rows.push({
      id: question.id,
      repo: question.repo,
      tag: question.tag,
      arm,
      method: result.method,
      ...score,
      ms,
      layaCalls: (judge?.usage.calls ?? 0) - before.calls,
      layaTokens: (judge?.usage.inputTokens ?? 0) - before.inputTokens,
      summaryFilesRead: result.summaryFilesRead ?? 0,
      rawGrepTokens: result.rawOutput === undefined ? null : countTokens(result.rawOutput),
      fallback: result.fallback ?? null,
      paths: result.paths,
      hops: result.hops ?? null,
    });
    process.stderr.write(`${question.id} ${arm} ${score.hit ? `hit@${score.rank}` : 'miss'} ${ms}ms\n`);
  }
}
await loaded.laya?.close();

const arms = ['grep', 'blink-noul', 'blink-choice'];
const of = (arm, keep = () => true) => summarize(rows.filter((r) => r.arm === arm && keep(r)));
const summary = Object.fromEntries(
  arms.map((arm) => [
    arm,
    {
      all: of(arm),
      ...Object.fromEntries(
        Object.keys(BENCH_REPOS)
          .filter((repo) => questions.some((q) => q.repo === repo))
          .map((repo) => [repo, of(arm, (r) => r.repo === repo)]),
      ),
      keyword: of(arm, (r) => r.tag === 'keyword'),
      paraphrase: of(arm, (r) => r.tag === 'paraphrase'),
    },
  ]),
);
const grepHits = new Set(rows.filter((r) => r.arm === 'grep' && r.hit).map((r) => r.id));
const rescues = (arm) =>
  rows.filter((r) => r.arm === arm && r.hit && !grepHits.has(r.id)).map((r) => r.id);
const better = ['blink-noul', 'blink-choice'].sort(
  (a, b) => summary[b].all.hits - summary[a].all.hits || summary[a].all.tokens - summary[b].all.tokens,
)[0];
const meta = {
  date: new Date().toISOString().slice(0, 10),
  node: process.version,
  platform: `${process.platform}/${process.arch}`,
  ramGb: Math.round(totalmem() / 1024 ** 3),
  laya: `${LAYA_PACKAGE_VERSION} ${LAYA_MODEL_REPO}@${LAYA_MODEL_REVISION}`,
  repos: Object.fromEntries(
    Object.entries(snapshots).map(([name, s]) => [name, { sha: s.sha, files: s.files.size }]),
  ),
  loadMs: loaded.loadMs,
  loaded: loaded.ok,
  tokenCounter: tokenizer ? 'laya-tokenizer' : 'chars/4',
  snapshotMs,
  betterArm: better,
  rescues: Object.fromEntries(['blink-noul', 'blink-choice'].map((a) => [a, rescues(a)])),
  recommendation: recommend({
    grep: summary.grep.all,
    blink: summary[better].all,
    rescues: rescues(better).length,
  }),
};

// One row per line keeps the committed file small and diffable.
const json = `{\n"meta": ${JSON.stringify(meta)},\n"summary": ${JSON.stringify(summary)},\n"rows": [\n${rows
  .map((row) => JSON.stringify(row))
  .join(',\n')}\n]\n}\n`;
await writeFile(path.resolve(root, outFile), json);
console.log(JSON.stringify({ meta, summary }, null, 1));
