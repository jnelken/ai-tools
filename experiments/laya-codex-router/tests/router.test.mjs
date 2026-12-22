import assert from 'node:assert/strict';
import test from 'node:test';
import { decideRoute, parseLayaAnswers, routeTurn } from '../src/router.mjs';

const TABLE = [
  {
    name: 'load failure falls back to capable',
    input: { layaOk: false },
    expected: { model: 'capable', reason: 'fallback_load' },
  },
  {
    name: 'judge error falls back to capable',
    input: { layaOk: false, error: 'onnx boom' },
    expected: { model: 'capable', reason: 'fallback_error' },
  },
  {
    name: 'confident cheap is allowed',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: 0.91 },
    expected: { model: 'cheap', reason: 'laya_cheap' },
  },
  {
    name: 'low confidence cheap is refused',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: 0.41 },
    expected: { model: 'capable', reason: 'low_confidence' },
  },
  {
    name: 'confident capable stays capable',
    input: { layaOk: true, routeChoice: 'capable', answerConfidence: 0.88 },
    expected: { model: 'capable', reason: 'laya_capable' },
  },
  {
    name: 'unknown choice is refused',
    input: { layaOk: true, routeChoice: 'maybe', answerConfidence: 0.99 },
    expected: { model: 'capable', reason: 'invalid_output' },
  },
  {
    name: 'missing confidence is refused',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: Number.NaN },
    expected: { model: 'capable', reason: 'invalid_output' },
  },
  {
    name: 'infinite confidence is refused',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: Infinity },
    expected: { model: 'capable', reason: 'invalid_output' },
  },
  {
    name: 'confidence above 1 is refused',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: 1.2 },
    expected: { model: 'capable', reason: 'invalid_output' },
  },
  {
    name: 'negative confidence is refused',
    input: { layaOk: true, routeChoice: 'cheap', answerConfidence: -0.1 },
    expected: { model: 'capable', reason: 'invalid_output' },
  },
  {
    name: 'oversized current prompt falls back to capable',
    input: {
      layaOk: true,
      promptFits: false,
      routeChoice: 'cheap',
      answerConfidence: 0.99,
    },
    expected: { model: 'capable', reason: 'prompt_overflow' },
  },
];

test('decideRoute owns the routing policy', () => {
  for (const row of TABLE) {
    assert.deepEqual(decideRoute(row.input), row.expected, row.name);
  }
});

test('routeTurn delegates load failure and parsed answers to decideRoute', () => {
  assert.deepEqual(
    routeTurn({ loadOk: false, error: 'no weights' }),
    decideRoute({ layaOk: false, error: 'no weights' }),
  );
  const parsed = parseLayaAnswers({
    answers: {
      route: { choice: 'cheap', answer_confidence: 0.77 },
    },
  });
  assert.deepEqual(
    routeTurn({ loadOk: true, parsed }),
    decideRoute({
      layaOk: true,
      routeChoice: 'cheap',
      answerConfidence: 0.77,
    }),
  );
});

test('routeTurn delegates prompt overflow to decideRoute', () => {
  const overflow = {
    loadOk: true,
    promptFits: false,
    parsed: { ok: true, routeChoice: 'cheap', answerConfidence: 0.99 },
  };
  const expected = { model: 'capable', reason: 'prompt_overflow' };
  assert.deepEqual(routeTurn(overflow), expected);
  assert.deepEqual(
    routeTurn(overflow),
    decideRoute({
      layaOk: true,
      promptFits: false,
      routeChoice: 'cheap',
      answerConfidence: 0.99,
    }),
  );
});

test('parseLayaAnswers rejects a missing route', () => {
  assert.equal(parseLayaAnswers({ answers: {} }).ok, false);
});
