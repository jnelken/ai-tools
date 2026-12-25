/** Scoring shared by every method. Tokens are counted with one tokenizer. */

/** Where a missed Blink search lost the answer: a dropped branch or the ranking. */
export function misroute(answers, expanded) {
  const followed = new Set(expanded);
  let best = null;
  for (const answer of answers) {
    const parts = answer.split('/').slice(0, -1);
    const lost = parts.findIndex((_, i) => !followed.has(parts.slice(0, i + 1).join('/')));
    if (lost === -1) return { kind: 'ranking' };
    if (!best || lost + 1 > best.depth) best = { kind: 'branch', depth: lost + 1 };
  }
  return best;
}

/**
 * A caller reads the returned files in order and stops at the first answer, or
 * reads them all on a miss. Its cost is the returned list plus those files.
 */
export function scoreRow({ question, result, files, countTokens }) {
  const index = result.paths.findIndex((path) => question.answers.includes(path));
  const hit = index !== -1;
  const read = result.paths.slice(0, hit ? index + 1 : result.paths.length);
  const reasonOf = new Map((result.hops ?? []).map((h) => [h.path, h.reason]));
  const list = result.paths
    .map((path) => (reasonOf.has(path) ? `${path} (${reasonOf.get(path)})` : path))
    .join('\n');
  return {
    hit,
    rank: hit ? index + 1 : null,
    filesRead: read.length,
    listTokens: countTokens(list),
    readTokens: read.reduce((sum, path) => sum + countTokens(files.get(path)), 0),
    misroute: hit || !result.expanded ? null : misroute(question.answers, result.expanded),
  };
}

export const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

export function summarize(rows) {
  const total = (key) => rows.reduce((sum, row) => sum + row[key], 0);
  return {
    questions: rows.length,
    hits: rows.filter((r) => r.hit).length,
    fallbacks: rows.filter((r) => r.method === 'grep-fallback').length,
    branchMisroutes: rows.filter((r) => r.misroute?.kind === 'branch').length,
    rankingMisses: rows.filter((r) => r.misroute?.kind === 'ranking').length,
    filesRead: total('filesRead'),
    tokens: total('listTokens') + total('readTokens'),
    medianMs: Math.round(median(rows.map((r) => r.ms))),
    totalMs: Math.round(total('ms')),
  };
}
