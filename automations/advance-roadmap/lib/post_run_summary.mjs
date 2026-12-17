// Use slackagent's formatter and credentials, including for quota-skipped runs.
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { existsSync, readFileSync } from 'node:fs';
import { personalSlack } from './personal_slack.mjs';

const { values } = parseArgs({ options: {
  script: { type: 'string' }, stamp: { type: 'string' }, runs: { type: 'string' },
  'dry-run': { type: 'boolean', default: false },
} });
if (!values.script || !values.stamp || !values.runs) throw new Error('script, stamp and runs are required');
const script = resolve(values.script);
const summary = await import(pathToFileURL(resolve(dirname(script), '../src/roadmap-summary.js')).href);
const record = summary.loadRunRecord(values.runs, values.stamp);
if (!record) throw new Error(`No run record found for ${values.stamp}`);
const decisionsPath = resolve(dirname(script), '../src/roadmap-decisions.js');
const decisionsModule = existsSync(decisionsPath) ? await import(pathToFileURL(decisionsPath).href) : null;
if (decisionsModule) record.decision = await decisionsModule.loadRoadmapDecision(record, dirname(values.runs));
// A missing assignment does not mean Linear is empty. Preserve visible errors and
// blockers without labeling them as a global "no ticket" finding.
if (!record.item && !record.linear_id) record.item = 'Run needs attention';
// The stored outcome remains unchanged; label actionable yielded runs for people.
if (record.outcome === 'yielded') {
  let result = {};
  try { result = JSON.parse(readFileSync(resolve(dirname(values.runs), 'runs', values.stamp, 'worker-result.json'))); }
  catch { /* Older records may not have a worker result. */ }
  let review = {};
  try {
    const lines = readFileSync(resolve(dirname(values.runs), 'runs', values.stamp, 'reviews.jsonl'), 'utf8').trim().split('\n');
    review = JSON.parse(lines.at(-1));
  } catch { /* Review evidence is optional. */ }
  const reason = record.incremental?.lifecycle?.reason;
  if (result.needs_input) record.outcome = 'needs-input';
  else if (['quota-ceiling', 'quota-target'].includes(reason) ||
           (review.verdict === 'unavailable' && (review.gated?.length || review.limited?.length))) record.outcome = 'quota-paused';
  else if (['watchdog', 'guard-failed'].includes(reason)) record.outcome = 'error';
}
if (values['dry-run']) {
  console.log(summary.formatRoadmapSummary(record));
} else {
  const { client, channel, ownerUserId } = await personalSlack(script, summary.DEFAULT_ROADMAP_CHANNEL);
  const decisions = decisionsModule && new decisionsModule.RoadmapDecisions({ ownerUserId, client, root: dirname(values.runs) });
  const response = await summary.postRoadmapSummary({ client, record, channel,
    onPosted: decisions ? (message) => message.channel === channel && decisions.register(message) : undefined });
  console.log(`Posted run ${record.stamp} (${response?.ts || 'accepted'})`);
}
