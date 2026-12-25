/**
 * Every question Blink puts to Laya. Each call is checked against the model's
 * token windows first, because Laya truncates silently, and each answer is
 * validated. Both failures throw; search() owns what happens next.
 */
import { packedStateFitsWindow } from '../../laya-codex-router/src/token-fit.mjs';
import {
  CHOICE_MAX_OPTIONS,
  CHOICE_WINNERS_PER_BATCH,
  NOUL_BATCH_SIZE,
  REASON_CRITERIA,
} from './config.mjs';

const HEAD_MAX_LEN = 192;
const OPTION_MAX_LEN = 48;
const PICK_INSTRUCTIONS = 'Which entry most likely holds the answer to the question?';
const NOUL_OPTIONS = ['false: no, the statement does not hold', 'true: yes, the statement holds'];

const isProbability = (p) => typeof p === 'number' && Number.isFinite(p) && p >= 0 && p <= 1;

function optionTexts(question) {
  if (question.type === 'noul') return NOUL_OPTIONS;
  if (Array.isArray(question.criteria)) return question.criteria;
  return Object.entries(question.criteria).map(([key, value]) => `${key}: ${value}`);
}

export function createJudge({ laya, encode, ids }) {
  const usage = { calls: 0, inputTokens: 0 };

  /** True when neither the question header nor the state would be cut. */
  function fits(state, questions) {
    for (const question of Object.values(questions)) {
      const options = optionTexts(question).map((o) => encode(` ${o}`).length);
      if (options.some((n) => n > OPTION_MAX_LEN)) return false;
      const budget = HEAD_MAX_LEN - options.reduce((sum, n) => sum + n + 1, 0);
      const head = encode(`${question.type} question: ${question.instructions}`).length;
      if (budget < 16 || head > budget) return false;
    }
    return packedStateFitsWindow({ encode, ids, state, questions });
  }

  /** Longest prefix of `summary` for which `build(prefix)` still fits. */
  function shorten(summary, build) {
    for (let length = summary.length; ; length = Math.floor(length * 0.7)) {
      const built = build(summary.slice(0, length));
      if (fits(built.state, built.questions)) return built;
      if (length === 0) throw new Error('prompt_overflow');
    }
  }

  async function ask(state, questions) {
    if (!fits(state, questions)) throw new Error('prompt_overflow');
    const result = await laya.systemOne(state, questions);
    usage.calls += 1;
    usage.inputTokens += result?.usage?.input_tokens ?? 0;
    if (!result?.answers) throw new Error('invalid_output');
    return result.answers;
  }

  /** One noul question per child, so scores compare across batches. */
  async function rankNoul(question, entries) {
    const state = { question };
    const prepared = entries.map((entry) =>
      shorten(entry.summary, (summary) => ({
        state,
        questions: {
          q: {
            type: 'noul',
            instructions: `The answer to the question is in ${entry.path}${entry.dir ? '/' : ''} (${summary})`,
          },
        },
      })).questions.q,
    );
    const ranked = [];
    for (let start = 0; start < entries.length; start += NOUL_BATCH_SIZE) {
      const batch = entries.slice(start, start + NOUL_BATCH_SIZE);
      const questions = Object.fromEntries(batch.map((_, i) => [`c${i}`, prepared[start + i]]));
      const answers = await ask(state, questions);
      batch.forEach((entry, i) => {
        const p = answers[`c${i}`]?.noul;
        if (!isProbability(p)) throw new Error('invalid_output');
        ranked.push({ entry, p });
      });
    }
    return ranked.sort((a, b) => b.p - a.p || a.entry.path.localeCompare(b.entry.path));
  }

  function choicePrompt(question, directory, batch) {
    return {
      state: {
        question,
        directory: directory || '.',
        entries: Object.fromEntries(batch.map((e) => [e.name, e.summary])),
      },
      questions: {
        pick: { type: 'choice', instructions: PICK_INSTRUCTIONS, criteria: batch.map((e) => e.name) },
      },
    };
  }

  /** Greedy batches that respect the option count and both token windows. */
  function packChoice(question, directory, entries) {
    const batches = [];
    let batch = [];
    for (const entry of entries) {
      const next = [...batch, entry];
      const prompt = choicePrompt(question, directory, next);
      if (next.length <= CHOICE_MAX_OPTIONS && fits(prompt.state, prompt.questions)) {
        batch = next;
        continue;
      }
      if (batch.length) batches.push(batch);
      const summary = shorten(entry.summary, (s) =>
        choicePrompt(question, directory, [{ ...entry, summary: s }]),
      ).state.entries[entry.name];
      batch = [{ ...entry, summary }];
    }
    if (batch.length) batches.push(batch);
    return batches;
  }

  async function pickOne(question, directory, batch) {
    if (batch.length === 1) return [{ entry: batch[0], p: 1 }];
    const prompt = choicePrompt(question, directory, batch);
    const probabilities = (await ask(prompt.state, prompt.questions)).pick?.probabilities;
    return batch
      .map((entry) => {
        const p = probabilities?.[entry.name];
        if (!isProbability(p)) throw new Error('invalid_output');
        return { entry, p };
      })
      .sort((a, b) => b.p - a.p || a.entry.path.localeCompare(b.entry.path));
  }

  /**
   * Choice probabilities only compare within one batch, so batch winners meet
   * again until a single batch is left. Only the finalists are returned.
   */
  async function rankChoice(question, directory, entries) {
    let pool = entries;
    let winners = CHOICE_WINNERS_PER_BATCH;
    for (;;) {
      const batches = packChoice(question, directory, pool);
      if (batches.length === 1) return pickOne(question, directory, batches[0]);
      const next = [];
      for (const batch of batches) {
        const ranked = await pickOne(question, directory, batch);
        next.push(...ranked.slice(0, winners).map((r) => r.entry));
      }
      if (next.length >= pool.length) {
        if (winners === 1) throw new Error('prompt_overflow');
        winners = 1;
        continue;
      }
      pool = next;
    }
  }

  /** Why each kept entry was followed, from a closed vocabulary. */
  async function reasons(question, entries) {
    const state = { question };
    const out = [];
    for (let start = 0; start < entries.length; start += NOUL_BATCH_SIZE) {
      const batch = entries.slice(start, start + NOUL_BATCH_SIZE);
      const questions = Object.fromEntries(
        batch.map((entry, i) => [
          `r${i}`,
          shorten(entry.summary, (summary) => ({
            state,
            questions: {
              r: {
                type: 'choice',
                instructions: `Why could ${entry.path} (${summary}) hold the answer?`,
                criteria: REASON_CRITERIA,
              },
            },
          })).questions.r,
        ]),
      );
      const answers = await ask(state, questions);
      batch.forEach((_, i) => {
        const choice = answers[`r${i}`]?.choice;
        if (!Object.hasOwn(REASON_CRITERIA, choice)) throw new Error('invalid_output');
        out.push(choice);
      });
    }
    return out;
  }

  return { rankNoul, rankChoice, reasons, usage };
}
