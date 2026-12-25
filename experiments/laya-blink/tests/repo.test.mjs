import assert from 'node:assert/strict';
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { grepSearch, searchTerms } from '../src/grep.mjs';
import { bm25Search } from '../src/sensitivity.mjs';
import { summarizeDir, summarizeFile } from '../src/summaries.mjs';
import { makeSnapshot } from './helpers.mjs';

test('snapshot reads the commit, not the working tree, and drops excluded files', (t) => {
  const snapshot = makeSnapshot(t, {
    'src/a.js': 'committed\n',
    'package-lock.json': '{}\n',
    'blob.bin': 'a\0b',
  });
  writeFileSync(path.join(snapshot.repoDir, 'src/a.js'), 'edited\n');
  assert.deepEqual([...snapshot.files.keys()], ['src/a.js']);
  assert.equal(snapshot.files.get('src/a.js'), 'committed\n');
  assert.deepEqual(grepSearch({ snapshot, question: 'edited' }).paths, []);
});

test('searchTerms drops stopwords and short words, and strips plurals', () => {
  assert.deepEqual(searchTerms('Where are the Sessions of an OS hook?'), ['session', 'hook']);
});

test('grepSearch ranks rare terms first and counts a path match', (t) => {
  const snapshot = makeSnapshot(t, {
    'common.md': 'quota\n',
    'other.md': 'quota\n',
    'lease.py': 'quota\n',
    'none.md': 'nothing\n',
  });
  const { paths, rawOutput } = grepSearch({ snapshot, question: 'quota lease', k: 2 });
  assert.deepEqual(paths, ['lease.py', 'common.md']);
  assert.match(rawOutput, /^common\.md:1$/m);
});

test('summaries come from frontmatter, headings, comments or child names', (t) => {
  assert.equal(summarizeFile('SKILL.md', '---\ndescription: Does a thing.\n---\n# T\n'), 'Does a thing.');
  assert.equal(summarizeFile('SKILL.md', '---\ndescription: >-\n  Folded text.\n---\n'), 'Folded text.');
  assert.equal(summarizeFile('a.md', 'intro\n## Heading here\n'), 'Heading here');
  assert.equal(summarizeFile('a.sh', '#!/bin/sh\n# Block pushes to main\n'), 'Block pushes to main');
  assert.equal(summarizeFile('a.py', 'import os\n"""Lease one item."""\n'), 'Lease one item.');
  const { tree, files } = makeSnapshot(t, {
    'hooks/README.md': '# Hooks\n',
    'hooks/guard.sh': 'x\n',
    'bin/tool': 'x\n',
  });
  assert.equal(summarizeDir(tree.dirs.get('hooks'), files), 'Hooks; README.md, guard.sh');
  assert.equal(summarizeDir(tree.dirs.get('bin'), files), 'contains: tool');
});

test('the post hoc BM25 baseline does not favor a file for being long', () => {
  const files = new Map([
    ['big.md', `${'lease '.repeat(3)}${'filler '.repeat(2000)}`],
    ['small.md', 'lease lease lease'],
    // A term in every file carries no weight, so one file must lack it.
    ['none.md', 'other'],
  ]);
  assert.deepEqual(bm25Search({ files, question: 'lease' }).paths, ['small.md', 'big.md']);
});
