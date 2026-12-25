import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { loadSnapshot } from '../src/snapshot.mjs';

/** Commit `tree` into a throwaway repository and snapshot it. */
export function makeSnapshot(t, tree) {
  const dir = mkdtempSync(path.join(tmpdir(), 'blink-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const git = (...args) =>
    execFileSync('git', ['-C', dir, '-c', 'user.name=t', '-c', 'user.email=t@t', ...args], {
      encoding: 'utf8',
    });
  git('init', '-q');
  for (const [file, content] of Object.entries(tree)) {
    mkdirSync(path.dirname(path.join(dir, file)), { recursive: true });
    writeFileSync(path.join(dir, file), content);
  }
  git('add', '-A', '-f');
  git('commit', '-q', '--no-verify', '-m', 'fixture');
  return loadSnapshot(dir, git('rev-parse', 'HEAD').trim());
}

/** One token per word. */
export const encode = (text) => text.split(/\s+/).filter(Boolean);
export const ids = { mask: '[MASK]', maskTok: '[MASK]' };

/**
 * A stand-in model. `favor` is the substring whose entries get a high score; it
 * records every call so tests can check batching.
 */
export function fakeLaya(favor = '') {
  const calls = [];
  const score = (text) => (favor && text.includes(favor) ? 0.9 : 0.1);
  return {
    calls,
    async systemOne(state, questions) {
      calls.push({ state, questions });
      const answers = {};
      for (const [id, q] of Object.entries(questions)) {
        if (q.type === 'noul') answers[id] = { noul: score(q.instructions) };
        else if (Array.isArray(q.criteria)) {
          answers[id] = {
            probabilities: Object.fromEntries(q.criteria.map((name) => [name, score(name)])),
          };
        } else answers[id] = { choice: 'name' };
      }
      return { answers, usage: { input_tokens: 1 } };
    },
  };
}
