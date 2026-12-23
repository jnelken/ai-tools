import assert from 'node:assert/strict';
import { access } from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { LAYA_MODEL_REPO, LAYA_MODEL_REVISION } from '../src/constants.mjs';
import { FIXTURES } from '../src/fixtures.mjs';
import { packState, packedCharCount, packedCharBudget } from '../src/pack-state.mjs';
import {
  loadLayaTokenizer,
  packedStateFitsLaya,
  packedStateFitsWindow,
  resolveLayaModelDir,
  stateRoom,
} from '../src/token-fit.mjs';

const MODEL_DIR = resolveLayaModelDir();

const FAKE_IDS = { cls: 1, sep: 2, mask: 3, pad: 0, maskTok: '[MASK]' };

function spaceEncode(text) {
  return String(text)
    .split(/\s+/)
    .filter(Boolean)
    .map((_, index) => index + 10);
}

test('packedStateFitsWindow rejects short tokens that still fit the character budget', () => {
  const prompt = Array.from({ length: 80 }, () => 'a').join(' ');
  const fixture = { prompt, judgePrompt: prompt, context: [] };
  const state = packState(fixture);
  assert.ok(packedCharCount(state) <= packedCharBudget());
  assert.equal(
    packedStateFitsWindow({
      encode: spaceEncode,
      ids: FAKE_IDS,
      state,
      maxLen: 40,
      headMaxLen: 20,
    }),
    false,
  );
});

test('packedStateFitsLaya cannot confirm fit without a tokenizer', async () => {
  assert.equal(await packedStateFitsLaya(null, packState(FIXTURES[0])), false);
  assert.equal(await packedStateFitsLaya('/no/such/laya-bundle', packState(FIXTURES[0])), false);
});

test('resolveLayaModelDir follows an explicit cache directory', () => {
  assert.equal(
    resolveLayaModelDir({ cacheDir: '/tmp/laya-cache-test', modelDir: '' }),
    path.join(
      '/tmp/laya-cache-test',
      LAYA_MODEL_REPO.replace('/', '--'),
      LAYA_MODEL_REVISION,
    ),
  );
  assert.equal(
    resolveLayaModelDir({ modelDir: '/tmp/custom-laya-bundle' }),
    '/tmp/custom-laya-bundle',
  );
});

test('packedStateFitsLaya accepts every labeled fixture', async (t) => {
  try {
    await access(path.join(MODEL_DIR, 'tokenizer/tokenizer.json'));
  } catch {
    t.skip(`Laya tokenizer not cached at ${MODEL_DIR}`);
    return;
  }
  const { encode, ids } = await loadLayaTokenizer(MODEL_DIR);
  for (const fixture of FIXTURES) {
    const state = packState(fixture);
    assert.equal(
      packedStateFitsWindow({ encode, ids, state }),
      true,
      fixture.id,
    );
    assert.equal(await packedStateFitsLaya(MODEL_DIR, state), true, fixture.id);
  }
});

test('the question header is subtracted from the room left for state', () => {
  const question = { type: 'choice', instructions: 'pick a route for this turn', criteria: ['cheap', 'capable'] };
  const window = { maxLen: 40, headMaxLen: 20 };
  const room = stateRoom(spaceEncode, FAKE_IDS, question, window.maxLen, window.headMaxLen);
  assert.ok(room > 0 && room < window.maxLen - 1);
  const fits = (tokens) =>
    packedStateFitsWindow({
      encode: spaceEncode,
      ids: FAKE_IDS,
      state: Array.from({ length: tokens }, () => 'a').join(' '),
      questions: { route: question },
      ...window,
    });
  assert.equal(fits(room), true);
  assert.equal(fits(room + 1), false);
});
