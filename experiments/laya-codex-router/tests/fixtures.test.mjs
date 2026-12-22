import assert from 'node:assert/strict';
import test from 'node:test';
import { FIXTURES } from '../src/fixtures.mjs';

test('fixtures are labeled, secret-free, and executable', () => {
  assert.ok(FIXTURES.length >= 8);
  const ids = new Set();
  for (const fixture of FIXTURES) {
    assert.ok(!ids.has(fixture.id));
    ids.add(fixture.id);
    assert.ok(fixture.label === 'cheap' || fixture.label === 'capable');
    assert.ok(fixture.prompt.length > 20);
    assert.ok(fixture.exportName);
    assert.ok(fixture.tests.length >= 2);
    const blob = JSON.stringify(fixture).toLowerCase();
    assert.equal(blob.includes('password'), false);
    assert.equal(blob.includes('api_key'), false);
    assert.equal(blob.includes('@'), false);
  }
  assert.ok(FIXTURES.some((fixture) => fixture.label === 'cheap'));
  assert.ok(FIXTURES.some((fixture) => fixture.label === 'capable'));
});
