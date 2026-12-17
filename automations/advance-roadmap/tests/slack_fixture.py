"""A local fake Slackagent checkout and Web API for notification tests."""
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def node_bin_dir():
    # Resolve version-manager shims before the tests switch to a temporary HOME.
    if not shutil.which('node'):
        return None
    executable = subprocess.check_output(['node', '-p', 'process.execPath'], text=True).strip()
    return str(Path(executable).parent)


def fake_slack(root):
    slack = root / 'slackagent'
    for path in ('scripts', 'src', 'node_modules/dotenv', 'node_modules/@slack/web-api'):
        (slack / path).mkdir(parents=True)
    (slack / 'package.json').write_text('{"type":"module"}')
    (slack / '.env').write_text('SLACK_BOT_TOKEN=xoxb-fixture\nSLACK_BOT_USER_ID=UFIXTUREBOT\nSLACK_OWNER_USER_ID=UFIXTURE\n')
    (root / 'secrets.env').touch()
    (slack / 'scripts/post-roadmap-summary.mjs').write_text(
        "import { appendFileSync } from 'node:fs';\n"
        "appendFileSync(process.env.TEST_SLACK_POSTS, 'unchecked script invoked\\n');\n")
    (slack / 'node_modules/dotenv/index.js').write_text(r"""
exports.parse = (data) => Object.fromEntries(data.toString().trim().split('\n')
  .filter(line => line.includes('=')).map(line => line.split(/=(.*)/).slice(0, 2)));
""")
    (slack / 'node_modules/@slack/web-api/index.js').write_text(r"""
const { appendFileSync } = require('node:fs');
const team = 'T7V0LG7LN';
const configured = (name, defaults) => ({...defaults, ...JSON.parse(process.env[name] || '{}')});
exports.WebClient = class {
  constructor(token) {
    if (token !== 'xoxb-fixture') throw new Error('Unexpected bot token');
    let checkedAuth = false;
    let checkedChannel;
    let joined = false;
    const write = async (method, args) => {
      if (checkedChannel !== args.channel) throw new Error('Unchecked or changed channel');
      checkedChannel = undefined;
      if (method === 'post' && process.env.TEST_SLACK_REQUIRE_JOIN && !joined) {
        throw Object.assign(new Error('Not a member'), {data: {error: 'not_in_channel'}});
      }
      if (method === 'join') joined = true;
      if (process.env.TEST_SLACK_FAIL) throw new Error('Delivery failed');
      appendFileSync(process.env.TEST_SLACK_POSTS,
        JSON.stringify({method, time: Date.now() / 1000, ...args}) + '\n');
      return {ok: true, channel: args.channel, ts: '1.0'};
    };
    this.auth = {test: async () => {
      checkedAuth = true;
      return configured('TEST_SLACK_AUTH',
        {ok: true, url: 'https://forest-fam.slack.com/', team_id: team, bot_id: 'BFIXTURE',
          user_id: 'UFIXTUREBOT', user: 'slackagent'});
    }};
    this.conversations = {
      list: async ({ cursor }) => {
        if (!checkedAuth) throw new Error('Unchecked auth');
        if (process.env.TEST_SLACK_PAGINATE && !cursor) {
          return {ok: true, channels: [], response_metadata: {next_cursor: 'next'}};
        }
        return {ok: true, channels: [{id: 'CFIXTURE', name: 'eng'}]};
      },
      info: async ({ channel }) => {
        if (!checkedAuth) throw new Error('Unchecked auth');
        checkedChannel = channel;
        return {ok: true, channel: configured('TEST_SLACK_CHANNEL', {
          id: channel, name: 'eng', context_team_id: team, is_channel: true,
          is_shared: false, is_org_shared: false, is_ext_shared: false,
          is_pending_ext_shared: false, shared_team_ids: [team],
        })};
      },
      join: (args) => write('join', args),
    };
    this.chat = {postMessage: (args) => write('post', args), update: (args) => write('update', args)};
  }
};
""")
    (slack / 'src/roadmap-summary.js').write_text(r"""
import { readFileSync } from 'node:fs';
export const DEFAULT_ROADMAP_CHANNEL = '#eng';
export const loadRunRecord = (path, stamp) => readFileSync(path, 'utf8').trim().split('\n')
  .map(JSON.parse).find(row => row.stamp === stamp);
export const loadRunRecords = (path, stamps) => new Map();
export const formatRoadmapSummary = row => row.outcome;
export const loadBatchState = path => JSON.parse(readFileSync(path));
export const formatBatchSummary = () => 'Batch summary';
export const postRoadmapSummary = async ({client, record, channel, onPosted}) => {
  const args = {channel, text: formatRoadmapSummary(record), record,
    ...JSON.parse(process.env.TEST_SLACK_ARGS || '{}')};
  let response;
  try {
    response = await client.chat.postMessage(args);
  } catch (error) {
    if (error.code !== 'not_in_channel') throw error;
    await client.conversations.join({channel});
    response = await client.chat.postMessage(args);
  }
  if (onPosted && await onPosted({channel, ts: response.ts, record, promptText: 'Decision needed'})) {
    await client.chat.update({channel, ts: response.ts, text: 'Decision needed'});
  }
  return response;
};
export const postBatchSummary = ({client, state, channel}) =>
  client.chat.postMessage({channel, text: formatBatchSummary(), phase: state.phase, lanes: state.queue.length});
""")
    node_dir = node_bin_dir()
    return {
        'PATH': os.pathsep.join(filter(None, (node_dir, os.environ.get('PATH')))),
        'ADVANCE_ROADMAP_SLACKAGENT_DIR': str(slack),
        'ADVANCE_ROADMAP_SECRETS': str(root / 'secrets.env'),
        'TEST_SLACK_POSTS': str(root / 'slack-posts.jsonl'),
    }


if __name__ == '__main__':
    fake_slack(Path(sys.argv[1]))
