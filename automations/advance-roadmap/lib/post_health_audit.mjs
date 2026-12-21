// Post the daily health audit text (read from stdin) through the verified personal Slackagent client.
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { personalSlack } from './personal_slack.mjs';

const { values } = parseArgs({ options: { script: { type: 'string' } } });
if (!values.script) throw new Error('script is required');
const script = resolve(values.script);
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const text = Buffer.concat(chunks).toString('utf8').trim().slice(0, 3500);
if (!text) throw new Error('health audit text is empty');
const { DEFAULT_ROADMAP_CHANNEL } = await import(pathToFileURL(resolve(dirname(script), '../src/roadmap-summary.js')).href);
const { client, channel } = await personalSlack(script, DEFAULT_ROADMAP_CHANNEL);
const post = () => client.chat.postMessage({ channel, text, unfurl_links: false, unfurl_media: false });
try {
  await post();
} catch (error) {
  if (error?.code !== 'not_in_channel') throw error;
  await client.conversations.join({ channel });
  await post();
}
