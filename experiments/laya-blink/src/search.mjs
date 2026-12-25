/**
 * Single owner of the fallback. Invariant: whenever Laya cannot give a usable
 * answer (load failure, thrown error, invalid answer, prompt overflow) the
 * question is answered by plain grep and the result says so.
 */
import { homedir } from 'node:os';
import { grepSearch } from './grep.mjs';
import { routeTree } from './route.mjs';

export async function search({ question, mode, snapshot, loadJudge }) {
  try {
    const judge = await loadJudge();
    const routed = await routeTree({ question, mode, snapshot, judge });
    return { method: `blink-${mode}`, fallback: null, ...routed };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return {
      method: 'grep-fallback',
      fallback: message.split(homedir()).join('~'),
      ...grepSearch({ snapshot, question }),
    };
  }
}
