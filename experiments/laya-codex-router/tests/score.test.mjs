import assert from 'node:assert/strict';
import test from 'node:test';
import { extractCode, scoreSolution } from '../src/score.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

test('extractCode reads a fenced block', () => {
  assert.equal(extractCode('```js\nfunction x() { return 1; }\n```'), 'function x() { return 1; }');
});

test('extractCode keeps braces inside comments, regex, and templates', () => {
  const comment =
    'function reverseString(s) { /* } */ return s.split("").reverse().join(""); }';
  const regex =
    'function reverseString(s) { return /}/.test(s) ? s : s.split("").reverse().join(""); }';
  const template =
    'function reverseString(s) { return `${s.split("").reverse().join("")}`; }';
  assert.equal(extractCode(comment), comment);
  assert.equal(extractCode(regex), regex);
  assert.equal(extractCode(template), template);
});

test('scoreSolution accepts functions whose braces sit in comments, regex, or templates', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  for (const source of [
    'function reverseString(s) { /* } */ return s.split("").reverse().join(""); }',
    'function reverseString(s) { return /}/.test("nope") ? "" : s.split("").reverse().join(""); }',
    'function reverseString(s) { return `${s.split("").reverse().join("")}`; }',
  ]) {
    const result = await scoreSolution(source, fixture);
    assert.equal(result.pass, true, source);
  }
});

test('scoreSolution accepts array results from the VM', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'merge-intervals');
  const result = await scoreSolution(
    `function mergeIntervals(intervals) {
      const sorted = intervals.map(([s,e]) => [s,e]).sort((a,b) => a[0]-b[0]);
      const merged = [];
      for (const [s,e] of sorted) {
        const last = merged[merged.length-1];
        if (last && s <= last[1]) last[1] = Math.max(last[1], e);
        else merged.push([s,e]);
      }
      return merged;
    }`,
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution accepts a correct reverseString', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }',
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution fails a wrong reverseString', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution('function reverseString(s) { return s; }', fixture);
  assert.equal(result.pass, false);
});

test('scoreSolution does not treat NaN as null', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'parse-bool');
  const result = await scoreSolution(
    'function parseBool(value) { if (String(value).trim().toLowerCase() === "maybe") return NaN; if (["true","yes","1"].includes(String(value).trim().toLowerCase())) return true; if (["false","no","0"].includes(String(value).trim().toLowerCase())) return false; return null; }',
    fixture,
  );
  assert.equal(result.pass, false);
});

test('extractCode drops trailing status text after the function', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }\n🏁 Done',
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution times out a function that never returns', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { while (true) {} }',
    fixture,
    2500,
  );
  assert.equal(result.pass, false);
  assert.ok(result.error === 'score_timeout' || /timed out|Script execution timed out/i.test(result.error ?? ''));
});

test('extractCode keeps unfenced source that contains triple backticks', () => {
  const source = 'function f(s) { return s.replace("```", "").replace("```", ""); }';
  assert.equal(extractCode(source), source);
});
