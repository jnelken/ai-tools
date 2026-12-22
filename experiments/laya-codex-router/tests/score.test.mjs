import assert from 'node:assert/strict';
import test from 'node:test';
import { extractCode, scoreSolution } from '../src/score.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

test('extractCode reads a fenced block', () => {
  assert.equal(extractCode('```js\nfunction x() { return 1; }\n```'), 'function x() { return 1; }');
});

test('scoreSolution accepts a correct reverseString', () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }',
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution fails a wrong reverseString', () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = scoreSolution('function reverseString(s) { return s; }', fixture);
  assert.equal(result.pass, false);
});

test('extractCode drops trailing status text after the function', () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }\n🏁 Done',
    fixture,
  );
  assert.equal(result.pass, true);
});
