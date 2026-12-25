/**
 * Beam search down the directory tree. A path's score is the geometric mean of
 * its per-level probabilities, so depth alone is not penalized.
 */
import { BEAM_WIDTH, DEPTH_LIMIT, FILE_BUDGET } from './config.mjs';
import { describeChildren } from './summaries.mjs';

const byScore = (a, b) => b.score - a.score || a.entry.path.localeCompare(b.entry.path);

export async function routeTree({
  question,
  mode,
  snapshot,
  judge,
  beamWidth = BEAM_WIDTH,
  depthLimit = DEPTH_LIMIT,
  k = FILE_BUDGET,
}) {
  const read = new Set();
  const candidates = [];
  const expanded = [];
  let frontier = [{ node: snapshot.tree, logSum: 0, depth: 0 }];

  for (let depth = 1; depth <= depthLimit && frontier.length; depth += 1) {
    const directories = [];
    for (const { node, logSum } of frontier) {
      const entries = describeChildren(node, snapshot.files, (path) => read.add(path));
      // A lone child needs no judgement.
      const ranked =
        entries.length === 1
          ? [{ entry: entries[0], p: 1 }]
          : mode === 'choice'
            ? await judge.rankChoice(question, node.path, entries)
            : await judge.rankNoul(question, entries);
      for (const { entry, p } of ranked) {
        const nextSum = logSum + Math.log(Math.max(p, 1e-6));
        const scored = { entry, logSum: nextSum, score: Math.exp(nextSum / depth), depth };
        (entry.dir ? directories : candidates).push(scored);
      }
    }
    const kept = directories.sort(byScore).slice(0, beamWidth);
    expanded.push(...(depth < depthLimit ? kept : []));
    frontier = kept.map((d) => ({ node: d.entry.dir, logSum: d.logSum, depth }));
  }

  const files = candidates.sort(byScore).slice(0, k);
  const kept = [...expanded, ...files];
  const reasons = await judge.reasons(question, kept.map((c) => c.entry));
  return {
    paths: files.map((f) => f.entry.path),
    hops: kept.map((c, i) => ({
      path: c.entry.dir ? `${c.entry.path}/` : c.entry.path,
      score: Number(c.score.toFixed(3)),
      reason: reasons[i],
    })),
    expanded: expanded.map((d) => d.entry.path),
    summaryFilesRead: read.size,
  };
}
