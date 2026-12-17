import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { personalSlack } from './personal_slack.mjs';

const { values } = parseArgs({ options: { script: { type: 'string' } } });
const script = resolve(values.script);
const { DEFAULT_ROADMAP_CHANNEL } = await import(pathToFileURL(resolve(dirname(script), '../src/roadmap-summary.js')).href);
const { client, channel } = await personalSlack(script, DEFAULT_ROADMAP_CHANNEL);
// The local alert may include raw diagnostic text. Keep the Slack notice static.
await client.chat.postMessage({ channel, text: '*advance-roadmap · Run alert*\nCheck the roadmap dashboard for details.',
  unfurl_links: false, unfurl_media: false });
