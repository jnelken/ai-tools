// Keep slackagent's formatter, credentials and retry/join behavior in one post.
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { existsSync } from 'node:fs';
import { personalSlack } from './personal_slack.mjs';

const { values } = parseArgs({ options: {
  script: { type: 'string' }, batch: { type: 'string' }, runs: { type: 'string' },
  'dry-run': { type: 'boolean', default: false },
} });
if (!values.script || !values.batch || !values.runs) throw new Error('script, batch and runs are required');
const script = resolve(values.script);
const summary = await import(pathToFileURL(resolve(dirname(script), '../src/roadmap-summary.js')).href);
const state = summary.loadBatchState(values.batch);
const records = summary.loadRunRecords(values.runs, (state.queue ?? []).map(entry => entry.stamp));
const decisionsPath = resolve(dirname(script), '../src/roadmap-decisions.js');
const decisionsModule = existsSync(decisionsPath) ? await import(pathToFileURL(decisionsPath).href) : null;
if (decisionsModule) for (const record of records.values()) record.decision = await decisionsModule.loadRoadmapDecision(record, dirname(values.runs));
if (values['dry-run']) {
  console.log(summary.formatBatchSummary(state, records));
} else {
  const { client, channel, ownerUserId } = await personalSlack(script, summary.DEFAULT_ROADMAP_CHANNEL);
  const decisions = decisionsModule && new decisionsModule.RoadmapDecisions({ ownerUserId, client, root: dirname(values.runs) });
  await summary.postBatchSummary({ client, state, records, channel,
    onPosted: decisions ? (message) => message.channel === channel && decisions.register(message) : undefined });
}
