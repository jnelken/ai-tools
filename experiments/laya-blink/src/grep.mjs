/** Deterministic grep baseline, and the only fallback when Laya is unusable. */
import { spawnSync } from 'node:child_process';
import { FILE_BUDGET, GREP_STOPWORDS } from './config.mjs';

export function searchTerms(question) {
  const words = question.toLowerCase().split(/[^a-z0-9_]+/);
  const terms = words
    .filter((word) => word.length >= 3 && !GREP_STOPWORDS.has(word))
    // Plain plural stripping, so "sessions" also matches "session".
    .map((word) => (word.length > 4 && word.endsWith('s') ? word.slice(0, -1) : word));
  return [...new Set(terms)];
}

function gitGrepCounts(repoDir, sha, term) {
  const run = spawnSync(
    'git',
    ['-C', repoDir, 'grep', '-I', '-i', '-F', '-c', '-z', '-e', term, sha, '--'],
    { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 },
  );
  // Exit 1 is "no match"; anything else is a real failure.
  if (run.status !== 0 && run.status !== 1) {
    throw new Error(`git grep failed: ${run.stderr || run.error?.message}`);
  }
  const counts = new Map();
  // With -z each record is "<sha>:<path>\0<count>\n".
  for (const record of run.stdout.split('\n')) {
    if (!record) continue;
    const [name, count] = record.split('\0');
    counts.set(name.slice(sha.length + 1), Number(count));
  }
  return counts;
}

/**
 * Rank files by the rarity of the question terms they contain. Each matched term
 * adds idf * (1 + min(count, 10) / 10), plus idf again when the path names it.
 */
export function grepSearch({ snapshot, question, k = FILE_BUDGET }) {
  const { repoDir, sha, files } = snapshot;
  const terms = searchTerms(question);
  const scores = new Map();
  const rawLines = [];
  for (const term of terms) {
    const counts = gitGrepCounts(repoDir, sha, term);
    const matched = new Set();
    for (const [path, count] of counts) {
      if (!files.has(path)) continue;
      matched.add(path);
      rawLines.push(`${path}:${count}`);
    }
    for (const path of files.keys()) {
      if (path.toLowerCase().includes(term)) matched.add(path);
    }
    const idf = Math.log((files.size + 1) / (matched.size + 1));
    for (const path of matched) {
      const count = counts.get(path) ?? 0;
      const named = path.toLowerCase().includes(term) ? 1 : 0;
      const gain = idf * ((count ? 1 + Math.min(count, 10) / 10 : 0) + named);
      scores.set(path, (scores.get(path) ?? 0) + gain);
    }
  }
  const paths = [...scores.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, k)
    .map(([path]) => path);
  return { paths, terms, rawOutput: rawLines.join('\n') };
}
