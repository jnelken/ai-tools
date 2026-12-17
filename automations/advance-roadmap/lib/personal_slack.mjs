import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, resolve } from 'node:path';

const WORKSPACE_URL = 'https://forest-fam.slack.com/';
const TEAM_ID = 'T7V0LG7LN';
const channelId = /^[CG][A-Z0-9]+$/;

async function lookupChannel(client, destination) {
  if (typeof destination !== 'string') throw new Error('Invalid roadmap Slack channel');
  if (channelId.test(destination)) return destination;
  if (!/^#[a-z0-9_-]+$/.test(destination)) throw new Error('Invalid roadmap Slack channel');
  const matches = new Set();
  const cursors = new Set();
  let cursor;
  do {
    const page = await client.conversations.list({
      cursor, types: 'public_channel,private_channel', exclude_archived: true, limit: 200,
    });
    if (page?.ok !== true || !Array.isArray(page.channels)) throw new Error('Channel lookup failed');
    for (const channel of page.channels) {
      if (channel.name === destination.slice(1) && typeof channel.id === 'string' && channelId.test(channel.id)) {
        matches.add(channel.id);
      }
    }
    cursor = page.response_metadata?.next_cursor;
    if (cursor && (typeof cursor !== 'string' || cursors.has(cursor))) throw new Error('Channel lookup failed');
    cursors.add(cursor);
  } while (cursor);
  if (matches.size !== 1) throw new Error('Roadmap Slack channel could not be resolved uniquely');
  return matches.values().next().value;
}

async function verifyChannel(client, id, destination) {
  const result = await client.conversations.info({ channel: id });
  const channel = result?.channel;
  if (result?.ok !== true || channel?.id !== id || channel.context_team_id !== TEAM_ID ||
      (destination.startsWith('#') && channel.name !== destination.slice(1)) ||
      (channel.is_channel !== true && channel.is_group !== true) ||
      channel.is_shared !== false || channel.is_ext_shared !== false ||
      channel.is_org_shared !== false || channel.is_pending_ext_shared !== false ||
      channel.is_ext_ws_shared || channel.is_archived || channel.is_frozen ||
      (channel.shared_team_ids !== undefined &&
        (!Array.isArray(channel.shared_team_ids) || channel.shared_team_ids.some((team) => team !== TEAM_ID))) ||
      (channel.pending_shared !== undefined &&
        (!Array.isArray(channel.pending_shared) || channel.pending_shared.length !== 0)) ||
      (channel.pending_connected_team_ids !== undefined &&
        (!Array.isArray(channel.pending_connected_team_ids) || channel.pending_connected_team_ids.length !== 0))) {
    throw new Error('Roadmap Slack channel is not confirmed as local to forest-fam');
  }
}

export async function personalSlack(script, defaultChannel) {
  const require = createRequire(script);
  const { parse } = require('dotenv');
  let config;
  try {
    config = parse(readFileSync(resolve(dirname(script), '../.env')));
  } catch {
    throw new Error('Roadmap Slackagent credentials are unavailable');
  }
  if (!config.SLACK_BOT_TOKEN?.startsWith('xoxb-')) throw new Error('Roadmap Slackagent bot token is missing');
  const botUserId = config.SLACK_BOT_USER_ID;
  if (!/^[UW][A-Z0-9]+$/.test(botUserId ?? '')) {
    throw new Error('Roadmap Slack requires the personal Slackagent bot user ID');
  }
  const { WebClient } = require('@slack/web-api');
  const slack = new WebClient(config.SLACK_BOT_TOKEN);
  let auth;
  try {
    auth = await slack.auth.test();
  } catch {
    throw new Error('Roadmap Slack identity check failed');
  }
  if (auth?.ok !== true || auth.url !== WORKSPACE_URL || auth.team_id !== TEAM_ID ||
      typeof auth.bot_id !== 'string' || !/^B[A-Z0-9]+$/.test(auth.bot_id) ||
      auth.user_id !== botUserId || auth.is_enterprise_install === true ||
      typeof auth.user !== 'string' || !auth.user.trim() || /sparky/i.test(auth.user)) {
    throw new Error('Roadmap Slack identity does not match the verified personal bot');
  }

  const destination = process.env.ADVANCE_ROADMAP_SLACK_CHANNEL || config.ADVANCE_ROADMAP_SLACK_CHANNEL || defaultChannel;
  let channel;
  try {
    channel = await lookupChannel(slack, destination);
  } catch {
    throw new Error('Roadmap Slack channel lookup failed');
  }

  // Slackagent formats summaries and handles join/retry. Its client can act only
  // as the authenticated bot, in this channel, after checking for Slack Connect.
  const write = (method) => async (args) => {
    const request = { ...args };
    if (request.channel !== channel || ['token', 'team_id', 'username', 'as_user', 'icon_url', 'icon_emoji']
      .some((key) => Object.hasOwn(request, key))) {
      throw new Error('Roadmap Slack refused a channel or sender override');
    }
    try {
      await verifyChannel(slack, channel, destination);
    } catch {
      throw new Error('Roadmap Slack channel could not be verified as local to forest-fam');
    }
    let response;
    try {
      response = await method(request);
    } catch (error) {
      // Preserve Slackagent's retry after joining a verified channel.
      if (error?.data?.error === 'not_in_channel') {
        throw Object.assign(new Error('Roadmap Slack bot is not a member'), { code: 'not_in_channel' });
      }
      throw new Error('Roadmap Slack delivery failed');
    }
    if (response?.ok !== true) throw new Error('Roadmap Slack delivery failed');
    return response;
  };
  return {
    channel,
    ownerUserId: config.SLACK_OWNER_USER_ID?.trim(),
    client: {
      chat: {
        postMessage: write((args) => slack.chat.postMessage(args)),
        update: write((args) => slack.chat.update(args)),
      },
      conversations: { join: write((args) => slack.conversations.join(args)) },
    },
  };
}
