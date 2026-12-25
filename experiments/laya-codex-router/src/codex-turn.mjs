import { spawn } from 'node:child_process';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {
  CAPABLE_EFFORT,
  CAPABLE_MODEL,
  CHEAP_EFFORT,
  CHEAP_MODEL,
  CODEX_HARD_KILL_MS,
  CODEX_TIMEOUT_MS,
  PRICE_PER_MILLION,
} from './constants.mjs';
import { renderCodexPrompt } from './codex-prompt.mjs';

export function costUsd(model, usage) {
  const price = PRICE_PER_MILLION[model];
  if (!price || !usage) return null;
  const cached = usage.cached_input_tokens ?? 0;
  // Incomplete or malformed usage is unpriced, never free.
  const counts = [usage.input_tokens, usage.output_tokens, cached];
  if (!counts.every((count) => Number.isInteger(count) && count >= 0)) return null;
  if (cached > usage.input_tokens) return null;
  const input = usage.input_tokens - cached;
  // Codex `output_tokens` already includes reasoning tokens.
  const output = usage.output_tokens;
  return (
    (input * price.input + cached * price.cachedInput + output * price.output) /
    1_000_000
  );
}

export function parseCodexJsonl(stdout) {
  const lines = stdout
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  let text = '';
  let usage = null;
  let completed = false;
  for (const line of lines) {
    let event;
    try {
      event = JSON.parse(line);
    } catch {
      continue;
    }
    if (event?.type === 'item.completed' && event.item?.type === 'agent_message') {
      text = event.item.text ?? text;
    }
    if (event?.type === 'turn.completed') {
      completed = true;
      if (event.usage) usage = event.usage;
    }
  }
  return { text, usage, completed };
}

export function modelConfig(kind) {
  if (kind === 'cheap') {
    return { model: CHEAP_MODEL, effort: CHEAP_EFFORT };
  }
  return { model: CAPABLE_MODEL, effort: CAPABLE_EFFORT };
}

export async function runCodexTurn(kind, fixture, overrides = {}) {
  const { model, effort } = modelConfig(kind);
  const workdir = await mkdtemp(path.join(os.tmpdir(), 'laya-codex-turn-'));
  const promptPath = path.join(workdir, 'prompt.txt');
  const prompt = renderCodexPrompt(fixture);
  await writeFile(promptPath, prompt, 'utf8');

  const started = Date.now();
  try {
    const result = await spawnCodex({
      cwd: workdir,
      model,
      effort,
      prompt,
      ...overrides,
    });
    const parsed = parseCodexJsonl(result.stdout);
    const failed =
      result.timedOut === true ||
      result.exitCode !== 0 ||
      parsed.completed !== true;
    return {
      kind,
      model,
      effort,
      latencyMs: Date.now() - started,
      exitCode: failed ? result.exitCode || 1 : 0,
      text: parsed.text,
      usage: parsed.usage,
      costUsd: costUsd(model, parsed.usage),
      completed: parsed.completed === true && !failed,
      error: failed
        ? (
            result.stderr ||
            (result.timedOut
              ? 'codex_timeout'
              : parsed.completed
                ? 'codex_failed'
                : 'codex_incomplete')
          ).slice(-500)
        : null,
    };
  } finally {
    await rm(workdir, { recursive: true, force: true });
  }
}

function spawnCodex({
  cwd,
  model,
  effort,
  prompt,
  command = 'codex',
  args,
  timeoutMs = CODEX_TIMEOUT_MS,
  hardKillMs = CODEX_HARD_KILL_MS,
}) {
  return new Promise((resolve) => {
    const child = spawn(
      command,
      args ?? [
        'exec',
        '--ephemeral',
        '--skip-git-repo-check',
        '-s',
        'read-only',
        '-m',
        model,
        '-c',
        `model_reasoning_effort=${effort}`,
        '--json',
        '-C',
        cwd,
        prompt,
      ],
      {
        cwd,
        stdio: ['ignore', 'pipe', 'pipe'],
      },
    );

    let stdout = '';
    let stderr = '';
    let settled = false;
    let timedOut = false;
    let killTimer = null;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      resolve({ ...result, timedOut });
    };
    const timer = setTimeout(() => {
      timedOut = true;
      try {
        child.kill('SIGTERM');
      } catch {
        // Spawn may already have failed.
      }
      killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // The process may already have exited.
        }
        finish({
          exitCode: 1,
          stdout,
          stderr: stderr || 'codex_timeout',
        });
      }, hardKillMs);
    }, timeoutMs);

    child.stdout?.on('data', (chunk) => {
      stdout += chunk;
    });
    child.stderr?.on('data', (chunk) => {
      stderr += chunk;
    });
    child.on('error', (error) => {
      finish({
        exitCode: 1,
        stdout,
        stderr: error instanceof Error ? error.message : String(error),
      });
    });
    child.on('close', (exitCode) => {
      finish({
        exitCode: timedOut ? 1 : (exitCode ?? 1),
        stdout,
        stderr: timedOut ? stderr || 'codex_timeout' : stderr,
      });
    });
  });
}
