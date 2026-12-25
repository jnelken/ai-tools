import os from 'node:os';
import {
  LAYA_MODEL_REPO,
  LAYA_MODEL_REVISION,
  LAYA_PACKAGE_NAME,
  LAYA_PACKAGE_VERSION,
} from './constants.mjs';
import { difficultyQuestions } from './questions.mjs';
import { packState } from './pack-state.mjs';
import { parseLayaAnswers } from './router.mjs';
import { packedStateFitsLaya } from './token-fit.mjs';

function errorMessage(error) {
  if (error instanceof Error) return error.message;
  return String(error);
}

export async function confirmEnvironment() {
  const totalRamGb = os.totalmem() / 1024 ** 3;
  return {
    node: process.version,
    platform: `${process.platform}/${process.arch}`,
    ramGb: Number(totalRamGb.toFixed(1)),
    packageName: LAYA_PACKAGE_NAME,
    packageVersion: LAYA_PACKAGE_VERSION,
    modelRepo: LAYA_MODEL_REPO,
    modelRevision: LAYA_MODEL_REVISION,
  };
}

/**
 * Load the pinned local bundle. Callers must treat failure as a capable-model
 * fallback, never as a guessed cheap route.
 */
export async function loadPinnedLaya() {
  const started = Date.now();
  try {
    const imported = await import('@receptron/laya');
    const laya = await imported.Laya.load({
      repo: LAYA_MODEL_REPO,
      revision: LAYA_MODEL_REVISION,
    });
    return {
      ok: true,
      loadMs: Date.now() - started,
      modelDir: laya.modelDir,
      laya,
    };
  } catch (error) {
    return { ok: false, error: errorMessage(error), loadMs: Date.now() - started };
  }
}

export async function judgeFixture(laya, fixture) {
  const started = Date.now();
  const state = packState(fixture);
  const promptFits = await packedStateFitsLaya(laya?.modelDir, state);
  if (!promptFits) {
    return {
      ok: false,
      latencyMs: Date.now() - started,
      inputTokens: null,
      parsed: { ok: false, error: 'prompt_overflow' },
      error: 'prompt_overflow',
      promptFits: false,
    };
  }
  try {
    const result = await laya.systemOne(state, difficultyQuestions());
    const parsed = parseLayaAnswers(result);
    return {
      ok: parsed.ok,
      latencyMs: Date.now() - started,
      inputTokens: result?.usage?.input_tokens ?? null,
      parsed,
      error: parsed.ok ? null : parsed.error,
      promptFits: true,
    };
  } catch (error) {
    return {
      ok: false,
      latencyMs: Date.now() - started,
      inputTokens: null,
      parsed: { ok: false, error: errorMessage(error) },
      error: errorMessage(error),
      promptFits: true,
    };
  }
}
