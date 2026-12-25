/**
 * POST HOC, not part of the frozen protocol: added after results/bench.json to
 * see how much of Blink's standing depends on a baseline that favors big files.
 * Same questions, terms and file budget, ranked by BM25 (length-normalized).
 */
import { readFile, writeFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  loadLayaTokenizer,
  resolveLayaModelDir,
} from '../../laya-codex-router/src/token-fit.mjs';
import { BENCH_REPOS, FILE_BUDGET } from './config.mjs';
import { searchTerms } from './grep.mjs';
import { scoreRow, summarize } from './metrics.mjs';
import { loadSnapshot } from './snapshot.mjs';

const K1 = 1.2;
const B = 0.75;

export function bm25Search({ files, question, k = FILE_BUDGET }) {
  const docs = [...files].map(([file, content]) => ({
    file,
    name: file.toLowerCase(),
    text: content.toLowerCase(),
  }));
  const average = docs.reduce((sum, d) => sum + d.text.length, 0) / docs.length;
  const scores = new Map();
  for (const term of searchTerms(question)) {
    const matches = docs
      .map((d) => ({ ...d, tf: d.text.split(term).length - 1, named: d.name.includes(term) }))
      .filter((d) => d.tf || d.named);
    const idf = Math.log((docs.length + 1) / (matches.length + 1));
    for (const { file, text, tf, named } of matches) {
      const saturated = (tf * (K1 + 1)) / (tf + K1 * (1 - B + (B * text.length) / average));
      scores.set(file, (scores.get(file) ?? 0) + idf * (saturated + (named ? 1 : 0)));
    }
  }
  const paths = [...scores]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, k)
    .map(([file]) => file);
  return { paths };
}

async function main() {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  const codeDir =
    process.env.BLINK_REPOS_DIR ??
    execFileSync(path.join(homedir(), '.ai-tools/bin/personal-code-dir'), {
      encoding: 'utf8',
    }).trim();
  const snapshots = Object.fromEntries(
    Object.entries(BENCH_REPOS).map(([name, sha]) => [
      name,
      loadSnapshot(name === 'ai-tools' ? path.resolve(root, '../..') : path.join(codeDir, name), sha),
    ]),
  );
  const tokenizer = await loadLayaTokenizer(resolveLayaModelDir());
  const countTokens = (text) => tokenizer.encode(text).length;
  const questions = JSON.parse(await readFile(path.join(root, 'bench/questions.json'), 'utf8'));
  const rows = questions.map((question) => {
    const { files } = snapshots[question.repo];
    const started = performance.now();
    const result = bm25Search({ files, question: question.question });
    const ms = Math.round(performance.now() - started);
    const score = scoreRow({ question, result, files, countTokens });
    return { id: question.id, method: 'grep-bm25', ...score, ms, paths: result.paths };
  });
  const bench = JSON.parse(await readFile(path.join(root, 'results/bench.json'), 'utf8'));
  const hitsOf = (arm) => new Set(bench.rows.filter((r) => r.arm === arm && r.hit).map((r) => r.id));
  const noul = hitsOf('blink-noul');
  const summary = summarize(rows);
  const rescuesByBlink = [...noul].filter((id) => !rows.find((r) => r.id === id).hit);
  const out = { postHoc: true, summary, rescuesByBlinkNoul: rescuesByBlink };
  await writeFile(
    path.join(root, 'results/sensitivity.json'),
    `{\n"meta": ${JSON.stringify(out)},\n"rows": [\n${rows.map((r) => JSON.stringify(r)).join(',\n')}\n]\n}\n`,
  );
  console.log(JSON.stringify(out, null, 1));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await main();
