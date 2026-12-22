import assert from 'node:assert/strict';
import test from 'node:test';
import { FIXTURES } from '../src/fixtures.mjs';
import { packState, packedCharCount, packedCharBudget } from '../src/pack-state.mjs';
import {
  loadLayaTokenizer,
  packedStateFitsLaya,
  packedStateFitsWindow,
} from '../src/token-fit.mjs';

const MODEL_DIR =
  '/Users/jake/.cache/receptron-laya/receptron--laya-onnx/d42786bdff8a7550316339c5fbf8f46caa83ea1b';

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

test('packedStateFitsLaya accepts every labeled fixture', async () => {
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
